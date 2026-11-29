#!/usr/bin/env python3
"""Publish now, one by one, posts that are scheduled in Blogger.

For posts the owner already scheduled by hand (images uploaded in Blogger)
but wants live today. Only posts whose title is in TITLES are touched, so
nothing else that happens to be scheduled is published.

Order: the TITLES order. Between two posts it waits SPACING_MINUTES. Before
publishing a post it replaces any LINK_BAI_x_y left in it with the URL of
post x.y (looked up by title among the blog's live posts), so the second
post of a blog links to the first one, published earlier in this run.

Uses the same BLOGGER_* secrets as blog_publish.py. With DRY_RUN=true it
only lists what it would do.
"""

import datetime as dt
import os
import re
import sys
import time
from urllib.parse import quote

import requests

from blog_publish import API, api, live_posts, norm, token

# post id -> (blog, title). Lot 1 posts 2.1-4.2.
POSTS = {
    '2.1': ('https://powersoftwoclub.blogspot.com/', 'What 2048 Teaches About Powers of Two'),
    '3.1': ('https://fiveminutepuzzlebreak.blogspot.com/', 'Why a Five-Minute Number Puzzle Makes a Good Break'),
    '4.1': ('https://homeschoolmathgamescorner.blogspot.com/', 'Using 2048 to Practise Doubling and Halving'),
    '2.2': ('https://powersoftwoclub.blogspot.com/', 'A Doubling Warm-Up for Kids Using 2048'),
    '3.2': ('https://fiveminutepuzzlebreak.blogspot.com/', 'How to Play 2048 in Short Sessions'),
    '4.2': ('https://homeschoolmathgamescorner.blogspot.com/', 'Planning a Week Around One Free Math Game'),
}
SPACING = int(os.environ.get('SPACING_MINUTES') or 30)


def posts_by_status(session, blog_id, status):
    out, tok = [], None
    while True:
        url = f'{API}/blogs/{blog_id}/posts?maxResults=100&fetchBodies=true&status={status}&view=ADMIN'
        page = api(session, 'GET', url + (f'&pageToken={tok}' if tok else ''))
        out += page.get('items', [])
        tok = page.get('nextPageToken')
        if not tok:
            return out


def main():
    dry = os.environ.get('DRY_RUN', '').lower() in ('1', 'true', 'yes')
    session = requests.Session()
    session.headers['Authorization'] = f'Bearer {token()}'
    ids, live, sched = {}, {}, {}
    for blog, _ in POSTS.values():
        if blog in ids:
            continue
        ids[blog] = api(session, 'GET', f'{API}/blogs/byurl?url={quote(blog, safe="")}')['id']
        live[blog] = {norm(p['title']): p['url'] for p in live_posts(session, ids[blog])}
        sched[blog] = {norm(p['title']): p for p in posts_by_status(session, ids[blog], 'scheduled')}
        print(f'{blog}: {len(live[blog])} live, {len(sched[blog])} scheduled')

    titles = {k: t for k, (_, t) in POSTS.items()}
    done = 0
    for key, (blog, title) in POSTS.items():
        if norm(title) in live[blog]:
            print(f'{key}: already live at {live[blog][norm(title)]}')
            continue
        post = sched[blog].get(norm(title))
        if not post:
            print(f'{key}: not found among scheduled posts on {blog} (title must match "{title}")')
            continue
        content = post.get('content') or ''
        fixes = {}
        for a, b in sorted(set(re.findall(r'LINK_BAI_(\d+)_(\d+)', content))):
            url = live[blog].get(norm(titles.get(f'{a}.{b}', '')))
            if url:
                fixes[f'LINK_BAI_{a}_{b}'] = url
        if dry:
            print(f'{key}: would publish now "{title}" (scheduled for {post.get("published")})'
                  + (f', and fill {", ".join(fixes)}' if fixes else ''))
            continue
        if done:
            print(f'Waiting {SPACING} minutes before the next post...', flush=True)
            time.sleep(SPACING * 60)
            # Access tokens last an hour: get a fresh one after every wait.
            session.headers['Authorization'] = f'Bearer {token()}'
        if fixes:
            for k, v in fixes.items():
                content = content.replace(k, v)
            api(session, 'PATCH', f'{API}/blogs/{ids[blog]}/posts/{post["id"]}', json={'content': content})
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        res = api(session, 'POST', f'{API}/blogs/{ids[blog]}/posts/{post["id"]}/publish?publishDate={quote(now)}')
        live[blog][norm(title)] = res.get('url', '')
        print(f'{key}: published {res.get("url")} at {res.get("published")}', flush=True)
        left = re.findall(r'LINK_BAI_\w+', content)
        if left:
            print(f'{key}: WARNING, still contains {", ".join(sorted(set(left)))}')
        done += 1
    print(f'Done: {done} published.')


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
