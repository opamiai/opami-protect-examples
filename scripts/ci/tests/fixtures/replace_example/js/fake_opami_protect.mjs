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

  async detect(...args) {
    record("detect", args);
    if (process.env.FAKE_DETECT_THROW === "1") {
      throw new Error("boom");
    }
    const data = JSON.parse(process.env.FAKE_DETECT_RESULT);
    return {
      replacedText: data.replaced_text,
      replacements: data.replacements,
      detections: data.detections,
    };
  }
}
