"""SQLite storage. Calls are tiny, so they run on the event loop."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

import msgspec

from .models import Day, Repo, RepoView

SCHEMA = """
CREATE TABLE IF NOT EXISTS repo (name TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS traffic (
    repo TEXT, kind TEXT, day TEXT, count INTEGER NOT NULL, uniques INTEGER NOT NULL,
    PRIMARY KEY (repo, kind, day)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS commits (
    repo TEXT, day TEXT, count INTEGER NOT NULL, PRIMARY KEY (repo, day)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS downloads (
    repo TEXT, day TEXT, total INTEGER NOT NULL, PRIMARY KEY (repo, day)
) WITHOUT ROWID;
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._decode = msgspec.json.Decoder(Repo).decode

    def close(self) -> None:
        self._db.close()

    def repos(self) -> dict[str, Repo]:
        return {name: self._decode(data) for name, data in self._db.execute("SELECT name, data FROM repo")}

    def save_repo(self, repo: Repo) -> None:
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO repo VALUES (?, ?)", (repo.name, msgspec.json.encode(repo)))

    def save_traffic(self, repo: str, kind: str, days: Iterable[Day]) -> None:
        # GitHub sometimes returns the oldest day of its window half counted, so a saved day never goes down.
        with self._db:
            self._db.executemany(
                "INSERT INTO traffic VALUES (?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
                "count = max(count, excluded.count), uniques = max(uniques, excluded.uniques)",
                [(repo, kind, d.day, d.count, d.uniques) for d in days],
            )

    def replace_commits(self, repo: str, since: str, days: dict[str, int]) -> None:
        with self._db:
            self._db.execute("DELETE FROM commits WHERE repo = ? AND day >= ?", (repo, since))
            self._db.executemany("INSERT INTO commits VALUES (?, ?, ?)", [(repo, d, n) for d, n in days.items()])

    def save_downloads(self, repo: str, day: str, total: int) -> None:
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO downloads VALUES (?, ?, ?)", (repo, day, total))

    def views(self, repos: Iterable[Repo]) -> list[RepoView]:
        traffic: defaultdict[tuple[str, str], dict[str, tuple[int, int]]] = defaultdict(dict)
        for repo, kind, day, count, uniques in self._db.execute("SELECT * FROM traffic ORDER BY day"):
            traffic[repo, kind][day] = (count, uniques)
        commits: defaultdict[str, dict[str, int]] = defaultdict(dict)
        for repo, day, count in self._db.execute("SELECT * FROM commits ORDER BY day"):
            commits[repo][day] = count
        downloads: defaultdict[str, dict[str, int]] = defaultdict(dict)
        for repo, day, total in self._db.execute("SELECT * FROM downloads ORDER BY day"):
            downloads[repo][day] = total
        return [
            RepoView(r, traffic[r.name, "views"], traffic[r.name, "clones"], commits[r.name], downloads[r.name])
            for r in repos
        ]
