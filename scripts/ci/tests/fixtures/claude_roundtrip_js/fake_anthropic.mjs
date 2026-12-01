import { appendFileSync } from "node:fs";

function record(call, args) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call, args }) + "\n");
  }
}

export default class Anthropic {
  constructor(...args) {
    record("Anthropic", args);
    this.messages = {
      async create(...createArgs) {
        record("create", createArgs);
        const messages = createArgs[0].messages;
        const content = messages[messages.length - 1].content;
        const rest = content.includes("\n") ? content.slice(content.indexOf("\n") + 1) : content;
        const blocks = process.env.FAKE_CONTENT_JSON
          ? JSON.parse(process.env.FAKE_CONTENT_JSON)
          : [
              { type: "thinking", thinking: "", signature: "dummy" },
              { type: "text", text: "Reply: " + rest },
            ];
        return { stop_reason: process.env.FAKE_STOP_REASON || "end_turn", content: blocks };
      },
    };
  }
}
