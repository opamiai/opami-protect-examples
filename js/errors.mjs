// Opami Protect: handle errors and wait for Retry-After. Needs OPAMI_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps neither your text nor what it found, so the placeholder map in
// the response is the only way back. This script keeps it in memory.
import { setTimeout as sleep } from "node:timers/promises";
import { APIConnectionError, APIError, APITimeoutError, InsufficientCreditError, ModelBusyError,
  OpamiProtect, OpamiProtectError, RateLimitedError } from "opami-protect";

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

// 1. Send text
let result;
try {
  try {
    result = await client.protect(ticket);
  } catch (err) {
    if (!(err instanceof RateLimitedError || err instanceof ModelBusyError)) throw err;
    // The SDK has already retried. Wait as long as the API asks, then try once more.
    console.error(`${err.code}: waiting ${err.retryAfter} s (request_id ${err.requestId})`);
    await sleep(err.retryAfter * 1000);
    result = await client.protect(ticket);
  }
} catch (err) {
  if (!(err instanceof OpamiProtectError)) throw err;
  const id = `(request_id ${err.requestId})`;
  if (err instanceof InsufficientCreditError)
    console.error(`${err.code}: ${err.message} Top up at console.opami.ai ${id}`);
  else if (err instanceof APIConnectionError || err instanceof APITimeoutError)
    console.error(err.mayHaveRun ? "The call may have run. Retry it with the same Idempotency-Key: see js/retry.mjs" : err.message);
  else if (err instanceof APIError) console.error(`${err.code}: ${err.message} ${id}`);
  else console.error(`Opami Protect error: ${err.message}`);
  process.exit(1);
}

// 2. Get badges back
console.log("Sent to the model:", result.text);

// 3. Call your model
const answer = callModel("Draft a short reply to this ticket:\n" + result.text);

// 4. Put real details back
console.log("Answer:", result.restore(answer));
