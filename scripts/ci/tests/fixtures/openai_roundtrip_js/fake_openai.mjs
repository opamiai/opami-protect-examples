import { appendFileSync } from "node:fs";

function record(call, args) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call, args }) + "\n");
  }
}

export default class OpenAI {
  constructor(...args) {
    record("OpenAI", args);
    this.chat = {
      completions: {
        async create(...createArgs) {
          record("create", createArgs);
          const messages = createArgs[0].messages;
          const content = messages[messages.length - 1].content;
          const rest = content.includes("\n") ? content.slice(content.indexOf("\n") + 1) : content;
          return { choices: [{ message: { role: "assistant", content: "Reply: " + rest } }] };
        },
      },
    };
  }
}
