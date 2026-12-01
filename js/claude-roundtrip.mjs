// Opami Protect + Claude: only the badged text goes to Claude.
// Needs OPAMI_API_KEY and ANTHROPIC_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps neither your text nor what it found: `result` keeps the map.
import Anthropic from "@anthropic-ai/sdk";
import { OpamiProtect } from "opami-protect";

if (!process.env.OPAMI_API_KEY) {
  console.error("Set OPAMI_API_KEY first");
  process.exit(1);
}
if (!process.env.ANTHROPIC_API_KEY) {
  console.error("Set ANTHROPIC_API_KEY first");
  process.exit(1);
}

const MODEL = "claude-haiku-5-5";

const ticket =
  "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on " +
  "invoice 2041. She wrote from ana.silva@lusomar.example and wants " +
  "Bruno Costa to call her. Ana also asked Marta Reis to join.";

const client = new OpamiProtect(); // reads OPAMI_API_KEY
const claude = new Anthropic(); // reads ANTHROPIC_API_KEY

// 1. Send text
const result = await client.protect(ticket);

// 2. Get badges back: result.text is safe to send, result keeps the map
console.log("Sent to Claude:", result.text);

// 3. Call your model
const message = await claude.messages.create({
  model: MODEL,
  max_tokens: 16000,
  messages: [{ role: "user", content: "Draft a short reply to this ticket:\n" + result.text }],
});
if (message.stop_reason !== "end_turn") {
  console.error(`Claude stopped early: ${message.stop_reason}`); // for example "refusal"
  process.exit(1);
}
// Claude may send a thinking block first, so keep only the text blocks.
const answer = message.content
  .filter((block) => block.type === "text")
  .map((block) => block.text)
  .join("");

// 4. Put real details back
console.log("Answer:", result.restore(answer));
