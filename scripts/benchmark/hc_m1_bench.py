#!/usr/bin/env python3
"""Benchmark the local HC-M1 proxy with an enrolled test token and a fresh rate-limit window."""

import argparse
import asyncio
from collections import Counter
import json
import math
import os
import re
import secrets
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROADMAP = '/api/roadmaps/current/map'
AGENT = '/api/assistant/health'
METRICS = re.compile(r'^(studypilot_(?:auth|roadmap)_cache_total)\{([^}]*)\}\s+(\S+)')
LABEL = re.compile(r'(\w+)="([^"]*)"')


def request(base, path, token=None):
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    start = time.perf_counter()
    try:
        response = urlopen(Request(base + path, headers=headers), timeout=10)
    except HTTPError as error:
        response = error
    except (URLError, TimeoutError):
        return 0, (time.perf_counter() - start) * 1000, '', '', ''
    with response:
        body = response.read()
        return (response.status, (time.perf_counter() - start) * 1000,
                response.headers.get('X-Upstream-Addr', ''), response.headers.get('Retry-After', ''),
                body.decode() if path.startswith('/hc-m1/metrics/') else '')


async def traffic(base, path, tokens, concurrency, repeat=1):
    limit = asyncio.Semaphore(concurrency)

    async def worker(token):
        async with limit:
            return [await asyncio.to_thread(request, base, path, token) for _ in range(repeat)]

    start = time.perf_counter()
    batches = await asyncio.gather(*(worker(token) for token in tokens))
    return [row for batch in batches for row in batch], time.perf_counter() - start


def report(name, results, elapsed):
    durations = sorted(row[1] for row in results)
    return {
        'scenario': name,
        'qps': round(len(results) / elapsed, 2),
        **{f'p{percentile}_ms': round(durations[math.ceil(len(durations) * percentile / 100) - 1], 2)
           for percentile in (50, 95, 99)},
        'status': dict(Counter(row[0] for row in results)),
        'upstreams': dict(Counter(row[2] for row in results if row[2])),
    }


def counters(base):
    result = Counter()
    for instance in ('backend-1', 'backend-2'):
        status, _, _, _, body = request(base, f'/hc-m1/metrics/{instance}')
        if status != 200:
            raise SystemExit(f'Metrics for {instance} returned {status}')
        for line in body.splitlines():
            sample = METRICS.match(line)
            if sample:
                metric, tags, count = sample.groups()
                labels = dict(LABEL.findall(tags))
                if metric.endswith('auth_cache_total') or labels.get('layer') == 'l2':
                    result[(metric, labels['result'])] += float(count)
    return result


def rates(samples):
    def hit_ratio(metric):
        hits = samples[metric, 'hit'] + samples[metric, 'negative_hit']
        total = hits + samples[metric, 'miss']
        return round(hits / total, 4) if total else None

    return {name: hit_ratio(f'studypilot_{name}_cache_total') for name in ('auth', 'roadmap')}


async def run(args, token):
    before = counters(args.base_url)
    reads, elapsed = await traffic(args.base_url, ROADMAP, [token] * args.requests, args.concurrency)
    print(json.dumps(report('roadmap', reads, elapsed)), flush=True)
    after_reads = counters(args.base_url)
    invalid = [secrets.token_urlsafe(32) for _ in range(args.requests)]
    denied, elapsed = await traffic(args.base_url, ROADMAP, invalid, args.concurrency, repeat=2)
    print(json.dumps(report('invalid_auth', denied, elapsed)), flush=True)
    after_invalid = counters(args.base_url)
    print(json.dumps({'redis_cache_hit_rate': {'before': rates(before),
                      'roadmap_phase': rates(after_reads - before),
                      'invalid_auth_phase': rates(after_invalid - after_reads)}}), flush=True)

    burst, elapsed = await traffic(args.base_url, AGENT, [token] * args.burst, args.concurrency)
    print(json.dumps(report('distributed_rate_limit', burst, elapsed)), flush=True)
    upstreams = {row[2] for row in burst if row[2]}
    allowed = sum(row[0] == 200 for row in burst)
    rejected = sum(row[0] == 429 and row[3].isdigit() and int(row[3]) >= 1 for row in burst)
    if any(row[0] != 200 for row in reads) or any(row[0] != 401 for row in denied):
        raise SystemExit('Expected 200 for Roadmap and 401 for all invalid tokens')
    if len(upstreams) != 2 or allowed != args.limit or rejected != args.burst - args.limit:
        raise SystemExit(f'Expected two upstreams, {args.limit} HTTP 200 and {args.burst - args.limit} '
                         f'HTTP 429 with Retry-After; observed {len(upstreams)}, {allowed}, {rejected}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default=os.getenv('BASE_URL', 'http://127.0.0.1:8088'))
    parser.add_argument('--requests', type=int, default=250)
    parser.add_argument('--concurrency', type=int, default=16)
    parser.add_argument('--burst', type=int, default=60)
    parser.add_argument('--limit', type=int, default=30)
    args = parser.parse_args()
    args.base_url = args.base_url.rstrip('/')
    token = os.getenv('BENCH_TOKEN')
    if not token or min(args.concurrency, args.requests, args.limit) < 1 or args.burst <= args.limit:
        parser.error('Set BENCH_TOKEN, use positive concurrency/requests/limit and choose burst > limit')
    asyncio.run(run(args, token))


if __name__ == '__main__':
    main()
