import { appendFileSync } from "node:fs";

function record(call, args) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call, args }) + "\n");
  }
}

export class OpamiProtect {
  constructor(...args) {
    record("OpamiProtect", args);
  }

  async protect(...args) {
    record("protect", args);
    if (process.env.FAKE_PROTECT_THROW === "1") {
      throw new Error("boom");
    }
    const data = JSON.parse(process.env.FAKE_PROTECT_RESULT);
    return {
      text: data.text,
      placeholders: data.placeholders,
      detections: data.detections,
      restore(s) {
        record("restore", [s]);
        let out = s;
        for (const [token, text] of Object.entries(data.placeholders)) {
          out = out.split(token).join(text);
        }
        return out;
      },
    };
  }
}
