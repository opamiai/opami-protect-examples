// Opami Protect: retry safely with your own Idempotency-Key. Needs OPAMI_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps neither your text nor what it found, so the placeholder map in
// the response is the only way back. This script keeps it in memory.
import { APIConnectionError, APITimeoutError, IdempotencyKeyReusedError, OpamiProtect } from "opami-protect";

if (!process.env.OPAMI_API_KEY) {
  console.error("Set OPAMI_API_KEY first");
  process.exit(1);
}

const client = new OpamiProtect(); // reads OPAMI_API_KEY

const ticket =
  "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on " +
  "invoice 2041. She wrote from ana.silva@lusomar.example and wants " +
  "Bruno Costa to call her. Ana also asked Marta Reis to join.";

function callModel(prompt) {
  // Stand-in for your OpenAI or own-model call. It answers with the
  // badged ticket, so step 4 has placeholders to put back.
  return "Thanks for writing. We are checking this:\n" + prompt.slice(prompt.indexOf("\n") + 1);
}

// One key for this piece of work, sent on every attempt (in your app, the ticket
// id). The random part lets you rerun the demo: a used key is refused for 24 hours.
const key = "ticket-2041-" + crypto.randomUUID();

// 1. Send text
// The SDK retries 429 and 503 on its own, with one key per call. It also retries
// a connection that never opened (refused, or the host name did not resolve). It
// does not retry a call sent, then dropped or timed out: it may have run. Retry
// that yourself with the same key, so the text is never charged twice.
let result;
try {
  result = await client.protect(ticket, { idempotencyKey: key });
} catch (err) {
  if (!(err instanceof APIConnectionError || err instanceof APITimeoutError)) throw err;
  console.log("No answer, so the call may have run. Retrying once with the same key.");
  try {
    result = await client.protect(ticket, { idempotencyKey: key });
  } catch (err2) {
    if (!(err2 instanceof IdempotencyKeyReusedError)) throw err2;
    // A reused key loses the first result, because the API keeps nothing.
    // Retrying with a new key would charge the text again: decide that yourself.
    console.error("The first call may have run and was not charged again. Its result is lost.");
    process.exit(1);
  }
}

// 2. Get badges back
console.log("Sent to the model:", result.text);

// 3. Call your model
const answer = callModel("Draft a short reply to this ticket:\n" + result.text);

// 4. Put real details back
console.log("Answer:", result.restore(answer));
