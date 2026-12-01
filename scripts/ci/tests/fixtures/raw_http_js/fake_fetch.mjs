// Replaces globalThis.fetch for the raw-HTTP contract test. Reads FAKE_FETCH_RESPONSE
// (JSON file: {status, body} or {"throw": "network"}) and appends calls to FAKE_FETCH_LOG.
import { appendFileSync, readFileSync } from "node:fs";

globalThis.fetch = async (input, init = {}) => {
  appendFileSync(
    process.env.FAKE_FETCH_LOG,
    JSON.stringify({
      url: String(input),
      method: init.method,
      headers: Object.fromEntries(new Headers(init.headers)),
      body: init.body,
      signal: init.signal instanceof AbortSignal,
    }) + "\n",
  );
  const spec = JSON.parse(readFileSync(process.env.FAKE_FETCH_RESPONSE, "utf-8"));
  if (spec.throw === "network") {
    throw new TypeError("fetch failed");
  }
  const raw = typeof spec.body === "string";
  return new Response(raw ? spec.body : JSON.stringify(spec.body), {
    status: spec.status,
    headers: { "content-type": raw ? "text/html" : "application/json" },
  });
};
