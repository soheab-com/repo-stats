"""Signing in, and keeping people's numbers apart. Needs an empty database called repo_stats_test."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from litestar.testing import AsyncTestClient
from msgspec import structs
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from repo_stats.app import create_app
from repo_stats.settings import GitHubApp, Settings

from .fake_github import app as github
from .fake_github import fake

DSN = os.environ.get("REPO_STATS_TEST_DSN", "postgresql+asyncpg:///repo_stats_test?host=/var/run/postgresql")
KEY = "k" * 32
SETTINGS = Settings(
    dsn=DSN,
    secret_key="x" * 40,
    url="http://testserver.local",
    github=GitHubApp("client-id", "client-secret", "repo-stats", "http://github", "http://github"),
    admins=[101],
)

type Client = AsyncTestClient[Any]


async def start(settings: Settings) -> AsyncGenerator[Client]:
    engine = create_async_engine(DSN)
    async with engine.begin() as db:
        await db.execute(text("DROP SCHEMA public CASCADE"))
        await db.execute(text("CREATE SCHEMA public"))
    await engine.dispose()
    app = create_app(settings, httpx.ASGITransport(github))
    async with AsyncTestClient(app, base_url=SETTINGS.url) as client:
        yield client


@pytest.fixture
async def site() -> AsyncGenerator[Client]:
    async for client in start(SETTINGS):
        yield client


@pytest.fixture
async def new_site(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[Client]:
    """One where nobody has filled in the GitHub App yet."""
    monkeypatch.setattr("repo_stats.logs.PAUSE", 0.05)
    app = GitHubApp(api_url="http://github", web_url="http://github")
    async for client in start(structs.replace(SETTINGS, github=app, admin_key=KEY)):
        yield client


async def sign_in(site: Client, login: str) -> None:
    site.cookies.clear()
    fake.next_login = login
    away = await site.get("/auth/sign-in", follow_redirects=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(github)) as browser:
        back = (await browser.get(away.headers["location"])).headers["location"]
    done = await site.get(back.removeprefix(SETTINGS.url), follow_redirects=False)
    assert urlsplit(done.headers["location"]).query == ""


async def stats(site: Client, *names: str) -> dict[str, Any]:
    """The numbers, once these repositories and their traffic are in."""
    for _ in range(100):
        body = (await site.get("/api/stats")).json()
        found = {repo["info"]["name"]: repo for repo in body["repos"]}
        if (
            body["traffic_checked"]
            and set(names) == set(found)
            and all(r["views"] or not r["info"]["traffic"] for r in found.values())
        ):
            return found
        await asyncio.sleep(0.05)
    raise AssertionError(body)


async def write(site: Client, method: str, path: str, **options: Any) -> httpx.Response:
    headers = {"X-CSRFToken": site.cookies.get("repo_stats_csrf") or ""}
    return await site.request(method, path, headers=headers, **options)


async def test_strangers_see_nothing(site: Client) -> None:
    for path in ("/api/stats", "/api/live", "/api/following", "/api/following/candidates"):
        assert (await site.get(path)).status_code == 401
    assert (await site.get("/admin")).status_code == 404
    assert (await site.get("/api/admin")).status_code == 404
    assert (await site.get("/")).status_code == 200


async def test_people_only_see_their_own_numbers(site: Client) -> None:
    await sign_in(site, "ada")
    assert (await stats(site, "ada/kite"))["ada/kite"]["views"]
    assert (await write(site, "POST", "/api/following", json={"name": "ada/diary"})).status_code == 200
    diary = (await stats(site, "ada/kite", "ada/diary"))["ada/diary"]
    assert diary["views"]
    assert diary["commits"]
    assert diary["info"]["releases"]
    ada = dict(site.cookies)

    await sign_in(site, "bob")
    await stats(site, "bob/anvil")
    answer = await write(site, "POST", "/api/following", json={"name": "ada/diary"})
    assert answer.status_code == 400
    assert (
        await write(site, "POST", "/api/following", json={"name": "https://github.com/ada/kite"})
    ).status_code == 200
    kite = (await stats(site, "bob/anvil", "ada/kite"))["ada/kite"]
    assert kite["info"]["stars"] == 12
    assert not kite["info"]["traffic"]
    assert not kite["views"]
    assert not kite["info"]["referrers"]
    assert (await site.get("/api/admin")).status_code == 404

    site.cookies.clear()
    site.cookies.update(ada)
    admin = (await site.get("/api/admin")).json()
    assert {person["login"] for person in admin["people"]} == {"ada", "bob"}
    assert {(repo["name"], repo["people"]) for repo in admin["repos"]} == {("ada/kite", 2), ("bob/anvil", 1)}
    assert admin["totals"]["private_repos"] == 1
    assert "diary" not in str(admin)


async def test_a_sign_in_from_elsewhere_is_refused(site: Client) -> None:
    await site.get("/auth/sign-in", follow_redirects=False)
    answer = await site.get("/auth/callback?code=stolen&state=other", follow_redirects=False)
    assert answer.headers["location"].endswith("?problem=expired")
    assert (await site.get("/api/stats")).status_code == 401


async def test_writes_need_the_csrf_token(site: Client) -> None:
    await sign_in(site, "ada")
    assert (await site.request("DELETE", "/api/account")).status_code == 403
    assert (await site.get("/api/stats")).status_code == 200


async def test_an_expired_token_is_renewed_once(site: Client) -> None:
    await sign_in(site, "ada")
    await stats(site, "ada/kite")
    fake.access.clear()
    before = fake.renewed
    answers = await asyncio.gather(*(site.get("/api/following/candidates") for _ in range(4)))
    assert [answer.status_code for answer in answers] == [200] * 4
    assert fake.renewed == before + 1


async def test_deleting_an_account_removes_everything(site: Client) -> None:
    await sign_in(site, "ada")
    await stats(site, "ada/kite")
    assert (await write(site, "DELETE", "/api/account")).status_code == 204
    assert fake.revoked[-1] == "ada"
    assert (await site.get("/api/stats")).status_code == 401
    engine = create_async_engine(DSN)
    async with engine.connect() as db:
        for table in ("account", "session", "repo", "traffic", "commits", "downloads"):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    await engine.dispose()


async def test_an_admin_fills_in_the_app(new_site: Client) -> None:
    site = new_site
    form = {"client_id": "client-id", "client_secret": "client-secret", "slug": "repo-stats"}
    await site.get("/")

    async def save(key: str = KEY, **changes: str) -> httpx.Response:
        headers = {"X-CSRFToken": site.cookies.get("repo_stats_csrf") or "", "X-Admin-Key": key}
        return await site.put("/api/app", json=form | changes, headers=headers)

    assert (await site.get("/api/app")).status_code == 404
    assert (await save("")).status_code == 404
    assert (await save("guess")).status_code == 404
    assert "secret is wrong" in (await save(client_secret="wrong")).text
    assert "Can't find" in (await save(slug="other")).text
    assert "doesn't belong" in (await save(client_id="another")).text
    assert "Administration" in (await save(slug="no-traffic")).text
    assert (await site.get("/auth/sign-in", follow_redirects=False)).headers["location"].endswith("?problem=setup")

    saved = await save()
    assert saved.json()["has_secret"]
    assert "client-secret" not in saved.text
    assert (await save(client_secret="")).status_code == 200
    assert (await site.get("/admin", headers={"X-Admin-Key": KEY})).status_code == 200

    await sign_in(site, "bob")
    assert (await write(site, "PUT", "/api/app", json=form)).status_code == 404
    await sign_in(site, "ada")
    assert (await write(site, "PUT", "/api/app", json=form)).status_code == 200


async def test_an_empty_admin_key_opens_nothing(site: Client) -> None:
    assert (await site.get("/admin", headers={"X-Admin-Key": ""})).status_code == 404


async def test_private_repositories_work_with_traffic_only(site: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fake, "traffic_only", True)
    await sign_in(site, "ada")
    await write(site, "POST", "/api/following", json={"name": "ada/diary"})
    found = await stats(site, "ada/kite", "ada/diary")
    assert found["ada/kite"]["commits"]
    assert found["ada/diary"]["views"]
    assert found["ada/diary"]["info"]["issues"] == 4
    assert not found["ada/diary"]["commits"]
    assert (await site.get("/api/stats")).json()["error"] is None


async def test_logs(new_site: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    site, hook = new_site, "https://discord.com/api/webhooks/1/"
    admin = {"X-Admin-Key": KEY}
    await site.get("/", headers={"User-Agent": "Firefox"})
    admin["X-CSRFToken"] = site.cookies.get("repo_stats_csrf") or ""
    assert (await site.put("/api/admin/logs", json={"url": hook + "right"})).status_code in (403, 404)
    assert (await site.put("/api/admin/logs", json={"url": "https://example.com/"}, headers=admin)).status_code == 400
    assert "doesn't know" in (await site.put("/api/admin/logs", json={"url": hook + "x"}, headers=admin)).text
    saved = await site.put("/api/admin/logs", json={"url": hook + "right"}, headers=admin)
    assert saved.json() == {"on": True, "problem": None}

    fake.messages.clear()
    came = {"User-Agent": "Firefox", "Referer": "https://news.example/post", "CF-IPCountry": "NL"}
    for headers in (came, came, {"User-Agent": "Googlebot"}, came | {"X-Offline-Copy": "1"}):
        await site.get("/", headers=headers)
    await site.get("/wp-login.php?token=private")
    monkeypatch.setattr("repo_stats.logs.SUMMARY", timedelta())
    for _ in range(40):
        if fake.messages:
            break
        await asyncio.sleep(0.05)
    [visits] = fake.messages
    assert visits["title"] == "2 page views by 1 person"
    fields = {field["name"]: field["value"] for field in visits["fields"]}
    assert fields["Pages"] == "`testserver.local/`: 2"
    assert fields["Came from"] == "`news.example/post`: 2"
    assert fields["Not found"] == "`testserver.local/wp-login.php`: 1"
    assert "private" not in str(visits)
    assert "127.0.0.1" not in str(visits)


async def test_scripts_have_an_address_of_their_own_per_version(site: Client) -> None:
    script = (await site.get("/")).text.split('type="module" src="')[1].split('"')[0]
    answer = await site.get(f"/{script}")
    assert "immutable" in answer.headers["cache-control"]
    old = await site.get("/assets/older/main.js")
    assert old.text == answer.text
    assert old.headers["cache-control"] == "no-cache"
    assert (await site.get("/assets/older/index.html")).status_code == 404
