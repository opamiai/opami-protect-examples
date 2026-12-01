import { appendFileSync } from "node:fs";

function record(call, args) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call, args }) + "\n");
  }
}

export class OpamiProtectError extends Error {
  constructor(message) {
    super(message);
    this.name = new.target.name;
  }
}
export class APIError extends OpamiProtectError {}
export class APIConnectionError extends OpamiProtectError {}
export class APITimeoutError extends APIConnectionError {}
export class IdempotencyKeyReusedError extends APIError {}
export class InsufficientCreditError extends APIError {}

const PLACEHOLDERS = {
  "[PERSON_1]": "Ana Silva",
  "[ORGANIZATION_1]": "Lusomar",
  "[TAX_ID_1]": "123 456 789",
  "[EMAIL_1]": "ana.silva@lusomar.example",
  "[PERSON_2]": "Bruno Costa",
  "[PERSON_3]": "Marta Reis",
};
const PLACEHOLDER_TEXT =
  "👋 [PERSON_1] from [ORGANIZATION_1] says her tax number [TAX_ID_1] is wrong on " +
  "invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to call her. " +
  "[PERSON_1] also asked [PERSON_3] to join.";

const FAILURES = {
  drop: () => new APIConnectionError("connection dropped"),
  timeout: () => new APITimeoutError("timed out"),
  reused: () => new IdempotencyKeyReusedError("idempotency_key_reused"),
  credit: () => new InsufficientCreditError("insufficient credit"),
};

let calls = 0;

export class OpamiProtect {
  constructor(...args) {
    record("OpamiProtect", args);
  }

  async protect(...args) {
    record("protect", args);
    const script = JSON.parse(process.env.FAKE_SCRIPT ?? "[]");
    if (calls >= script.length) throw new Error("unexpected extra protect call");
    const outcome = script[calls++];
    if (outcome !== "ok") throw FAILURES[outcome]();
    return {
      text: PLACEHOLDER_TEXT,
      placeholders: PLACEHOLDERS,
      detections: [],
      restore(s) {
        let out = s;
        for (const [token, text] of Object.entries(PLACEHOLDERS)) {
          out = out.split(token).join(text);
        }
        return out;
      },
    };
  }
}
