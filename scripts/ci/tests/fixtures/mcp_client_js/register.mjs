// Maps the MCP SDK client modules and the pinned server entry to fixtures (Node >= 22.15).
import { registerHooks } from "node:module";

const fakes = {
  "@modelcontextprotocol/sdk/client/index.js": new URL("./fake_client.mjs", import.meta.url).href,
  "@modelcontextprotocol/sdk/client/stdio.js": new URL("./fake_stdio.mjs", import.meta.url).href,
  "opami-protect-mcp/dist/index.js": new URL("./opami-protect-mcp/dist/index.js", import.meta.url).href,
};

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (Object.hasOwn(fakes, specifier)) {
      return { url: fakes[specifier], shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});
