#!/usr/bin/env python3
"""Update the body of posts that are already live on Blogger, from data/blogs/queue.json.

Env: IDS (comma-separated queue ids, required), DRY_RUN (true = only show the diff size).
Each post is found among its blog's live posts by exact title (titles are never changed),
rendered exactly like blog_publish.py (images from IMAGE_BASE, alt text from queue.images),
and patched only when the rendered body differs from the live one. Appends to data/blogs/update-log.csv.
"""
import csv, datetime as dt, json, os, re, sys
from urllib.parse import quote
import requests
import blog_publish as bp

LOG = bp.ROOT / 'data' / 'blogs' / 'update-log.csv'


def render(p, alts):
    html = p['content']
    for img in re.findall(r'<!-- HÌNH: ([^ ]+) -->', html):
        src = bp.image_base(p) + img
        if requests.head(src, timeout=30, allow_redirects=True).status_code != 200:
            raise RuntimeError(f'image not live: {src}')
        tag = (f'<div class="separator" style="text-align:center"><img src="{src}" '
               f'alt="{alts.get(img, "").replace(chr(34), "&quot;")}" style="max-width:100%;height:auto" /></div>')
        html = html.replace(f'<!-- HÌNH: {img} -->', tag)
    if 'LINK_BAI_' in html:
        raise RuntimeError('LINK_BAI placeholder not supported in updates')
    return html


def main():
    ids = [i.strip() for i in os.environ.get('IDS', '').split(',') if i.strip()]
    if not ids:
        sys.exit('IDS is empty')
    dry = os.environ.get('DRY_RUN', '').lower() in ('1', 'true', 'yes')
    q = json.loads(bp.QUEUE.read_text(encoding='utf-8'))
    byid = {p['id']: p for p in q['posts']}
    session = requests.Session()
    session.headers['Authorization'] = f'Bearer {bp.token()}'
    cache, log = {}, []
    for i in ids:
        p = byid[i]
        blog = p['blog']
        if blog not in cache:
            bid = bp.api(session, 'GET', f'{bp.API}/blogs/byurl?url={quote(blog, safe="")}')['id']
            cache[blog] = (bid, {bp.norm(x['title']): x for x in bp.live_posts(session, bid)})
        bid, live = cache[blog]
        post = live.get(bp.norm(p['title']))
        if not post:
            print(f'{i}: not live, skipped ({p["title"]})')
            continue
        html = render(p, q['images'])
        cur = bp.api(session, 'GET', f'{bp.API}/blogs/{bid}/posts/{post["id"]}?fetchBodies=true')['content']
        if cur.strip() == html.strip():
            print(f'{i}: already up to date')
            continue
        print(f'{i}: {"would update" if dry else "updating"} {post["url"]} ({len(cur)} -> {len(html)} chars)', flush=True)
        if not dry:
            bp.api(session, 'PATCH', f'{bp.API}/blogs/{bid}/posts/{post["id"]}', json={'content': html})
            log.append([dt.datetime.now(bp.VN).date().isoformat(), i, blog, p['title'], 'updated', post['url']])
    if log:
        new = not LOG.exists()
        with open(LOG, 'a', newline='', encoding='utf-8') as f:
            w = csv.writer(f, lineterminator='\n')
            if new:
                w.writerow(['date', 'post', 'blog', 'title', 'result', 'detail'])
            w.writerows(log)


if __name__ == '__main__':
    main()
