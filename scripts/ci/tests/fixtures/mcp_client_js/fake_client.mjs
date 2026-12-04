import { record } from "./fake_record.mjs";

export class Client {
  constructor(...args) {
    record("Client", args);
  }

  async connect(transport) {
    record("connect", [transport ? "transport" : "none"]);
  }

  async callTool(request) {
    record("callTool", [request]);
    const failing = process.env.FAKE_FAIL_TOOL === request.name;
    if (failing) {
      return { isError: true, content: [{ type: "text", text: "fake tool failure: " + request.name }] };
    }
    if (request.name === "protect_text") {
      const data = JSON.parse(process.env.FAKE_PROTECT_RESULT);
      return {
        content: [{ type: "text", text: "ok" }],
        structuredContent: { placeholder_text: data.text, map_id: "map-1" },
      };
    }
    const data = JSON.parse(process.env.FAKE_PROTECT_RESULT);
    let out = request.arguments.text;
    for (const [token, text] of Object.entries(data.placeholders)) {
      out = out.split(token).join(text);
    }
    return { content: [{ type: "text", text: "ok" }], structuredContent: { restored_text: out } };
  }

  async close() {
    record("close", []);
  }
}
