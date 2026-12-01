// Maps `opami-protect` to the fake SDK, and `node:timers/promises` to the fake
// timers for importers under <repo>/js/ only (Node >= 22.15).
import { registerHooks } from "node:module";

const fakeSdk = new URL("./fake_opami_protect.mjs", import.meta.url).href;
const fakeTimers = new URL("./fake_timers.mjs", import.meta.url).href;
const exampleDir = new URL("../../../../../../js/", import.meta.url).href;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "opami-protect") {
      return { url: fakeSdk, shortCircuit: true };
    }
    if (
      specifier === "node:timers/promises" &&
      typeof context.parentURL === "string" &&
      context.parentURL.startsWith(exampleDir)
    ) {
      return { url: fakeTimers, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});
