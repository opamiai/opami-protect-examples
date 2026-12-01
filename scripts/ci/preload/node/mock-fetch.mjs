// CI routing hook (TS-27 part 2). No imports. Does nothing unless OPAMI_CI_MOCK_URL is set.
// Rewrites https://api-protect.opami.ai URLs to the mock for globalThis.fetch.
const mock = process.env.OPAMI_CI_MOCK_URL;
if (mock) {
  const origin = "https://api-protect.opami.ai";
  const rewrite = (url) =>
    url === origin || (url.startsWith(origin) && "/?#".includes(url[origin.length]))
      ? mock.replace(/\/+$/, "") + url.slice(origin.length)
      : url;
  const realFetch = globalThis.fetch;
  globalThis.fetch = function fetch(input, init) {
    if (typeof input === "string") {
      input = rewrite(input);
    } else if (input instanceof URL) {
      const target = rewrite(input.href);
      if (target !== input.href) input = target;
    } else if (input instanceof Request) {
      const target = rewrite(input.url);
      if (target !== input.url) input = new Request(target, input);
    }
    return realFetch.call(this, input, init);
  };
}
