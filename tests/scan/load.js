// Reads by four kinds of callers at a fixed rate. The limits say when the test fails.
import { check } from "k6";
import http from "k6/http";

const tokens = JSON.parse(open("/run/load/tokens.json"));
const READS = [
  ["customer", "/v1/customers/1"],
  ["customer", "/v1/customers/1/orders"],
  ["support", "/v1/orders/O1"],
  ["analyst", "/v1/reports/sales-by-country"],
  ["analyst", "/v1/reports/usage"],
  ["auditor", "/v1/audit/events?limit=20"],
];

export const options = {
  scenarios: {
    reads: { executor: "constant-arrival-rate", rate: 50, duration: "30s", preAllocatedVUs: 20, maxVUs: 60 },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<500"],
    // Requests that k6 could not start in time would hide a slow service.
    dropped_iterations: ["count<15"],
  },
};

export default function () {
  const [caller, path] = READS[Math.floor(Math.random() * READS.length)];
  const answer = http.get(`https://localhost:8443${path}`, {
    headers: { Authorization: `Bearer ${tokens[caller]}` },
    tags: { name: path },
  });
  check(answer, { "has content": (r) => r.status === 200 && r.body.length > 10 });
}
