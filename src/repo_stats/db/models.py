"""Tables. Every number belongs to one account.

Two people who follow the same repository each have their own copy, because only people with push access may see
its traffic. Deleting an account deletes its rows with it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import msgspec
from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from ..schemas import Following, Repo


class StructJSON[T: msgspec.Struct](TypeDecorator[T]):
    """Keeps a msgspec struct in a JSONB column."""

    impl = JSONB
    cache_ok = True

    def __init__(self, struct: type[T]) -> None:
        super().__init__()
        self.struct = struct

    def process_bind_param(self, value: T | None, dialect: Dialect) -> Any:
        return None if value is None else msgspec.to_builtins(value, str_keys=True)

    def process_result_value(self, value: Any, dialect: Dialect) -> T | None:
        return None if value is None else msgspec.convert(value, self.struct, strict=False)


class Base(DeclarativeBase):
    pass


class AppRow(Base):
    """The GitHub App, when it's filled in on the site. There is one row at most."""

    __tablename__ = "github_app"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    details: Mapped[bytes] = mapped_column(LargeBinary)
    """Encrypted, see Store."""


class WebhookRow(Base):
    """Where logs go. There is one row at most."""

    __tablename__ = "webhook"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    url: Mapped[bytes] = mapped_column(LargeBinary)
    """Encrypted, because anyone who has it can post."""


class AccountRow(Base):
    __tablename__ = "account"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    """The GitHub user ID, which stays the same when someone changes their name."""
    login: Mapped[str] = mapped_column(String(100))
    token: Mapped[bytes] = mapped_column(LargeBinary)
    """Encrypted, see Store."""
    following: Mapped[Following] = mapped_column(StructJSON(Following))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Owned:
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"), primary_key=True)


class SessionRow(Base):
    __tablename__ = "session"

    hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"), index=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class RepoRow(Owned, Base):
    __tablename__ = "repo"

    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    data: Mapped[Repo] = mapped_column(StructJSON(Repo))


class TrafficRow(Owned, Base):
    __tablename__ = "traffic"

    repo: Mapped[str] = mapped_column(String(200), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    total: Mapped[int] = mapped_column(Integer)
    uniques: Mapped[int] = mapped_column(Integer)


class CommitRow(Owned, Base):
    __tablename__ = "commits"

    repo: Mapped[str] = mapped_column(String(200), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    total: Mapped[int] = mapped_column(Integer)


class DownloadRow(Owned, Base):
    """The running total at the end of a day. GitHub has no daily numbers."""

    __tablename__ = "downloads"

    repo: Mapped[str] = mapped_column(String(200), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    total: Mapped[int] = mapped_column(Integer)
