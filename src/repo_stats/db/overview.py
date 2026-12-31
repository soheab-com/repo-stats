"""Numbers over all accounts, for the admin page.

Names of private repositories and the traffic of a single person never leave this file.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..schemas import AdminView, Database, FollowedRepo, PersonView, Table, Totals
from .models import AccountRow, Base, CommitRow, DownloadRow, RepoRow, TrafficRow

MOST_FOLLOWED = 50


async def overview(sessions: async_sessionmaker[AsyncSession], started: datetime) -> AdminView:
    async with sessions() as db:
        return AdminView(
            people=await people(db),
            joined=await joined(db),
            watching=0,
            repos=await followed(db),
            totals=await totals(db),
            database=await database(db),
            started=started,
        )


async def people(db: AsyncSession) -> list[PersonView]:
    repos = select(func.count()).where(RepoRow.account_id == AccountRow.id).scalar_subquery()
    rows = await db.execute(
        select(AccountRow.login, AccountRow.created, AccountRow.seen, repos).order_by(AccountRow.seen.desc())
    )
    return [
        PersonView(login=login, joined=created, seen=seen, repos=count, checked=None, problem=None)
        for login, created, seen, count in rows
    ]


async def joined(db: AsyncSession) -> dict[date, int]:
    day = func.date(func.timezone("UTC", AccountRow.created))
    rows = await db.execute(select(day, func.count()).group_by(day).order_by(day))
    return {day: count for day, count in rows}


async def followed(db: AsyncSession) -> list[FollowedRepo]:
    count = func.count()
    stars = func.max(RepoRow.data["stars"].as_integer())
    rows = await db.execute(
        select(RepoRow.name, count, stars)
        .where(RepoRow.data["private"].as_boolean().is_(False))
        .group_by(RepoRow.name)
        .order_by(count.desc(), stars.desc())
        .limit(MOST_FOLLOWED)
    )
    return [FollowedRepo(name, people, stars) for name, people, stars in rows]


async def totals(db: AsyncSession) -> Totals:
    private = RepoRow.data["private"].as_boolean()
    repos = (
        await db.execute(
            select(
                func.count(RepoRow.name.distinct()).filter(private.is_(False)),
                func.count(RepoRow.name.distinct()).filter(private.is_(True)),
            )
        )
    ).one()
    # The same day of the same repository can be saved for several people.
    once = (
        select(TrafficRow.repo, TrafficRow.kind, TrafficRow.day, func.max(TrafficRow.total).label("total"))
        .group_by(TrafficRow.repo, TrafficRow.kind, TrafficRow.day)
        .subquery()
    )
    traffic = (
        await db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(once.c.total).filter(once.c.kind == "views"), 0),
                func.coalesce(func.sum(once.c.total).filter(once.c.kind == "clones"), 0),
                func.min(once.c.day),
            ).select_from(once)
        )
    ).one()
    commits = select(func.max(CommitRow.total).label("total")).group_by(CommitRow.repo, CommitRow.day).subquery()
    downloads = select(func.max(DownloadRow.total).label("total")).group_by(DownloadRow.repo).subquery()
    return Totals(
        repos=repos[0],
        private_repos=repos[1],
        traffic_days=traffic[0],
        views=traffic[1],
        clones=traffic[2],
        first_day=traffic[3],
        commits=await db.scalar(select(func.coalesce(func.sum(commits.c.total), 0))) or 0,
        downloads=await db.scalar(select(func.coalesce(func.sum(downloads.c.total), 0))) or 0,
    )


async def database(db: AsyncSession) -> Database:
    tables: list[Table] = []
    for name, table in sorted(Base.metadata.tables.items()):
        rows = await db.scalar(select(func.count()).select_from(table)) or 0
        size = await db.scalar(select(func.pg_total_relation_size(func.to_regclass(f'"{name}"')))) or 0
        tables.append(Table(name, rows, size))
    return Database(
        version=await db.scalar(text("SHOW server_version")) or "",
        bytes=await db.scalar(select(func.pg_database_size(func.current_database()))) or 0,
        connections=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"))
        or 0,
        tables=tables,
    )
