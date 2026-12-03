#!/usr/bin/env python3
"""List the published posts of our Blogspot blogs and check their links to us.

Uses the Blogger API v3 (www.googleapis.com), not the blogspot.com pages,
so it is not hit by the rate limit Google applies to automated page
fetches. Authenticates with the same service account as fetch_gsc.py; the
Blogger API must be enabled in that Google Cloud project.

For each blog URL in BLOGS (comma-separated) it records every live post:
title, URL, publish date, and every link to mathlogicgames.com in the post
body with its rel (dofollow unless rel has nofollow, ugc or sponsored).

Writes data/blogs/status.csv and data/blogs/status.md, and prints the md.
Drafts and scheduled posts are not visible to the API and are not listed.
"""

import csv
import re
import datetime as dt
import os
import sys
from html.parser import HTMLParser
from urllib.parse import quote

from fetch_gsc import DATA, ApiError, call, make_session

API = 'https://www.googleapis.com/blogger/v3'
SCOPES = ['https://www.googleapis.com/auth/blogger.readonly']
DEFAULT_BLOGS = [
    'https://2048strategynotes.blogspot.com/',
    'https://powersoftwoclub.blogspot.com/',
    'https://fiveminutepuzzlebreak.blogspot.com/',
    'https://homeschoolmathgamescorner.blogspot.com/',
    'https://numbermergepuzzles.blogspot.com/',
    'https://timestablescorner.blogspot.com/',
    'https://mathfactspractices.blogspot.com/',
    'https://primarymathsgames.blogspot.com/',
    'https://blockpuzzlenotes.blogspot.com/',
]
TARGET = 'mathlogicgames.com'
OUT = DATA / 'blogs'
COLS = ['checked', 'blog', 'blog_name', 'title', 'url', 'published', 'links_to_us', 'link_targets', 'rels', 'placeholders']


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            a = dict(attrs)
            if TARGET in (a.get('href') or ''):
                self.links.append((a['href'], (a.get('rel') or '').lower()))


def follow_state(links):
    if not links:
        return 'none'
    states = {'nofollow' if any(x in rel for x in ('nofollow', 'ugc', 'sponsored')) else 'dofollow' for _, rel in links}
    return states.pop() if len(states) == 1 else 'mixed'


def main():
    blogs = [b.strip() for b in os.environ.get('BLOGS', '').split(',') if b.strip()] or DEFAULT_BLOGS
    session = make_session(SCOPES)
    today = dt.date.today().isoformat()
    rows, notes = [], []
    for blog in blogs:
        try:
            info = call(session, 'GET', f'{API}/blogs/byurl?url={quote(blog, safe="")}')
        except ApiError as e:
            if e.status == 403 and ('has not been used' in str(e) or 'disabled' in str(e)):
                sys.exit('The Blogger API is not enabled for this Google Cloud project. '
                         'Enable "Blogger API v3" in the Cloud Console (APIs & Services > Library), then re-run.\n' + str(e)[:600])
            notes.append(f'{blog}: not found or not readable (HTTP {e.status})')
            continue
        url = f'{API}/blogs/{info["id"]}/posts?maxResults=100&fetchBodies=true&status=live'
        items, token = [], None
        while True:
            page = call(session, 'GET', url + (f'&pageToken={token}' if token else ''))
            items += page.get('items', [])
            token = page.get('nextPageToken')
            if not token:
                break
        if not items:
            notes.append(f'{blog} ({info.get("name", "")}): no published posts')
        for p in items:
            parser = Links()
            parser.feed(p.get('content') or '')
            rows.append({
                'checked': today, 'blog': info.get('url', blog), 'blog_name': info.get('name', ''),
                'title': p.get('title', ''), 'url': p.get('url', ''), 'published': (p.get('published') or '')[:10],
                'links_to_us': follow_state(parser.links), 'link_targets': len(parser.links),
                'rels': ';'.join(sorted({r or '(none)' for _, r in parser.links})),
                'placeholders': ';'.join(sorted(set(re.findall(r'LINK_BAI_\w+', p.get('content') or '')))),
            })
    rows.sort(key=lambda r: (r['blog'], r['published'], r['title']))
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / 'status.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, COLS, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    md = [f'# Blog posts, checked {today}', '', '| Blog | Title | Published | Links to us | Left to fix | URL |', '|---|---|---|---|---|---|']
    md += [f"| {r['blog_name']} | {r['title']} | {r['published']} | {r['links_to_us']} ({r['link_targets']}) | {r['placeholders'] or '-'} | {r['url']} |" for r in rows]
    if notes:
        md += ['', '## Notes', ''] + [f'- {n}' for n in notes]
    text = '\n'.join(md) + '\n'
    (OUT / 'status.md').write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
