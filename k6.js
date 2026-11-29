import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

// Usage: k6 run -e BASE_URL=http://localhost:8000 -e PAYLOAD=heavy -e MAX_VUS=16 k6.js
const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const PAYLOAD = __ENV.PAYLOAD || 'small';
const parsedMaxVus = parseInt(__ENV.MAX_VUS || '16', 10);
const MAX_VUS = Math.max(1, Number.isNaN(parsedMaxVus) ? 16 : parsedMaxVus);
const parsedStage = parseInt(__ENV.STAGE_SECONDS || '30', 10);
const STAGE = Math.max(1, Number.isNaN(parsedStage) ? 30 : parsedStage);

const rendersCompleted = new Counter('renders_completed');

const rows = Array.from({ length: 200 }, (_, i) =>
  `<tr><td>${i}</td><td>Item ${i}</td><td>世界 ${i * 7}</td></tr>`
).join('');

const html = PAYLOAD === 'heavy'
  ? `<h1>Report</h1><table border="1">${rows}</table>`
  : '<h1>Hello 世界</h1>';

const body = JSON.stringify({ html });
const params = { headers: { 'Content-Type': 'application/json' } };

const stageTargets = [1, 2, 4, 8].filter((v) => v < MAX_VUS).concat([MAX_VUS]);
const stages = stageTargets.map((target) => ({ duration: `${STAGE}s`, target }));

const thresholds = {
  http_req_failed: ['rate<0.01'],
  'http_req_duration{scenario:liveness}': ['p(95)<200'],
};
if (PAYLOAD !== 'heavy') {
  thresholds['http_req_duration{scenario:ramp}'] = ['p(95)<5000'];
}

export const options = {
  scenarios: {
    // Finds capacity by stepping up concurrent PDF renders.
    ramp: {
      executor: 'ramping-vus',
      exec: 'render',
      startVUs: 1,
      stages,
    },
    // Cheap request whose latency only rises if the event loop is blocked.
    liveness: {
      executor: 'constant-vus',
      exec: 'probe',
      vus: 1,
      duration: `${STAGE * stages.length}s`,
    },
  },
  thresholds,
};

export function render() {
  const res = http.post(`${BASE_URL}/pdfs`, body, params);
  const ok = check(res, {
    'status is 200': (r) => r.status === 200,
    'body is a PDF': (r) => typeof r.body === 'string' && r.body.startsWith('%PDF'),
  });
  if (ok) {
    rendersCompleted.add(1);
  }
}

export function probe() {
  const res = http.get(`${BASE_URL}/openapi.json`);
  check(res, { 'status is 200': (r) => r.status === 200 });
  sleep(0.2);
}
