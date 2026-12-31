# Repo stats

GitHub shows who visits your repositories, but only for the last 14 days. Repo stats saves those numbers every day and puts them in charts: views, visitors, clones, stars, commits, release downloads, and where people come from.

It runs at [soheab.com/repos-stats](https://soheab.com/repos-stats/), and you can host your own.

![The dashboard with sample numbers](docs/screenshot.png)

People sign in with GitHub and pick what they want to follow. Everyone sees only their own numbers. The front page has a demo with sample numbers, so you can look around without an account.

- Stars, forks, issues and commits are checked every minute while someone is looking, and every 4 hours otherwise. Open pages update by themselves.
- Traffic is fetched every 30 minutes while someone is looking, and every 4 hours otherwise. GitHub publishes it about a day late.
- You can follow any public repository, but GitHub only gives views and clones to people who can push to it.
- You can install it as an app on a phone or computer, from the browser's menu.
- Private repositories work too, once you give the app access to them on GitHub.

## Running your own

You need Python 3.13 or newer, [uv](https://docs.astral.sh/uv/) and PostgreSQL.

```sh
git clone https://github.com/soheab-com/repo-stats
cd repo-stats
uv sync
createdb repo_stats
```

### The GitHub App

Sign-in goes through a GitHub App of your own. You can fill it in on the admin page, which has a link to GitHub's form with everything set for your address. That needs a way into the admin page first, see [below](#the-admin-page). Or do it by hand:

1. [Open the form](https://github.com/settings/apps/new?name=my-repo-stats&url=http://127.0.0.1:8808&callback_urls[]=http://127.0.0.1:8808/auth/callback&setup_url=http://127.0.0.1:8808/auth/sign-in&public=true&webhook_active=false&administration=read&contents=read&issues=read&pull_requests=read). Change the name, and change `http://127.0.0.1:8808` to your own address in all three places if you have one.
2. Leave "Expire user authorization tokens" on, and "Request user authorization (OAuth) during installation" off.
3. Create the app and generate a client secret.
4. Put the client ID, the secret and the last part of the app's address, `github.com/apps/<slug>`, in the settings.

All permissions are read-only. "Administration" is where GitHub put traffic. "Contents", "Issues" and "Pull requests" are only for private repositories. You can leave those three out, and then private repositories have no commits or releases.

### Settings

They go in `~/.config/repo-stats/config.toml`. Set `REPO_STATS_CONFIG` to keep the file somewhere else.

```toml
dsn = "postgresql+asyncpg:///repo_stats?host=/var/run/postgresql"
secret_key = ""    # openssl rand -hex 32
url = "http://127.0.0.1:8808"
admins = []        # GitHub user IDs, see https://api.github.com/users/<name>

# Leave this out to fill it in on the admin page.
[github]
client_id = ""
client_secret = ""
slug = ""
```

| Setting | Variable | What it does |
| --- | --- | --- |
| `dsn` | `REPO_STATS_DSN` | The database. Tables are created on the first start. |
| `secret_key` | `REPO_STATS_SECRET_KEY` | Encrypts the saved GitHub tokens. At least 32 characters. If you change it, everyone has to sign in again. |
| `url` | `REPO_STATS_URL` | Where people open the site, without a slash at the end. A path like `https://example.com/stats` works too. |
| `host`, `port` | `REPO_STATS_HOST`, `REPO_STATS_PORT` | Where the server listens. `127.0.0.1` and `8808` unless you change them. |
| `allowed` | `REPO_STATS_ALLOWED` | GitHub names that may sign in. Leave it out to let everyone in. |
| `admins` | `REPO_STATS_ADMINS` | GitHub user IDs that may open the admin page. |
| `admin_key` | `REPO_STATS_ADMIN_KEY` | Lets a proxy decide who is an admin. At least 32 characters. |
| `github.client_id` | `REPO_STATS_GITHUB_CLIENT_ID` | From the GitHub App. |
| `github.client_secret` | `REPO_STATS_GITHUB_CLIENT_SECRET` | From the GitHub App. |
| `github.slug` | `REPO_STATS_GITHUB_SLUG` | From the GitHub App. |

Variables win over the file. Separate lists with commas or spaces.

Start it with `uv run repo-stats`. Run one process only, because the updates happen inside it.

### Behind a proxy

This is all Caddy needs:

```
stats.example.com {
	reverse_proxy 127.0.0.1:8808
}
```

To put it under a path, let the proxy remove that path and keep it in `url`:

```
handle_path /stats/* {
	reverse_proxy 127.0.0.1:8808
}
```

## The admin page

There are two ways into `/admin`. People whose GitHub ID is in `admins` can open it after signing in. Or, if your proxy already has a login of its own, set `admin_key` and let the proxy send it as `X-Admin-Key` for the people who may go in. In Caddy that looks like this, behind your `forward_auth`:

```
reverse_proxy 127.0.0.1:8808 {
	header_up X-Admin-Key {file./etc/repo-stats/admin-key}
}
```

It shows how many people there are, when they joined and were last around, which public repositories are followed most, totals over all accounts, and the size of the database. Private repositories are counted but not named, and nobody's own traffic is shown.

## Logs

On the admin page you can fill in a Discord webhook. It then gets a message when someone joins, signs in or deletes their account, when the GitHub App changes, and when something breaks. Visits come as one summary every 10 minutes, with the pages by their full address, where people came from, countries and browsers. Countries need Cloudflare in front of the site.

## Privacy

For each person it saves their GitHub ID and name, an encrypted token, and the numbers of what they follow. "Delete my account" in the settings removes all of that and takes back the app's access. Nothing loads from other sites.

If you turn on logs, visits are counted by page, country, browser and referring page. IP addresses are only used to tell visitors apart within a summary, and aren't saved or sent.

## Working on it

The server is [Litestar](https://litestar.dev) with msgspec and SQLAlchemy. The page is plain JavaScript in `static/`, without a build step.

```sh
createdb repo_stats_test    # the tests empty this one
uv run pytest
uv run ruff check . && uv run pyright
```

`tests/fake_github.py` is a small stand-in for GitHub. Start it with `uv run uvicorn tests.fake_github:app --port 9911` and set `api_url` and `web_url` under `[github]` to `http://127.0.0.1:9911`. The other three can be anything. Then you can sign in without a real app.

## License

[MPL 2.0](LICENSE)
