import { appendFileSync } from "node:fs";

// Records the wait and resolves at once, so no test waits.
export async function setTimeout(ms) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call: "sleep", args: [ms] }) + "\n");
  }
}
