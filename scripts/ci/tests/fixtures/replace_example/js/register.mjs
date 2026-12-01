// Maps the bare specifier `opami-protect` to the fake (Node >= 22.15).
import { registerHooks } from "node:module";

const fake = new URL("./fake_opami_protect.mjs", import.meta.url).href;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "opami-protect") {
      return { url: fake, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});
