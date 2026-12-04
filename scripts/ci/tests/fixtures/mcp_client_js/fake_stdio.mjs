import { record } from "./fake_record.mjs";

export class StdioClientTransport {
  constructor(options) {
    record("StdioClientTransport", [options]);
  }
}
