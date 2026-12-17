#!/usr/bin/env python3
"""Show what URL Inspection says about sitemaps and referring pages for a sample of URLs.

Sites are given in SITES as 'property=https://sitemap-url' pairs, comma separated.
Prints, per site, how many sampled URLs have a sitemap listed, which sitemaps
they name, and a few full rows. Read-only; writes nothing.
"""
import collections
import os
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import requests

from fetch_gsc import ApiError, call, make_session

INSPECT = 'https://searchconsole.googleapis.com/v1/urlInspection/index:inspect'
NS = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}


def urls_of(url, depth=0):
    root = ET.fromstring(requests.get(url, timeout=60).content)
    kids = [e.text.strip() for e in root.findall('sm:sitemap/sm:loc', NS)]
    if kids and depth < 3:
        return [u for k in kids for u in urls_of(k, depth + 1)]
    return [e.text.strip() for e in root.findall('sm:url/sm:loc', NS)]


def main():
    n = int(os.environ.get('SAMPLE', '60'))
    session = make_session()
    entries = call(session, 'GET', 'https://www.googleapis.com/webmasters/v3/sites').get('siteEntry', [])
    props = [e['siteUrl'] for e in entries]
    for pair in os.environ['SITES'].split(','):
        hint, sm = pair.split('=', 1)
        site = next(p for p in sorted(props, key=lambda u: not u.startswith('sc-domain:')) if hint in p)
        allu = sorted(set(urls_of(sm)))
        step = max(1, len(allu) // n)
        sample = allu[::step][:n]
        def one(u):
            try:
                r = call(session, 'POST', INSPECT, {'inspectionUrl': u, 'siteUrl': site, 'languageCode': 'en-US'})
            except ApiError as e:
                return u, {'error': str(e)[:80]}
            return u, r.get('inspectionResult', {}).get('indexStatusResult', {})
        with ThreadPoolExecutor(4) as pool:
            res = list(pool.map(one, sample))
        print(f'\n## {site}: sitemap {sm}, {len(allu)} URLs, sampled {len(res)}')
        by = collections.Counter()
        names = collections.Counter()
        for u, s in res:
            has = bool(s.get('sitemap'))
            by[(s.get('coverageState', 'error'), 'sitemap listed' if has else 'NO sitemap')] += 1
            for x in s.get('sitemap', []):
                names[x] += 1
        for k, v in sorted(by.items()):
            print(f'  {k[0]:45} {k[1]:15} {v}')
        print('  sitemaps named:', dict(names))
        rows = res if os.environ.get('ALL_ROWS') else res[:5]
        if os.environ.get('ALL_ROWS'):
            print('\n| URL | Trang thai | Lan doc gan nhat | Canonical Google khac? |')
            print('|---|---|---|---|')
            for u, s in sorted(rows, key=lambda r: r[1].get('lastCrawlTime') or ''):
                gc = s.get('googleCanonical')
                diff = 'co: ' + gc if gc and gc != s.get('userCanonical') else ''
                print(f"| {u} | {s.get('coverageState', s.get('error'))} | {s.get('lastCrawlTime')} | {diff} |")
        else:
            for u, s in rows:
                print('  ', u, '|', s.get('coverageState'), '| sitemap=', s.get('sitemap'), '| referring=', len(s.get('referringUrls', [])), '| lastCrawl=', s.get('lastCrawlTime'))


if __name__ == '__main__':
    main()
