// Maps `@anthropic-ai/sdk` and `opami-protect` to the fakes (Node >= 22.15).
import { registerHooks } from "node:module";

const fakes = {
  "@anthropic-ai/sdk": new URL("./fake_anthropic.mjs", import.meta.url).href,
  "opami-protect": new URL("../openai_roundtrip_js/fake_opami_protect.mjs", import.meta.url).href,
};

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (Object.hasOwn(fakes, specifier)) {
      return { url: fakes[specifier], shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});
