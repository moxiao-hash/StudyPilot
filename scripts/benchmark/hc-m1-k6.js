// Local HC-M1 profile. BENCH_TOKEN is a dedicated test account enrolled in a Roadmap.
// Use a fresh agent rate-limit window before each run.
import http from 'k6/http';
import { check } from 'k6';
import { randomBytes } from 'k6/crypto';

const base = (__ENV.BASE_URL || 'http://127.0.0.1:8088').replace(/\/$/, '');
const token = __ENV.BENCH_TOKEN;
const limit = Number(__ENV.AGENT_LIMIT || 30);
const burst = Number(__ENV.AGENT_BURST || 60);
const requests = Number(__ENV.REQUESTS_PER_VU || 40);
const vus = Number(__ENV.VUS || 8);

if (!token || !Number.isInteger(limit) || limit < 1 || !Number.isInteger(burst) || burst <= limit) {
  throw new Error('Set BENCH_TOKEN and choose integer AGENT_BURST > AGENT_LIMIT > 0');
}

export const options = {
  batch: burst,
  batchPerHost: burst,
  scenarios: {
    roadmap: { executor: 'per-vu-iterations', vus, iterations: requests, maxDuration: '40s', exec: 'roadmap' },
    invalid_auth: { executor: 'per-vu-iterations', vus, iterations: requests, maxDuration: '40s', exec: 'invalidAuth' },
    distributed_limit: { executor: 'shared-iterations', vus: 1, iterations: 1, maxDuration: '20s', exec: 'distributedLimit' },
  },
  thresholds: { checks: ['rate==1'] },
  summaryTrendStats: ['avg', 'p(50)', 'p(95)', 'p(99)'],
};

function auth(value) {
  return { headers: { Authorization: `Bearer ${value}` } };
}

export function roadmap() {
  const response = http.get(`${base}/api/roadmaps/current/map`, auth(token));
  check(response, { 'roadmap returned 200': (res) => res.status === 200 });
}

export function invalidAuth() {
  const value = Array.from(new Uint8Array(randomBytes(32)), (byte) => byte.toString(16).padStart(2, '0')).join('');
  const first = http.get(`${base}/api/roadmaps/current/map`, auth(value));
  const repeat = http.get(`${base}/api/roadmaps/current/map`, auth(value));
  check([first, repeat], { 'new and repeated invalid tokens rejected': (responses) => responses.every((res) => res.status === 401) });
}

export function distributedLimit() {
  const responses = http.batch(Array.from({ length: burst }, () =>
    ['GET', `${base}/api/assistant/health`, null, auth(token)]));
  const allowed = responses.filter((res) => res.status === 200);
  const rejected = responses.filter((res) => res.status === 429 && Number(res.headers['Retry-After']) >= 1);
  const upstreams = new Set(responses.map((res) => res.headers['X-Upstream-Addr']).filter(Boolean));
  check(responses, {
    'user quota shared across exactly two upstreams': () => upstreams.size === 2 && allowed.length === limit,
    'all remaining requests receive 429 with Retry-After': () => rejected.length === burst - limit,
  });
}
