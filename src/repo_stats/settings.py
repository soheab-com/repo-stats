"""Settings come from a TOML file, with environment variables on top."""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import msgspec
from msgspec import Meta, Struct

CONFIG = Path(os.environ.get("REPO_STATS_CONFIG", Path.home() / ".config/repo-stats/config.toml"))


class GitHubApp(Struct, frozen=True, forbid_unknown_fields=True):
    client_id: str = ""
    client_secret: str = ""
    slug: str = ""
    """The name in the app's address, github.com/apps/<slug>."""
    api_url: str = "https://api.github.com"
    web_url: str = "https://github.com"

    @property
    def ready(self) -> bool:
        """Without these nobody can sign in. The front page and the demo still work."""
        return bool(self.client_id and self.client_secret and self.slug)


class Settings(Struct, frozen=True, forbid_unknown_fields=True, dict=True):
    dsn: str
    secret_key: Annotated[str, Meta(min_length=32)]
    """Encrypts the stored GitHub tokens."""
    url: str = "http://127.0.0.1:8808"
    """Where people open the site, without a slash at the end."""
    host: str = "127.0.0.1"
    port: Annotated[int, Meta(ge=1, le=65535)] = 8808
    github: GitHubApp = GitHubApp()
    allowed: list[str] = []
    """GitHub names that may sign in. Empty means everyone."""
    admins: list[int] = []
    """GitHub user IDs that may open the admin page. Names can change hands, IDs can't."""
    admin_key: Annotated[str, Meta(pattern="^(.{32,})?$")] = ""
    """A proxy with its own login sends this as X-Admin-Key for people who may open the admin page."""

    @cached_property
    def cookie_path(self) -> str:
        return urlsplit(self.url).path or "/"

    @property
    def secure(self) -> bool:
        return self.url.startswith("https://")


VARIABLES: dict[str, tuple[str, ...]] = {
    "REPO_STATS_DSN": ("dsn",),
    "REPO_STATS_SECRET_KEY": ("secret_key",),
    "REPO_STATS_URL": ("url",),
    "REPO_STATS_HOST": ("host",),
    "REPO_STATS_PORT": ("port",),
    "REPO_STATS_ALLOWED": ("allowed",),
    "REPO_STATS_ADMINS": ("admins",),
    "REPO_STATS_ADMIN_KEY": ("admin_key",),
    "REPO_STATS_GITHUB_CLIENT_ID": ("github", "client_id"),
    "REPO_STATS_GITHUB_CLIENT_SECRET": ("github", "client_secret"),
    "REPO_STATS_GITHUB_SLUG": ("github", "slug"),
}


def load_settings(path: Path = CONFIG, env: Mapping[str, str] = os.environ) -> Settings:
    data: dict[str, Any] = msgspec.toml.decode(path.read_bytes()) if path.is_file() else {}
    for variable, keys in VARIABLES.items():
        if value := env.get(variable):
            target = data.setdefault(keys[0], {}) if len(keys) == 2 else data
            target[keys[-1]] = value.replace(",", " ").split() if keys in (("allowed",), ("admins",)) else value
    try:
        return msgspec.convert(data, Settings, strict=False)
    except msgspec.ValidationError as exc:
        raise SystemExit(f"Check the settings in {path}: {exc}") from exc
