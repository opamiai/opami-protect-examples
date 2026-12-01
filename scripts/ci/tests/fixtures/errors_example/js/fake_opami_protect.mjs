import { appendFileSync } from "node:fs";

function record(call, args) {
  if (process.env.FAKE_RECORD) {
    appendFileSync(process.env.FAKE_RECORD, JSON.stringify({ call, args }) + "\n");
  }
}

// Error tree shaped like the real JS SDK's: the two busy errors are siblings.
export class OpamiProtectError extends Error {}

export class APIError extends OpamiProtectError {
  constructor(message, { code = null, requestId = null, retryAfter = null } = {}) {
    super(message);
    this.code = code;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
}

export class RateLimitedError extends APIError {}
export class ModelBusyError extends APIError {}
export class InsufficientCreditError extends APIError {}
export class UnauthorizedError extends APIError {}
export class TextTooLongError extends APIError {}

// No API answer, so no code and no request id.
export class APIConnectionError extends OpamiProtectError {}
export class APITimeoutError extends APIConnectionError {}

const CLASSES = {
  OpamiProtectError, APIError, RateLimitedError, ModelBusyError, InsufficientCreditError,
  UnauthorizedError, TextTooLongError, APIConnectionError, APITimeoutError, Error,
};

let calls = 0;

export class OpamiProtect {
  constructor(...args) {
    record("OpamiProtect", args);
  }

  async protect(...args) {
    record("protect", args);
    const fails = JSON.parse(process.env.FAKE_FAIL || "[]");
    const entry = fails[calls++];
    if (entry) {
      if (entry.class === "Error") throw new Error(entry.message);
      const Cls = CLASSES[entry.class];
      if (Cls === OpamiProtectError || Cls === APIConnectionError || Cls === APITimeoutError) {
        const err = new Cls(entry.message);
        if (Cls !== OpamiProtectError) err.mayHaveRun = entry.may_have_run ?? false;
        throw err;
      }
      throw new Cls(entry.message, {
        code: entry.code,
        requestId: entry.request_id,
        retryAfter: entry.retry_after,
      });
    }
    const data = JSON.parse(process.env.FAKE_PROTECT_RESULT);
    return {
      text: data.text,
      placeholders: data.placeholders,
      detections: data.detections,
      requestId: data.request_id,
      restore(s) {
        let out = s;
        for (const [token, text] of Object.entries(data.placeholders)) {
          out = out.split(token).join(text);
        }
        return out;
      },
    };
  }
}
