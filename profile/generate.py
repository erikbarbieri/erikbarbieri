"""Generate self-contained profile SVGs using GitHub's GraphQL API."""
import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent


def graphql(query, variables):
    req = Request('https://api.github.com/graphql',
                  data=json.dumps({'query': query, 'variables': variables}).encode(),
                  headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
                           'Content-Type': 'application/json', 'User-Agent': 'profile-graphics'})
    with urlopen(req, timeout=45) as response:
        result = json.load(response)
    if result.get('errors'):
        raise RuntimeError(str(result['errors']))
    return result['data']['user']


def fetch(login):
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=364)
    counts = graphql('''query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) { contributionsCollection(from: $from, to: $to) {
        totalCommitContributions totalPullRequestContributions totalIssueContributions
        contributionCalendar { totalContributions }
      } }
    }''', {'login': login, 'from': start.isoformat(), 'to': now.isoformat()})['contributionsCollection']
    stars, sizes, colors, cursor = 0, Counter(), {}, None
    while True:
        page = graphql('''query($login: String!, $cursor: String) {
          user(login: $login) {
            repositories(first: 50, after: $cursor, ownerAffiliations: [OWNER],
                         privacy: PUBLIC, isFork: false) {
              pageInfo { hasNextPage endCursor }
              nodes { name stargazerCount languages(first: 100, orderBy: {field: SIZE, direction: DESC}) {
                edges { size node { name color } }
              } }
            }
          }
        }''', {'login': login, 'cursor': cursor})['repositories']
        for repo in page['nodes']:
            stars += repo['stargazerCount']
            # Do not let the profile graphic generator skew the language distribution.
            if repo['name'].casefold() == login.casefold():
                continue
            for edge in repo['languages']['edges']:
                lang = edge['node']['name']
                sizes[lang] += edge['size']
                colors[lang] = edge['node']['color'] or '#848d97'
        if not page['pageInfo']['hasNextPage']:
            break
        cursor = page['pageInfo']['endCursor']
    metrics = [('Stars', stars), ('Commits', counts['totalCommitContributions']),
               ('Pull requests', counts['totalPullRequestContributions']),
               ('Issues', counts['totalIssueContributions']),
               ('Contributions', counts['contributionCalendar']['totalContributions'])]
    return metrics, sizes, colors


def svg(height, title, content):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="{height}" viewBox="0 0 720 {height}" role="img" aria-label="{escape(title, quote=True)}">
  <title>{escape(title)}</title>
  <style>
    .bg {{ fill:#ffffff; stroke:#d1d9e0; }} .heading,.value {{fill:#1f2328;}} .muted {{fill:#59636e;}} .track {{fill:#eaeef2;}}
    text {{font-family: -apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;}}
    @media (prefers-color-scheme: dark) {{ .bg {{fill:#0d1117;stroke:#30363d;}} .heading,.value {{fill:#e6edf3;}} .muted {{fill:#9198a1;}} .track {{fill:#21262d;}} }}
  </style>
  <rect class="bg" x="0.5" y="0.5" width="719" height="{height-1}" rx="9"/>
  {content}
</svg>\n'''


def text(x, y, value, cls='heading', size=14, bold=False, anchor='start'):
    return f'<text x="{x}" y="{y}" class="{cls}" font-size="{size}" font-weight="{600 if bold else 400}" text-anchor="{anchor}">{escape(str(value))}</text>'


def activity(metrics, preview=False):
    title = 'GitHub activity'
    body = [text(24, 32, title, size=19, bold=True),
            text(24, 53, 'Stars on public personal repositories · Activity over the last 365 days', 'muted', 12)]
    if metrics is None:
        body.append(text(24, 92, 'Awaiting the first GitHub Actions refresh.', 'muted'))
        return svg(114, title, '\n'.join(body))
    for i, (label, number) in enumerate(metrics):
        x = 24 + i * 139
        body += [text(x, 91, f'{number:,}', 'value', 25, True), text(x, 114, label, 'muted', 13)]
    if preview:
        body.append(text(24, 145, 'Illustrative data only - not actual account statistics.', 'muted', 12))
    return svg(163 if preview else 136, title, '\n'.join(body))


def languages(sizes, colors, preview=False):
    title = 'Most used languages'
    body = [text(24, 32, title, size=19, bold=True),
            text(24, 53, 'Public personal non-fork repositories · Share of detected code by bytes', 'muted', 12)]
    if not sizes:
        body.append(text(24, 92, 'Awaiting the first refresh or no detected languages.', 'muted'))
        return svg(114, title, '\n'.join(body))
    total = sum(sizes.values())
    entries = sizes.most_common(10)
    # Two columns of up to five languages, with proportional bars.
    for i, (lang, size) in enumerate(entries):
        col, row = i // 5, i % 5
        x, y = 24 + 348 * col, 84 + 38 * row
        fraction = size / total
        color = colors.get(lang, '#848d97')
        if not (len(color) == 7 and color[0] == '#' and all(c in '0123456789abcdefABCDEF' for c in color[1:])):
            color = '#848d97'
        body.extend([text(x, y, lang, size=13, bold=True), text(x+324, y, f'{fraction:.1%}', 'muted', 12, anchor='end'),
                     f'<rect class="track" x="{x}" y="{y+8}" width="324" height="6" rx="3"/>',
                     f'<rect x="{x}" y="{y+8}" width="{max(1,324*fraction):.2f}" height="6" rx="3" fill="{color}"/>'])
    h = 84 + 38 * (min(5, len(entries))-1) + 30
    if preview:
        body.append(text(24, h, 'Illustrative data only - not actual account statistics.', 'muted', 12))
        h += 18
    return svg(h, title, '\n'.join(body))


def main():
    metrics, sizes, colors = fetch(os.environ.get('PROFILE_LOGIN', 'erikbarbieri'))
    # Complete both API queries before replacing either graphic.
    (ROOT / 'activity.svg').write_text(activity(metrics), encoding='utf-8')
    (ROOT / 'languages.svg').write_text(languages(sizes, colors), encoding='utf-8')


if __name__ == '__main__':
    main()
