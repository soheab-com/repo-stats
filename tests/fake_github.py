"""A made-up GitHub: two people, one shared public repository and one private one each.

Run it with `uvicorn tests.fake_github:app --port 9911` to try the site in a browser without a GitHub App.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from litestar import Litestar, Request, Response, delete, get, post
from litestar.exceptions import HTTPException
from litestar.params import FromPath, FromQuery, JSONBody
from litestar.response import Redirect

PEOPLE = {"ada": 101, "bob": 102}
# Repository: (stars, private, who may push)
REPOS = {
    "ada/kite": (12, False, "ada"),
    "ada/diary": (0, True, "ada"),
    "bob/anvil": (3, False, "bob"),
    "bob/ledger": (0, True, "bob"),
}


class Fake:
    def __init__(self) -> None:
        self.next_login = "ada"
        self.access: dict[str, str] = {}
        self.refresh: dict[str, str] = {}
        self.codes: dict[str, str] = {}
        self.revoked: list[str] = []
        self.renewed = 0
        self.messages: list[dict[str, Any]] = []
        self.traffic_only = False
        """Whether the app has no permissions besides Administration."""


fake = Fake()


def who(request: Request[Any, Any, Any]) -> str:
    login = fake.access.get(request.headers.get("authorization", "").removeprefix("Bearer "))
    if login is None:
        raise HTTPException(status_code=401)
    return login


def pair(login: str) -> dict[str, Any]:
    access, refresh = f"ghu_{secrets.token_hex(8)}", f"ghr_{secrets.token_hex(8)}"
    fake.access[access], fake.refresh[refresh] = login, login
    return {"access_token": access, "refresh_token": refresh, "expires_in": 28800}


def midnight(day: date) -> str:
    return datetime.combine(day, time(), UTC).isoformat()


@get("/login/oauth/authorize")
async def authorize(redirect_uri: FromQuery[str], request: Request[Any, Any, Any]) -> Redirect:
    code = secrets.token_hex(8)
    fake.codes[code] = fake.next_login
    return Redirect(f"{redirect_uri}?code={code}&state={request.query_params['state']}")


@post("/login/oauth/access_token", status_code=200)
async def token(request: Request[Any, Any, Any]) -> dict[str, Any]:
    form = await request.form()
    if form.get("grant_type") == "refresh_token":
        login = fake.refresh.pop(form["refresh_token"], None)
        fake.renewed += 1
        return pair(login) if login else {"error": "bad_refresh_token"}
    if form["client_secret"] == "wrong":
        return {"error": "incorrect_client_credentials"}
    login = fake.codes.pop(form["code"], None)
    return pair(login) if login and form["code_verifier"] else {"error": "bad_verification_code"}


@post("/api/webhooks/{id:int}/{key:str}", status_code=204)
async def webhook(id: FromPath[int], key: FromPath[str], request: Request[Any, Any, Any]) -> None:
    """Not GitHub but Discord."""
    if key != "right":
        raise HTTPException(status_code=404)
    fake.messages += (await request.json())["embeds"]


@get("/apps/{slug:str}")
async def public_app(slug: FromPath[str]) -> dict[str, Any]:
    if slug not in ("repo-stats", "no-traffic"):
        raise HTTPException(status_code=404)
    return {"client_id": "client-id", "permissions": {"administration": "read"} if slug == "repo-stats" else {}}


@get("/user")
async def user(request: Request[Any, Any, Any]) -> dict[str, Any]:
    login = who(request)
    return {"id": PEOPLE[login], "login": login}


def rest(name: str, login: str) -> dict[str, Any]:
    stars, private, owner = REPOS[name]
    return {
        "full_name": name,
        "description": None,
        "html_url": f"https://github.com/{name}",
        "stargazers_count": stars,
        "open_issues_count": 4,
        "private": private,
        "fork": False,
        "archived": False,
        "permissions": {"push": owner == login},
    }


@get("/user/installations")
async def installations(request: Request[Any, Any, Any]) -> dict[str, Any]:
    return {"installations": [{"id": PEOPLE[who(request)]}]}


@get("/user/installations/{id:int}/repositories")
async def installed(id: FromPath[int], request: Request[Any, Any, Any]) -> dict[str, Any]:
    login = who(request)
    return {"repositories": [rest(name, login) for name in REPOS if name.startswith(login)]}


@get("/search/repositories")
async def search(q: FromQuery[str], request: Request[Any, Any, Any]) -> dict[str, Any]:
    login, text = who(request), q.removeprefix("repo:")
    return {"items": [rest(n, login) for n, (_, private, owner) in REPOS.items() if text in n and not private]}


@get("/repos/{owner:str}/{name:str}/traffic/{kind:path}")
async def traffic(
    owner: FromPath[str], name: FromPath[str], kind: FromPath[str], request: Request[Any, Any, Any]
) -> Any:
    if REPOS[f"{owner}/{name}"][2] != who(request):
        raise HTTPException(status_code=403, detail="Must have push access to repository")
    today = datetime.now(UTC).date()
    match str(kind).strip("/"):
        case "views" | "clones" as what:
            days = [today - timedelta(days=i) for i in range(1, 15)]
            return {what: [{"timestamp": midnight(d), "count": 40 + d.day, "uniques": 9} for d in reversed(days)]}
        case "popular/referrers":
            return [{"referrer": "Google", "count": 80, "uniques": 60}]
        case _:
            return [{"path": f"/{owner}/{name}", "title": "", "count": 90, "uniques": 70}]


@get("/repos/{owner:str}/{name:str}/releases")
async def releases(owner: FromPath[str], name: FromPath[str]) -> list[dict[str, Any]]:
    if REPOS[f"{owner}/{name}"][1] and fake.traffic_only:
        raise HTTPException(status_code=403)
    return [
        {
            "tag_name": "v1.0",
            "html_url": f"https://github.com/{owner}/{name}",
            "draft": False,
            "created_at": "2026-12-01T00:00:00Z",
            "published_at": "2026-12-01T00:00:00Z",
            "assets": [{"download_count": 25}],
        }
    ]


def node(name: str, login: str) -> dict[str, Any] | None:
    if name not in REPOS or (REPOS[name][1] and (fake.traffic_only or REPOS[name][2] != login)):
        return None
    return {
        "nameWithOwner": name,
        "url": f"https://github.com/{name}",
        "description": "A test",
        "pushedAt": "2026-12-20T10:00:00Z",
        "stargazerCount": REPOS[name][0],
        "forkCount": 0,
        "isPrivate": REPOS[name][1],
        "issues": {"totalCount": 1},
        "pullRequests": {"totalCount": 0},
        "defaultBranchRef": {"target": {"oid": "abc", "history": {"totalCount": 5}}},
    }


@post("/graphql", status_code=200)
async def graphql(request: Request[Any, Any, Any], data: JSONBody[dict[str, Any]]) -> dict[str, Any]:
    login, query, given = who(request), data["query"], data["variables"]
    if "repositoryOwner" in query:
        if given["owner"] not in PEOPLE:
            return {"data": {"repositoryOwner": None}}
        nodes = [node(n, login) for n, (_, private, _) in REPOS.items() if n.startswith(given["owner"]) and not private]
        return {"data": {"repositoryOwner": {"repositories": {"nodes": nodes}}}}
    if "stargazers(" in query:
        start = datetime.now(UTC) - timedelta(days=20)
        count = REPOS[f"{given['owner']}/{given['name']}"][0]
        edges = [
            {"starredAt": (start + timedelta(days=i)).isoformat(), "node": {"login": f"fan{i}"}} for i in range(count)
        ]
        return {"data": {"repository": {"stargazers": {"pageInfo": {"hasPreviousPage": False}, "edges": edges}}}}
    if "history(first" in query:
        dates = [{"committedDate": (datetime.now(UTC) - timedelta(days=i)).isoformat()} for i in range(5)]
        history = {"pageInfo": {"hasNextPage": False}, "nodes": dates}
        return {"data": {"repository": {"defaultBranchRef": {"target": {"history": history}}}}}
    found = {
        f"r{i}": node(f"{given[f'o{i}']}/{given[f'n{i}']}", login) for i in map(int, re.findall(r"r(\d+): repo", query))
    }
    return {"data": found, "errors": [{"type": "FORBIDDEN", "message": "no"} for n in found.values() if n is None]}


@get("/repos/{owner:str}/{name:str}")
async def one(owner: FromPath[str], name: FromPath[str], request: Request[Any, Any, Any]) -> dict[str, Any]:
    login, full = who(request), f"{owner}/{name}"
    if full not in REPOS or (REPOS[full][1] and REPOS[full][2] != login):
        raise HTTPException(status_code=404)
    return rest(full, login)


@delete("/applications/{client:str}/grant", status_code=204)
async def revoke(client: FromPath[str], request: Request[Any, Any, Any]) -> None:
    body = await request.json()
    fake.revoked.append(fake.access.pop(body["access_token"]))


@post("/become/{login:str}", status_code=200)
async def become(login: FromPath[str]) -> Response[str]:
    """Not GitHub: pick who signs in next."""
    fake.next_login = login
    return Response(login)


app = Litestar(
    [
        authorize,
        token,
        public_app,
        user,
        installations,
        installed,
        search,
        one,
        traffic,
        releases,
        graphql,
        revoke,
        become,
        webhook,
    ],
    openapi_config=None,
    logging_config=None,
)
