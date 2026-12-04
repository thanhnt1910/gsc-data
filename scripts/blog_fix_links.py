#!/usr/bin/env python3
"""Find links in our live MathLogic Blogspot posts that point to mathlogicgames.com pages which no
longer exist, and repoint them to the closest live page.

Env: DRY_RUN (default true: only report), BLOGS (comma-separated blog URLs, default the 8 MathLogic blogs).
Every distinct mathlogicgames.com link in each live post body is requested; a 404/410 is "broken". A broken
link is rewritten only when BROKEN_MAP names a replacement; others are reported and left alone. Query
strings and fragments are kept. Only href values are touched, nothing else in the post body.
Appends changes to data/blogs/link-fix-log.csv and writes data/blogs/link-audit.md.
"""
import csv, datetime as dt, os, re, sys
from urllib.parse import quote, urlsplit, urlunsplit
import requests
import blog_publish as bp

BLOGS = [
    'https://2048strategynotes.blogspot.com/', 'https://powersoftwoclub.blogspot.com/',
    'https://fiveminutepuzzlebreak.blogspot.com/', 'https://homeschoolmathgamescorner.blogspot.com/',
    'https://numbermergepuzzles.blogspot.com/', 'https://timestablescorner.blogspot.com/',
    'https://mathfactspractices.blogspot.com/', 'https://primarymathsgames.blogspot.com/',
]
HOSTS = {'mathlogicgames.com', 'www.mathlogicgames.com'}
SITE = 'https://mathlogicgames.com'
# Pages removed on 2026-12-04 and the closest page that still exists.
BROKEN_MAP = {
    '/blog/times-tables-games-learn-in-the-right-order/': '/multiplication-games/',
    '/blog/how-to-win-2048/': '/games/2048/',
    '/blog/the-history-of-2048-why-its-still-popular/': '/games/2048/',
    '/games/puzzler-kakuro/': '/category/logic-games/',
}
OUT = bp.ROOT / 'data' / 'blogs'
HREF = re.compile(r'''(href\s*=\s*)(["'])(https?://(?:www\.)?mathlogicgames\.com[^"']*)\2''', re.I)
SRC = re.compile(r'''src\s*=\s*(["'])(https?://(?:www\.)?mathlogicgames\.com[^"']*)\1''', re.I)
_status = {}


def status(path):
    if path not in _status:
        try:
            r = requests.get(SITE + path, timeout=30, allow_redirects=True, headers={'User-Agent': 'Mozilla/5.0 link-audit'})
            _status[path] = (r.status_code, urlsplit(r.url).path)
        except requests.RequestException as e:
            _status[path] = (0, str(e)[:60])
    return _status[path]


def norm_path(path):
    path = path or '/'
    if not path.endswith('/') and '.' not in path.rsplit('/', 1)[-1]:
        path += '/'
    return path


def main():
    dry = os.environ.get('DRY_RUN', 'true').lower() in ('1', 'true', 'yes')
    blogs = [b.strip() for b in os.environ.get('BLOGS', '').split(',') if b.strip()] or BLOGS
    session = requests.Session()
    session.headers['Authorization'] = f'Bearer {bp.token()}'
    rows, changes, unmapped, total_links, posts = [], [], [], 0, 0
    images, bad_images = 0, []
    for blog in blogs:
        bid = bp.api(session, 'GET', f'{bp.API}/blogs/byurl?url={quote(blog, safe="")}')['id']
        tok = None
        while True:
            page = bp.api(session, 'GET', f'{bp.API}/blogs/{bid}/posts?maxResults=50&fetchBodies=true&status=live' + (f'&pageToken={tok}' if tok else ''))
            for post in page.get('items', []):
                posts += 1
                body, new_body, edits = post['content'], post['content'], []
                for im in SRC.finditer(body):
                    images += 1
                    code, _ = status(norm_path(urlsplit(im.group(2)).path) if False else urlsplit(im.group(2)).path)
                    if code != 200:
                        bad_images.append((blog, post['title'], im.group(2), code))
                for m in HREF.finditer(body):
                    total_links += 1
                    parts = urlsplit(m.group(3).replace('&amp;', '&'))
                    path = norm_path(parts.path)
                    code, final = status(path)
                    if code == 200:
                        if final != path:
                            rows.append((blog, post['title'], m.group(3), f'redirects to {final}'))
                        continue
                    if code in (404, 410):
                        target = BROKEN_MAP.get(path)
                        if target:
                            fixed = urlunsplit(('https', 'mathlogicgames.com', target, parts.query, parts.fragment)).replace('&', '&amp;')
                            new_body = new_body.replace(m.group(0), f'{m.group(1)}{m.group(2)}{fixed}{m.group(2)}')
                            edits.append((m.group(3), fixed))
                        else:
                            unmapped.append((blog, post['title'], m.group(3), code))
                    else:
                        rows.append((blog, post['title'], m.group(3), f'unknown status {code}'))
                if edits:
                    for old, new in edits:
                        changes.append((blog, post['title'], old, new, post['url']))
                    if not dry:
                        bp.api(session, 'PATCH', f'{bp.API}/blogs/{bid}/posts/{post["id"]}', json={'content': new_body})
            tok = page.get('nextPageToken')
            if not tok:
                break
    today = dt.datetime.now(bp.VN).date().isoformat()
    lines = [f'# Link audit of live MathLogic Blogspot posts, {today}', '',
             f'{posts} live posts, {total_links} links to mathlogicgames.com, {len(_status)} distinct pages checked.', '',
             f'## Broken links {"that would be repointed" if dry else "repointed"} ({len(changes)})', '']
    lines += [f'- {t} ({b}): {o} -> {n}' for b, t, o, n, _ in changes] or ['- none']
    lines += ['', f'## Broken links with no replacement ({len(unmapped)})', '']
    lines += [f'- {t} ({b}): {o} (HTTP {c})' for b, t, o, c in unmapped] or ['- none']
    lines += ['', f'## Images hosted on mathlogicgames.com: {images} used, {len(bad_images)} not loading', '']
    lines += [f'- {t} ({b}): {o} (HTTP {c})' for b, t, o, c in bad_images[:60]] or ['- none']
    lines += ['', f'## Other notes ({len(rows)})', '']
    lines += [f'- {t} ({b}): {o} {n}' for b, t, o, n in rows] or ['- none']
    md = '\n'.join(lines) + '\n'
    print(md)
    (OUT / 'link-audit.md').write_text(md, encoding='utf-8')
    if changes and not dry:
        new = not (OUT / 'link-fix-log.csv').exists()
        with open(OUT / 'link-fix-log.csv', 'a', newline='', encoding='utf-8') as f:
            w = csv.writer(f, lineterminator='\n')
            if new:
                w.writerow(['date', 'blog', 'title', 'old', 'new', 'post_url'])
            for b, t, o, n, u in changes:
                w.writerow([today, b, t, o, n, u])


if __name__ == '__main__':
    main()
