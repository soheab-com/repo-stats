"""The GitHub App this site signs people in with. It's in the settings file, or an admin fills it in on the site."""

from __future__ import annotations

from urllib.parse import urlencode, urlsplit

import httpx
import msgspec
from msgspec import Struct, structs

from ..db.store import Store
from ..errors import GitHubError, NotUsable
from ..schemas import AppView
from ..settings import GitHubApp, Settings
from .tokens import TokenAnswer


class PublicApp(Struct, frozen=True):
    """What GitHub tells anyone about an app."""

    client_id: str = ""
    permissions: dict[str, str] = {}


class Registration:
    def __init__(self, settings: Settings, store: Store, client: httpx.AsyncClient) -> None:
        self.app = settings.github
        self.fixed = settings.github.ready
        """The settings file wins, so then it can't be changed on the site."""
        self._settings = settings
        self._store = store
        self._client = client

    async def load(self) -> None:
        if not self.fixed and (saved := await self._store.saved_app()):
            self.app = structs.replace(self.app, **saved)

    def view(self) -> AppView:
        url, host = self._settings.url, urlsplit(self._settings.url).hostname
        query = urlencode(
            {
                "name": f"Repo stats {host}"[:34],
                "url": url,
                "callback_urls[]": f"{url}/auth/callback",
                "setup_url": f"{url}/auth/sign-in",
                "public": "true",
                "webhook_active": "false",
                "administration": "read",
                # Only for private repositories. Without these they have no commits or releases.
                "contents": "read",
                "issues": "read",
                "pull_requests": "read",
            }
        )
        return AppView(
            client_id=self.app.client_id,
            slug=self.app.slug,
            has_secret=bool(self.app.client_secret),
            fixed=self.fixed,
            register_url=f"{self.app.web_url}/settings/apps/new?{query}",
        )

    async def change(self, client_id: str, client_secret: str, slug: str) -> None:
        """Use another app, or a new secret. Checked with GitHub first, because a mistake would lock everyone out."""
        if self.fixed:
            raise NotUsable("The GitHub App is in the settings file, so change it there")
        if not client_secret:
            if not self.app.client_secret or client_id != self.app.client_id:
                raise NotUsable("Fill in the client secret")
            client_secret = self.app.client_secret
        app = structs.replace(self.app, client_id=client_id, client_secret=client_secret, slug=slug)
        await self._check_name(app)
        await self._check_secret(app)
        await self._store.save_app({"client_id": client_id, "client_secret": client_secret, "slug": slug})
        self.app = app

    async def _check_name(self, app: GitHubApp) -> None:
        response = await self._ask("GET", f"/apps/{app.slug}")
        if response.status_code == 404:
            raise NotUsable(f"Can't find github.com/apps/{app.slug}. Check the name, and that the app is public.")
        found = self._read(response, PublicApp)
        if found.client_id and found.client_id != app.client_id:
            raise NotUsable(f"That client ID doesn't belong to github.com/apps/{app.slug}")
        if "administration" not in found.permissions:
            raise NotUsable("The app can't read traffic yet. Give it read-only access to Administration on GitHub.")

    async def _check_secret(self, app: GitHubApp) -> None:
        """Try to sign in with a code that can't be right. GitHub looks at the client ID and secret first."""
        response = await self._ask(
            "POST",
            f"{app.web_url}/login/oauth/access_token",
            data={"client_id": app.client_id, "client_secret": app.client_secret, "code": "check"},
            headers={"Accept": "application/json"},
        )
        if response.status_code == 404:
            raise NotUsable("GitHub doesn't know this client ID")
        answer = self._read(response, TokenAnswer)
        if answer.error == "incorrect_client_credentials":
            raise NotUsable("GitHub says the client secret is wrong")
        if answer.error != "bad_verification_code":
            raise GitHubError(f"GitHub wouldn't check the client secret ({answer.error})")

    async def _ask(self, method: str, url: str, **options: object) -> httpx.Response:
        try:
            return await self._client.request(method, url, **options)  # pyright: ignore[reportArgumentType]
        except httpx.HTTPError as exc:
            raise GitHubError(f"Couldn't reach GitHub ({type(exc).__name__})") from exc

    @staticmethod
    def _read[T](response: httpx.Response, answer: type[T]) -> T:
        if response.is_error:
            raise GitHubError(f"GitHub answered {response.status_code}. Try again in a moment.", response.status_code)
        try:
            return msgspec.json.decode(response.content, type=answer)
        except msgspec.DecodeError as exc:
            raise GitHubError("GitHub sent something unexpected") from exc
