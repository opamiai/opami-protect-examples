// Opami Protect: realistic fakes with output "replace". Needs OPAMI_API_KEY.
// Replace is live and billed at 2x the placeholder price.
// Fakes are pseudonymisation, not anonymity: anything the model misses stays in
// the text, among realistic fakes that make it harder to spot.
// The API keeps nothing, so the replacements list is the only way back.
import { OpamiProtect } from "opami-protect";

if (!process.env.OPAMI_API_KEY) {
  console.error("Set OPAMI_API_KEY first");
  process.exit(1);
}

const client = new OpamiProtect(); // reads OPAMI_API_KEY and sends model protect-v1

const ticket =
  "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on " +
  "invoice 2041. She wrote from ana.silva@lusomar.example and wants " +
  "Bruno Costa to call her. Ana also asked Marta Reis to join.";

function callModel(prompt) {
  // Stand-in for your OpenAI or own-model call. It answers with the
  // ticket it got, so step 4 has fakes to put back.
  return "Thanks for writing. We are checking this:\n" + prompt.slice(prompt.indexOf("\n") + 1);
}

// 1. Send text
// protect()/restore() support placeholders only, so this uses detect() and
// maps the fakes back by hand in step 4.
const result = await client.detect({ text: ticket, output: "replace" });

// 2. Get badges back: every detection is now a realistic fake
console.log("Sent to the model:", result.replacedText);

// 3. Call your model
const answer = callModel("Draft a short reply to this ticket:\n" + result.replacedText);

// 4. Put real details back
// Each replacement names the ticket slice it replaced (start..end, UTF-16 indexes)
// and the fake written there. A fake used for two different originals, such as
// [REDACTED], cannot be mapped back and stays as written.
const seen = new Map();
for (const r of result.replacements) {
  seen.set(r.value, (seen.get(r.value) ?? new Set()).add(ticket.slice(r.start, r.end)));
}
const back = new Map([...seen].filter(([, o]) => o.size === 1).map(([f, o]) => [f, [...o][0]]));
const fakes = [...back.keys()].sort((a, b) => b.length - a.length); // longest first
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const restored = fakes.length
  ? answer.replace(new RegExp(fakes.map(escape).join("|"), "g"), (m) => back.get(m))
  : answer;
console.log("Answer:", restored);
