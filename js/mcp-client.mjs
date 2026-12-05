// Opami Protect over MCP: call protect_text and restore_text from code. Needs OPAMI_API_KEY.
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// For the Claude Code, Cursor and Codex config see https://github.com/opamiai/opami-protect-mcp
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";

if (!process.env.OPAMI_API_KEY) {
  console.error("Set OPAMI_API_KEY first");
  process.exit(1);
}

const ticket =
  "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on " +
  "invoice 2041. She wrote from ana.silva@lusomar.example and wants " +
  "Bruno Costa to call her. Ana also asked Marta Reis to join.";

function callModel(prompt) {
  // Stand-in for your OpenAI or own-model call. It answers with the
  // badged ticket, so step 4 has placeholders to put back.
  return "Thanks for writing. We are checking this:\n" + prompt.slice(prompt.indexOf("\n") + 1);
}

// Start the pinned server from node_modules over stdio
const server = fileURLToPath(import.meta.resolve("opami-protect-mcp/dist/index.js"));
// Give the server only the OPAMI_* variables, so your other keys stay out of it
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => k.startsWith("OPAMI_")));
const transport = new StdioClientTransport({ command: process.execPath, args: [server], env });
const client = new Client({ name: "opami-protect-example", version: "1.0.0" });
await client.connect(transport);

try {
  // 1. Send text
  const protectedText = await client.callTool({ name: "protect_text", arguments: { text: ticket } });
  if (protectedText.isError) {
    console.error(protectedText.content[0].text);
    process.exitCode = 1;
  } else {
    // 2. Get badges back
    const { placeholder_text, map_id } = protectedText.structuredContent;
    console.log("Sent to the model:", placeholder_text);

    // 3. Call your model
    const answer = callModel("Draft a short reply to this ticket:\n" + placeholder_text);

    // 4. Put real details back. The map lives in the server's memory, so restore before closing.
    const restored = await client.callTool({ name: "restore_text", arguments: { text: answer, map_id } });
    if (restored.isError) {
      console.error(restored.content[0].text);
      process.exitCode = 1;
    } else {
      console.log("Answer:", restored.structuredContent.restored_text);
    }
  }
} finally {
  await client.close();
}
