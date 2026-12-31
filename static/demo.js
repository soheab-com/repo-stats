/* Made-up repositories for the demo. The same numbers on every visit, always ending today. */
export function sample() {
  let seed = 7;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const now = Date.now(), DAY = 86400000, iso = t => new Date(t).toISOString().slice(0, 10);
  const list = [
    // name, description, views on a normal day, stars per day, commits per day, days old, release downloads per day
    ['paperboat', 'Turns a folder of notes into a small website', 190, 1.6, 1.2, 300, 14],
    ['tidepool', 'Watches files and runs a command when they change', 85, .7, .8, 365, 6],
    ['lanternfish', 'Dark mode for old forums', 60, .5, .3, 210, 4],
    ['breadcrumbs.py', 'Async client for a bus timetable', 22, .12, .6, 180, 0],
    ['moth-ui', 'Sheets and menus without a framework', 34, .3, 1.6, 90, 0],
    ['dotfiles', 'Mine, but take what you like', 8, .04, .2, 365, 0],
  ];
  const repos = list.map(([short, description, busy, liked, work, age, downloads], index) => {
    const name = `mira-example/${short}`, views = {}, clones = {}, commits = {}, stars = {}, totals = {};
    let total = 0, saved = 0;
    const launch = 20 + index * 23;
    for (let i = age; i >= 0; i--) {
      const day = iso(now - i * DAY), weekday = new Date(now - i * DAY).getUTCDay(), weekend = weekday % 6 ? 1 : .6;
      const spike = i <= launch && i > launch - 9 ? 1 + 4 * Math.exp(-(launch - i) / 2.2) : 1;
      const level = weekend * spike * (1.15 - .6 * i / age) * (.75 + random() * .5);
      if (i && i <= 120) {
        const seen = Math.round(busy * level), copied = Math.round(busy * .3 * level);
        views[day] = [seen, Math.round(seen * (.42 + random() * .1))];
        clones[day] = [copied, Math.round(copied * .6)];
      }
      const starred = Math.floor(liked * level + random());
      if (starred) { stars[day] = starred; total += starred; }
      const done = random() < .55 * weekend ? Math.round(work * 2.4 * random()) : 0;
      if (done) commits[day] = done;
      if (downloads && i <= 120) totals[day] = saved += Math.round(downloads * level);
    }
    const recent = Object.keys(views).slice(-14), add = (days, at) => recent.reduce((s, d) => s + days[d][at], 0);
    const seen = add(views, 0), people = add(views, 1), part = share => ({ count: Math.round(seen * share), uniques: Math.round(people * share) });
    const page = `/${name}`;
    return {
      info: {
        name, url: `https://github.com/${name}`, description, pushed: new Date(now - (index * 31 + 3) * 3600000).toISOString(), stars: total, forks: Math.round(total / 11), issues: index % 4, pulls: index % 2,
        private: false, traffic: true, star_days: stars, forked_by: [],
        starred_by: ['ada-sample', 'noor-sample', 'jip-sample'].map((login, i) => ({ login, at: new Date(now - (i * 9 + index * 5 + 1) * 3600000).toISOString() })),
        referrers: [{ name: 'Google', ...part(.34) }, { name: 'github.com', ...part(.21) }, { name: 'news.ycombinator.com', ...part(index ? .02 : .17) }, { name: 'reddit.com', ...part(.06) }, { name: 'Bing', ...part(.03) }],
        paths: [{ name: page, ...part(.6) }, { name: `${page}/releases`, ...part(downloads ? .12 : .01) }, { name: `${page}/issues`, ...part(.05) }],
        releases: downloads ? [['v1.4.0', .55, 12], ['v1.3.0', .3, 55], ['v1.2.0', .15, 98]].map(([tag, share, days]) => ({ tag, url: `https://github.com/${name}`, published: new Date(now - days * DAY).toISOString(), downloads: Math.round(saved * share) })) : [],
      },
      views, clones, commits, downloads: totals,
    };
  });
  return { repos, colors: repos.map(r => r.info.name), configured: true, checked: now / 1000, traffic_checked: now / 1000, error: null, signed_out: false, accounts: true };
}
