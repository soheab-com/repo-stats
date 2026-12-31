"""Choosing what to follow."""

from __future__ import annotations

import re
from typing import Annotated, Any

from litestar import Controller, Request, delete, get, patch, post
from litestar.di import NamedDependency
from litestar.exceptions import ClientException
from litestar.middleware.rate_limit import RateLimitConfig
from litestar.params import FromQuery, JSONBody, QueryParameter
from msgspec import UNSET, Meta, Struct, UnsetType, structs

from ..github.registration import Registration
from ..logs import Logs
from ..schemas import Candidate, FollowingView, KnownRepo
from ..settings import GitHubApp
from ..tracking.accounts import Account, Accounts
from ..tracking.collector import COLORS, MAX_REPOS, Collector
from .auth import signed_in

MAX_OWNERS = 10
NAME = re.compile(r"(?:https?://)?(?:www\.)?(?:github\.com/)?@?([A-Za-z0-9-]+)(?:/([\w.-]+?)(?:\.git)?(?:[/?#].*)?)?/?")

type Name = Annotated[str, Meta(min_length=1, max_length=300)]
SearchText = Annotated[str, QueryParameter(min_length=2, max_length=100)]


class Source(Struct, frozen=True, forbid_unknown_fields=True):
    """An account ("name") or one repository ("owner/name" or its link)."""

    name: Name


class RepoChange(Struct, frozen=True, forbid_unknown_fields=True):
    name: Name
    shown: bool | UnsetType = UNSET
    colored: bool | UnsetType = UNSET


def by_account(request: Request[Account | None, Any, Any]) -> str:
    return str(request.user.id) if request.user else "nobody"


def view(account: Account, app: GitHubApp) -> FollowingView:
    following = account.collector.following
    return FollowingView(
        login=account.login,
        access_url=f"{app.web_url}/apps/{app.slug}/installations/new",
        owners=following.owners,
        repos=following.repos,
        known=[
            KnownRepo(
                name=repo.name,
                shown=repo.name not in following.hidden,
                color=following.colors.index(repo.name) + 1 if repo.name in following.colors else 0,
                private=repo.private,
                traffic=repo.traffic,
            )
            for repo in account.collector.known()
        ],
    )


class FollowingController(Controller):
    path = "/api/following"
    guards = [signed_in]  # noqa: RUF012

    @get("/")
    async def show(
        self,
        account: NamedDependency[Account],
        registration: NamedDependency[Registration],
    ) -> FollowingView:
        return view(account, registration.app)

    @get("/candidates")
    async def candidates(self, account: NamedDependency[Account]) -> list[Candidate]:
        """The account's own repositories."""
        return await account.github.permitted(account.login)

    @get(
        "/search",
        middleware=[RateLimitConfig(rate_limit=("minute", 40), identifier_for_request=by_account).middleware],
    )
    async def search(self, account: NamedDependency[Account], text: SearchText) -> list[Candidate]:
        """Repositories anywhere on GitHub."""
        return await account.github.search(text)

    @post("/", status_code=200)
    async def add(
        self,
        account: NamedDependency[Account],
        registration: NamedDependency[Registration],
        data: JSONBody[Source],
    ) -> FollowingView:
        match = NAME.fullmatch(data.name.strip())
        if not match:
            raise ClientException("Type an account name, owner/repository or a GitHub link")
        owner, name = match.groups()
        following = account.collector.following
        if name:
            found = await account.github.named([f"{owner}/{name}"])
            if not found:
                raise ClientException(f"Can't find {owner}/{name}, or you don't have access to it")
            # GitHub's own spelling, which also follows renames.
            new = found[0].name
            repos = add_to(following.repos, new, MAX_REPOS, "repositories")
            hidden = [item for item in following.hidden if item != new]
            colors = following.colors
            # A new account has none yet. The collector picks those.
            if colors and new not in colors:
                colors = give_color(colors, new, account.collector) or colors
            following = structs.replace(following, repos=repos, hidden=hidden, colors=colors)
        else:
            owned = await account.github.owned(owner)
            if owned is None:
                raise ClientException(f"There's no GitHub account called {owner}")
            new = owned[0].name.split("/")[0] if owned else owner
            following = structs.replace(following, owners=add_to(following.owners, new, MAX_OWNERS, "accounts"))
        await account.collector.follow(following)
        return view(account, registration.app)

    @delete("/", status_code=200)
    async def remove(
        self,
        account: NamedDependency[Account],
        registration: NamedDependency[Registration],
        name: FromQuery[Name],
    ) -> FollowingView:
        """Stop following an account or repository. The saved numbers stay, in case it's added again."""
        following = account.collector.following
        await account.collector.follow(
            structs.replace(
                following,
                owners=[item for item in following.owners if item != name],
                repos=[item for item in following.repos if item != name],
            )
        )
        return view(account, registration.app)

    @patch("/")
    async def change(
        self,
        account: NamedDependency[Account],
        registration: NamedDependency[Registration],
        data: JSONBody[RepoChange],
    ) -> FollowingView:
        """Show or hide a repository, or give it a color."""
        collector = account.collector
        known = {repo.name for repo in collector.known()}
        if data.name not in known:
            raise ClientException(f"{data.name} isn't on the list")
        hidden, colors = collector.following.hidden, collector.following.colors
        if data.shown is not UNSET:
            hidden = [item for item in hidden if item != data.name] + ([] if data.shown else [data.name])
        if data.colored is not UNSET:
            colors = ["" if item == data.name else item for item in colors]
            if data.colored:
                colors = give_color(colors, data.name, collector)
                if colors is None:
                    raise ClientException(f"All {COLORS} colors are taken. Switch one off first.")
        await collector.follow(structs.replace(collector.following, hidden=hidden, colors=colors))
        return view(account, registration.app)


def give_color(colors: list[str], name: str, collector: Collector) -> list[str] | None:
    """The same colors with the first free one for this repository, or None when they're all taken."""
    known = {repo.name for repo in collector.known()}
    colors = colors + [""] * (COLORS - len(colors))
    free = next((i for i, item in enumerate(colors) if item not in known), None)
    return None if free is None else [*colors[:free], name, *colors[free + 1 :]]


def add_to(items: list[str], new: str, limit: int, what: str) -> list[str]:
    if new.lower() in {item.lower() for item in items}:
        raise ClientException(f"{new} is already on the list")
    if len(items) >= limit:
        raise ClientException(f"That's the limit, {limit} {what}")
    return [*items, new]


@delete("/api/account", status_code=204, guards=[signed_in])
async def delete_account(
    account: NamedDependency[Account], accounts: NamedDependency[Accounts], logs: NamedDependency[Logs]
) -> None:
    """Forget someone: numbers, choices, sessions and token."""
    await accounts.delete(account)
    # Without a name, because they asked to be forgotten.
    logs.event("Someone deleted their account")
