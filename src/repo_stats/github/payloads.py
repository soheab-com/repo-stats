"""The parts of GitHub's answers that are used."""

from __future__ import annotations

from datetime import datetime

from msgspec import Struct, field

from ..schemas import Candidate, Repo


class User(Struct, frozen=True):
    id: int
    login: str


class Permissions(Struct, frozen=True):
    push: bool = False


class RestRepo(Struct, frozen=True):
    full_name: str
    description: str | None
    stargazers_count: int
    private: bool
    fork: bool
    archived: bool
    html_url: str = ""
    pushed_at: datetime | None = None
    forks_count: int = 0
    open_issues_count: int = 0
    """Pull requests too."""
    permissions: Permissions = Permissions()

    def repo(self) -> Repo:
        return Repo(
            name=self.full_name,
            url=self.html_url,
            description=self.description or "",
            pushed=self.pushed_at,
            private=self.private,
            stars=self.stargazers_count,
            forks=self.forks_count,
            issues=self.open_issues_count,
        )

    def candidate(self) -> Candidate:
        return Candidate(
            name=self.full_name,
            description=self.description or "",
            stars=self.stargazers_count,
            private=self.private,
            fork=self.fork,
            archived=self.archived,
            traffic=self.permissions.push,
        )


class SearchResult(Struct, frozen=True):
    items: list[RestRepo]


class Installation(Struct, frozen=True):
    id: int


class Installations(Struct, frozen=True):
    installations: list[Installation]


class InstallationRepos(Struct, frozen=True):
    repositories: list[RestRepo]


class TrafficDay(Struct, frozen=True):
    timestamp: datetime
    count: int
    uniques: int


class Traffic(Struct, frozen=True):
    views: list[TrafficDay] = []
    clones: list[TrafficDay] = []


class Referrer(Struct, frozen=True):
    referrer: str
    count: int
    uniques: int


class PopularPath(Struct, frozen=True):
    path: str
    count: int
    uniques: int


class Asset(Struct, frozen=True):
    download_count: int


class RestRelease(Struct, frozen=True):
    tag_name: str
    html_url: str
    draft: bool
    created_at: datetime
    published_at: datetime | None
    assets: list[Asset]


class StarWeek(Struct, frozen=True):
    week: int
    days: list[int]


class GraphError(Struct, frozen=True, rename="camel"):
    message: str = ""
    type: str = ""


class Answer[T](Struct, frozen=True):
    data: T | None = None
    errors: list[GraphError] = []


class Total(Struct, frozen=True, rename="camel"):
    total_count: int


class Commit(Struct, frozen=True, rename="camel"):
    oid: str = ""
    history: Total = Total(0)


class Branch(Struct, frozen=True, rename="camel"):
    target: Commit | None


class RepoNode(Struct, frozen=True, rename="camel"):
    name_with_owner: str
    url: str
    description: str | None
    pushed_at: datetime | None
    stargazer_count: int
    fork_count: int
    is_private: bool
    issues: Total
    pull_requests: Total
    default_branch_ref: Branch | None

    def repo(self) -> Repo:
        commit = (self.default_branch_ref and self.default_branch_ref.target) or Commit()
        return Repo(
            name=self.name_with_owner,
            url=self.url,
            description=self.description or "",
            pushed=self.pushed_at,
            private=self.is_private,
            stars=self.stargazer_count,
            forks=self.fork_count,
            issues=self.issues.total_count,
            pulls=self.pull_requests.total_count,
            commits=commit.history.total_count,
            head=commit.oid,
        )


class Nodes[T](Struct, frozen=True):
    nodes: list[T]


class Owner(Struct, frozen=True, rename="camel"):
    repositories: Nodes[RepoNode]


class OwnerData(Struct, frozen=True, rename="camel"):
    repository_owner: Owner | None


class Login(Struct, frozen=True, rename="camel"):
    login: str


class PageInfo(Struct, frozen=True, rename="camel"):
    has_next_page: bool = False
    end_cursor: str | None = None
    has_previous_page: bool = False
    start_cursor: str | None = None


class StarEdge(Struct, frozen=True, rename="camel"):
    starred_at: datetime
    node: Login


class Stargazers(Struct, frozen=True, rename="camel"):
    page_info: PageInfo
    edges: list[StarEdge]


class StarRepo(Struct, frozen=True, rename="camel"):
    stargazers: Stargazers


class Fork(Struct, frozen=True, rename="camel"):
    created_at: datetime
    owner: Login | None


class ForkRepo(Struct, frozen=True, rename="camel"):
    forks: Nodes[Fork]


class CommitDate(Struct, frozen=True, rename="camel"):
    committed_date: datetime


class History(Struct, frozen=True, rename="camel"):
    page_info: PageInfo
    nodes: list[CommitDate]


class HistoryCommit(Struct, frozen=True, rename="camel"):
    history: History


class HistoryBranch(Struct, frozen=True, rename="camel"):
    target: HistoryCommit


class HistoryRepo(Struct, frozen=True, rename="camel"):
    default_branch_ref: HistoryBranch | None


class One[T](Struct, frozen=True):
    """A query about a single repository."""

    repository: T | None = field(default=None)
