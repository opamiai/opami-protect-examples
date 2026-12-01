import { appendFileSync } from "node:fs";

function record(call, args) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call, args }) + "\n");
  }
}

export class ChatOpenAI {
  constructor(...args) {
    record("ChatOpenAI", args);
  }

  async invoke(...args) {
    record("invoke", args);
    const content = args[0];
    const rest = content.includes("\n") ? content.slice(content.indexOf("\n") + 1) : content;
    return { content: "Reply: " + rest };
  }
}
