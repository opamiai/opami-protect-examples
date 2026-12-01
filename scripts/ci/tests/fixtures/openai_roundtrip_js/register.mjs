// Maps the bare specifiers `openai` and `opami-protect` to the fakes (Node >= 22.15).
import { registerHooks } from "node:module";

const fakes = {
  openai: new URL("./fake_openai.mjs", import.meta.url).href,
  "opami-protect": new URL("./fake_opami_protect.mjs", import.meta.url).href,
};

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (Object.hasOwn(fakes, specifier)) {
      return { url: fakes[specifier], shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});
