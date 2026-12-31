# repo-stats

A private page with live numbers for my public GitHub repositories: views, visitors, clones, stars, commits, downloads and where people come from. It runs at soheab.com/private/repos/.

GitHub deletes traffic numbers after 14 days. This saves each day in `data/stats.db`, so the charts keep going back further. Don't delete that file: the older days can't be fetched again.

- Stars, forks, issues and pushes are checked every minute. Open pages update by themselves.
- Traffic, referrers and downloads are fetched every 30 minutes. GitHub itself publishes traffic about a day late.
- New public repositories show up on their own. Forks and archived repositories are left out. Owners and chart colors are set in `src/repo_stats/config.py`.

There is no login in the app. It listens on 127.0.0.1:8808 and Caddy only lets the owner through.

## Running it

It uses the token of the signed-in `gh` CLI. Traffic needs push access to the repositories.

```sh
uv sync
systemctl --user restart repo-stats
```

Files in `static/` are read on every request, so a reload is enough after changing them.
