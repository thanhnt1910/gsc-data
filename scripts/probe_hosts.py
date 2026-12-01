#!/usr/bin/env python3
"""Probe how host variants answer (no redirects followed) and what Google says about them.

Prints, for each URL in URLS (comma-separated): status, Location header,
canonical link, and, for MathLogic URLs, the URL Inspection verdict
(coverageState, googleCanonical, lastCrawlTime). Read-only.
"""
import os
import re
import sys

import requests

from fetch_gsc import ApiError, call, make_session, pick_site
from inspect_index import INSPECT

URLS = [u.strip() for u in os.environ.get('URLS', '').split(',') if u.strip()]


def main():
    session = make_session()
    site = pick_site(session)
    print(f'Property: {site}')
    for u in URLS:
        try:
            r = requests.get(u, allow_redirects=False, timeout=30,
                             headers={'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'})
            canon = re.search(r'<link rel="canonical" href="([^"]+)"', r.text)
            print(f'\n{u}\n  HTTP {r.status_code}  Location: {r.headers.get("location", "-")}  canonical: {canon.group(1) if canon else "-"}  bytes: {len(r.content)}')
        except requests.RequestException as e:
            print(f'\n{u}\n  request failed: {str(e)[:150]}')
        try:
            res = call(session, 'POST', INSPECT, {'inspectionUrl': u, 'siteUrl': site, 'languageCode': 'en-US'})
            s = res.get('inspectionResult', {}).get('indexStatusResult', {})
            print(f'  Google: {s.get("coverageState")} | lastCrawl {s.get("lastCrawlTime", "-")[:10]} | googleCanonical {s.get("googleCanonical", "-")} | userCanonical {s.get("userCanonical", "-")}')
        except ApiError as e:
            print(f'  inspection failed: {str(e).splitlines()[0][:150]}')


if __name__ == '__main__':
    main()
