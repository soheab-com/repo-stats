from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta

import msgspec
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ..github.tokens import Pair
from ..schemas import Count, Following, Repo, RepoStats
from .models import AccountRow, AppRow, Base, CommitRow, DownloadRow, RepoRow, SessionRow, TrafficRow, WebhookRow

SESSION_LENGTH = timedelta(days=60)


def digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


class Store:
    """Accounts and sessions."""

    def __init__(self, dsn: str, secret_key: str) -> None:
        self.engine = create_async_engine(dsn, pool_size=5, max_overflow=10, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self._fernet = Fernet(base64.urlsafe_b64encode(digest(secret_key)))

    async def prepare(self) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(text("SELECT pg_advisory_xact_lock(8808)"))
            await connection.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()

    def _encrypt(self, pair: Pair) -> bytes:
        return self._fernet.encrypt(msgspec.json.encode(pair))

    def decrypt(self, token: bytes) -> Pair | None:
        """None when it was saved with another secret key."""
        try:
            return msgspec.json.decode(self._fernet.decrypt(token), type=Pair)
        except InvalidToken:
            return None

    async def saved_app(self) -> dict[str, str] | None:
        async with self.sessions() as db:
            details = await db.scalar(select(AppRow.details))
        try:
            return msgspec.json.decode(self._fernet.decrypt(details), type=dict[str, str]) if details else None
        except InvalidToken:  # The secret key has changed.
            return None

    async def save_app(self, details: dict[str, str]) -> None:
        new = insert(AppRow).values(id=1, details=self._fernet.encrypt(msgspec.json.encode(details)))
        async with self.sessions.begin() as db:
            await db.execute(
                new.on_conflict_do_update(index_elements=[AppRow.id], set_={"details": new.excluded.details})
            )

    async def saved_webhook(self) -> str | None:
        async with self.sessions() as db:
            url = await db.scalar(select(WebhookRow.url))
        try:
            return self._fernet.decrypt(url).decode() if url else None
        except InvalidToken:  # The secret key has changed.
            return None

    async def save_webhook(self, url: str | None) -> None:
        async with self.sessions.begin() as db:
            await db.execute(delete(WebhookRow))
            if url:
                db.add(WebhookRow(id=1, url=self._fernet.encrypt(url.encode())))

    async def has_account(self, id: int) -> bool:
        async with self.sessions() as db:
            return await db.get(AccountRow, id) is not None

    async def accounts(self) -> list[AccountRow]:
        async with self.sessions() as db:
            return list(await db.scalars(select(AccountRow)))

    async def save_account(self, id: int, login: str, pair: Pair, following: Following) -> AccountRow:
        """Add an account, or give an existing one a new token. That one keeps what it follows."""
        new = insert(AccountRow).values(id=id, login=login, token=self._encrypt(pair), following=following)
        query = new.on_conflict_do_update(
            index_elements=[AccountRow.id],
            set_={"login": new.excluded.login, "token": new.excluded.token, "seen": func.now()},
        ).returning(AccountRow)
        async with self.sessions.begin() as db:
            return (await db.scalars(query)).one()

    async def save_pair(self, id: int, pair: Pair) -> None:
        async with self.sessions.begin() as db:
            await db.execute(update(AccountRow).where(AccountRow.id == id).values(token=self._encrypt(pair)))

    async def saw(self, id: int) -> None:
        async with self.sessions.begin() as db:
            await db.execute(update(AccountRow).where(AccountRow.id == id).values(seen=func.now()))

    async def delete_account(self, id: int) -> None:
        async with self.sessions.begin() as db:
            await db.execute(delete(AccountRow).where(AccountRow.id == id))

    async def start_session(self, account: int) -> str:
        secret, now = secrets.token_urlsafe(32), datetime.now(UTC)
        async with self.sessions.begin() as db:
            await db.execute(delete(SessionRow).where(SessionRow.expires < now))
            db.add(SessionRow(hash=digest(secret), account_id=account, expires=now + SESSION_LENGTH))
        return secret

    async def session_account(self, secret: str) -> int | None:
        query = select(SessionRow.account_id).where(
            SessionRow.hash == digest(secret), SessionRow.expires > datetime.now(UTC)
        )
        async with self.sessions() as db:
            return await db.scalar(query)

    async def end_session(self, secret: str) -> None:
        async with self.sessions.begin() as db:
            await db.execute(delete(SessionRow).where(SessionRow.hash == digest(secret)))


def keep_highest(query: Insert) -> Insert:
    """GitHub sometimes returns the oldest day of its window half counted, so a saved day never goes down."""
    return query.on_conflict_do_update(
        index_elements=[TrafficRow.account_id, TrafficRow.repo, TrafficRow.kind, TrafficRow.day],
        set_={
            "total": func.greatest(TrafficRow.total, query.excluded.total),
            "uniques": func.greatest(TrafficRow.uniques, query.excluded.uniques),
        },
    )


class AccountStore:
    """The rows of one account. Nothing here can reach another account's."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], account: int) -> None:
        self._sessions = sessions
        self._me = account

    async def repos(self) -> dict[str, Repo]:
        async with self._sessions() as db:
            rows = await db.scalars(select(RepoRow).where(RepoRow.account_id == self._me))
            return {row.name: row.data for row in rows}

    async def save_following(self, following: Following) -> None:
        async with self._sessions.begin() as db:
            await db.execute(update(AccountRow).where(AccountRow.id == self._me).values(following=following))

    async def save_repo(self, repo: Repo) -> None:
        new = insert(RepoRow).values(account_id=self._me, name=repo.name, data=repo)
        async with self._sessions.begin() as db:
            await db.execute(
                new.on_conflict_do_update(
                    index_elements=[RepoRow.account_id, RepoRow.name], set_={"data": new.excluded.data}
                )
            )

    async def save_traffic(self, repo: str, kind: str, days: Mapping[date, Count]) -> None:
        rows = [
            {"account_id": self._me, "repo": repo, "kind": kind, "day": day, "total": n.total, "uniques": n.uniques}
            for day, n in days.items()
        ]
        if rows:
            async with self._sessions.begin() as db:
                await db.execute(keep_highest(insert(TrafficRow).values(rows)))

    async def replace_commits(self, repo: str, since: date, days: Mapping[date, int]) -> None:
        async with self._sessions.begin() as db:
            await db.execute(
                delete(CommitRow).where(
                    CommitRow.account_id == self._me, CommitRow.repo == repo, CommitRow.day >= since
                )
            )
            if days:
                new = insert(CommitRow).values(
                    [{"account_id": self._me, "repo": repo, "day": day, "total": n} for day, n in days.items()]
                )
                # The first day can start in the evening before, depending on the time of day.
                await db.execute(
                    new.on_conflict_do_update(
                        index_elements=[CommitRow.account_id, CommitRow.repo, CommitRow.day],
                        set_={"total": new.excluded.total},
                    )
                )

    async def save_downloads(self, repo: str, day: date, total: int) -> None:
        new = insert(DownloadRow).values(account_id=self._me, repo=repo, day=day, total=total)
        async with self._sessions.begin() as db:
            await db.execute(
                new.on_conflict_do_update(
                    index_elements=[DownloadRow.account_id, DownloadRow.repo, DownloadRow.day],
                    set_={"total": new.excluded.total},
                )
            )

    async def stats(self, repos: Iterable[Repo]) -> list[RepoStats]:
        found = {repo.name: RepoStats(repo) for repo in repos}
        names = list(found)
        traffic = select(TrafficRow.repo, TrafficRow.kind, TrafficRow.day, TrafficRow.total, TrafficRow.uniques).where(
            TrafficRow.account_id == self._me, TrafficRow.repo.in_(names)
        )
        commits = select(CommitRow.repo, CommitRow.day, CommitRow.total).where(
            CommitRow.account_id == self._me, CommitRow.repo.in_(names)
        )
        downloads = select(DownloadRow.repo, DownloadRow.day, DownloadRow.total).where(
            DownloadRow.account_id == self._me, DownloadRow.repo.in_(names)
        )
        async with self._sessions() as db:
            for name, kind, day, total, uniques in await db.execute(traffic.order_by(TrafficRow.day)):
                stats = found[name]
                (stats.views if kind == "views" else stats.clones)[day] = Count(total, uniques)
            for name, day, total in await db.execute(commits.order_by(CommitRow.day)):
                found[name].commits[day] = total
            for name, day, total in await db.execute(downloads.order_by(DownloadRow.day)):
                found[name].downloads[day] = total
        return list(found.values())
