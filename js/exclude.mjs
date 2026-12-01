// Opami Protect: keep some types readable with exclude. Needs OPAMI_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps neither your text nor what it found, so the placeholder map in
// the response is the only way back. This script keeps it in memory.
import { OpamiProtect } from "opami-protect";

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
// exclude takes a category ("organization"), a category.sub pair or a full type.
// Excluded types get no placeholder and stay readable.
// The text is billed in full whether or not you exclude types.
const result = await client.protect(ticket, { exclude: ["organization"] });
// await client.protect(ticket, { exclude: ["organisation"] }); // typo: throws UnknownCategoryError (400 unknown_category)

// 2. Get badges back: Lusomar stays readable; names, email and tax number are badges
console.log("Sent to the model:", result.text);

// 3. Call your model
const answer = callModel("Draft a short reply to this ticket:\n" + result.text);

// 4. Put real details back
console.log("Answer:", result.restore(answer));
