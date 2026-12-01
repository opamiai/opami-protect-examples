// Opami Protect: default detections, then the four steps. Needs OPAMI_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps neither your text nor what it found, so the placeholder map in
// the response is the only way back. This script keeps it in memory.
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
  // badged ticket, so step 4 has placeholders to put back.
  return "Thanks for writing. We are checking this:\n" + prompt.slice(prompt.indexOf("\n") + 1);
}

// 1. Send text
// Two calls to show both kinds of result; each is billed. In your app, protect() alone
// is enough: its result has the same detections.
const found = await client.detect({ text: ticket }); // no options: every type, offsets only
const safe = await client.protect(ticket); // the same text, with placeholders

// 2. Get badges back
console.log(`Found ${found.detections.length} detections:`);
for (const d of found.detections) {
  // start/end are UTF-16 indexes, so ticket.slice(d.start, d.end) === d.text
  console.log(`  ${d.type} ${d.start}..${d.end} ${d.text}`);
}
console.log("Sent to the model:", safe.text);

// 3. Call your model
const answer = callModel("Draft a short reply to this ticket:\n" + safe.text);

// 4. Put real details back
console.log("Answer:", safe.restore(answer));
