// Opami Protect + LangChain: your own code hides private data before invoke()
// and puts it back after. This example protects in your own code with no plugin;
// `langchain-opami` (PyPI / npm) gives the same as LangChain agent middleware
// (`OpamiProtectMiddleware`).
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// Needs OPAMI_API_KEY and OPENAI_API_KEY. `result` keeps the placeholder map.
import { ChatOpenAI } from "@langchain/openai";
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
const chat = new ChatOpenAI({ model: MODEL }); // reads OPENAI_API_KEY

// 1. Send text
const result = await client.protect(ticket);

// 2. Get badges back: result.text is safe to send, result keeps the map
console.log("Sent to LangChain:", result.text);

// 3. Call your model
const reply = await chat.invoke("Draft a short reply to this ticket:\n" + result.text);
const answer = reply.content;

// 4. Put real details back
console.log("Answer:", result.restore(answer));
