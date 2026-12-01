// Opami Protect + OpenAI: only the badged text goes to OpenAI.
// Needs OPAMI_API_KEY and OPENAI_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps neither your text nor what it found: `result` keeps the map.
import OpenAI from "openai";
import { OpamiProtect } from "opami-protect";

if (!process.env.OPAMI_API_KEY) {
  console.error("Set OPAMI_API_KEY first");
  process.exit(1);
}
if (!process.env.OPENAI_API_KEY) {
  console.error("Set OPENAI_API_KEY first");
  process.exit(1);
}

// OpenAI's cheapest current small chat model, checked on
// https://platform.openai.com/docs/models on 2026-11-20.
const MODEL = "gpt-6-luna";

const ticket =
  "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on " +
  "invoice 2041. She wrote from ana.silva@lusomar.example and wants " +
  "Bruno Costa to call her. Ana also asked Marta Reis to join.";

const client = new OpamiProtect(); // reads OPAMI_API_KEY
const openai = new OpenAI(); // reads OPENAI_API_KEY

// 1. Send text
const result = await client.protect(ticket);

// 2. Get badges back: result.text is safe to send, result keeps the map
console.log("Sent to OpenAI:", result.text);

// 3. Call your model
const completion = await openai.chat.completions.create({
  model: MODEL,
  messages: [{ role: "user", content: "Draft a short reply to this ticket:\n" + result.text }],
});
const answer = completion.choices[0].message.content;

// 4. Put real details back
console.log("Answer:", result.restore(answer));
