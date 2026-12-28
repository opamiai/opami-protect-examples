# opami-protect-examples

Runnable Python, JavaScript and curl examples for Opami Protect, an API that finds personal data (PII) in text and swaps it for placeholders before you call OpenAI, Claude, LangChain, LiteLLM, a RAG pipeline or an MCP client, then puts the real details back in the answer.

Every example follows the same four steps, in this order: 1. send text, 2. get badges back, 3. call your model, 4. put real details back. The code marks them with `# 1.` … `# 4.` comments (`// 1.` … `// 4.` in JavaScript).

Quickest start, with no SDK to install: `python/raw_http.py` (needs only `requests`), `js/raw-http.mjs` (Node 22+, nothing to install) and `curl/detect.sh` (steps 1 and 2 only).

One call takes up to 20,000 characters. Placeholder labels are English, Portuguese, French or Spanish; other languages get English labels. API docs and quickstart: <https://console.opami.ai/docs>. Blog post: <https://www.opami.ai/blog/remove-private-data-before-openai-or-claude>.

**Warning: placeholders are pseudonymisation, not anonymity.** Anything the model misses stays in the text, and the rest of the text can still identify a person.

## Which example answers your question

- Remove personal data from a prompt before the OpenAI API: `python/openai_roundtrip.py`, `js/openai-roundtrip.mjs`, or with no SDK `python/raw_http.py`.
- Hide personal data before Claude: `python/claude_roundtrip.py`, `js/claude-roundtrip.mjs`.
- Mask PII and put it back in the answer: every example does steps 1 to 4, for instance `python/openai_roundtrip.py`.
- PII redaction for RAG and vector databases: `python/rag.py`.
- PII redaction in LangChain: `python/langchain_roundtrip.py`, `js/langchain-roundtrip.mjs`. In LiteLLM: `python/litellm_roundtrip.py`.
- Is there an MCP server for PII redaction? Yes, `opami-protect-mcp` on npm; `js/mcp-client.mjs` calls it from code.
- Keep some types readable, use realistic fakes, retry safely, handle rate limits: `python/exclude.py`, `js/exclude.mjs`, `python/replace.py`, `js/replace.mjs`, `python/retry.py`, `js/retry.mjs`, `python/errors.py`, `js/errors.mjs`.

## Install

Needs Python 3.10+ (the LangChain example and the LiteLLM guardrail need 3.11+) and Node 22+.

```sh
git clone https://github.com/opamiai/opami-protect-examples.git && cd opami-protect-examples
```

**Every command below runs from the repo root.**

Install the Python SDK (`pip install opami-protect`), `requests` and the other Python dependencies, then the JS SDK (`npm install opami-protect`) and the other JS dependencies:

```sh
python3 -m venv .venv && . .venv/bin/activate && pip install -r python/requirements.txt
npm ci --prefix js
```

## Examples

Run each command from the repo root, after the install steps above.

Create an Opami API key in the console at <https://console.opami.ai>, then set it in your shell: `export OPAMI_API_KEY="opk_..."`. The OpenAI, LiteLLM and LangChain examples also need `OPENAI_API_KEY`; the Claude examples need `ANTHROPIC_API_KEY`. Keys come only from the environment; local `.env` files are git-ignored and are not read by the examples.

**Note:** placeholder numbers restart in each call; restore each turn with its own map.

- `python/raw_http.py`: calls the API with `requests` (no SDK), sends the badged text to a stand-in model and puts the real details back. Run: `python python/raw_http.py`
- `js/raw-http.mjs`: the same in JavaScript with Node's built-in `fetch` (no SDK, no npm install). Needs Node 22 or later. Run: `node js/raw-http.mjs`
- `curl/detect.sh`: steps 1 and 2 only: sends the support ticket with `curl` and prints the badges, then the same call with `output: "placeholders"`. Steps 3 and 4 are in the Python and JS examples. Needs `OPAMI_API_KEY`, curl 7.76+ and `jq`. Run: `bash curl/detect.sh`
- `python/detect.py`: prints every detection (type, offsets, text), then sends the badged ticket to a stand-in model and puts the real details back. Run: `python python/detect.py`
- `js/detect.mjs`: the same in JavaScript. Run: `node js/detect.mjs`
- `python/openai_roundtrip.py`: hides private data with the SDK, sends only the badged text to OpenAI, and puts the real details back. Needs `OPAMI_API_KEY` and `OPENAI_API_KEY`. Run: `python python/openai_roundtrip.py`
- `js/openai-roundtrip.mjs`: the same in JavaScript: hides private data with the SDK, sends only the badged text to OpenAI, and puts the real details back. Needs `OPAMI_API_KEY` and `OPENAI_API_KEY`. Run: `node js/openai-roundtrip.mjs`
- `python/litellm_roundtrip.py`: your own code hides private data with the SDK before a LiteLLM `completion()` call and puts the real details back (no plugin or callback). Needs `OPAMI_API_KEY` and `OPENAI_API_KEY`. Run: `python python/litellm_roundtrip.py`
- `python/langchain_roundtrip.py`: the same around a LangChain `ChatOpenAI.invoke()` call. Needs Python 3.11+, `OPAMI_API_KEY` and `OPENAI_API_KEY`. Run: `python python/langchain_roundtrip.py`
  Prefer a packaged version? `pip install langchain-opami` (repo `opamiai/langchain-opami`).
- `js/langchain-roundtrip.mjs`: the LangChain example in JavaScript. Needs `OPAMI_API_KEY` and `OPENAI_API_KEY`. Run: `node js/langchain-roundtrip.mjs`
  Prefer a packaged version? `npm install langchain-opami` (repo `opamiai/langchain-opami-js`).
- `python/claude_roundtrip.py`: hides private data with the SDK, sends only the badged text to Claude (`claude-haiku-5-5`), and puts the real details back. Needs `OPAMI_API_KEY` and `ANTHROPIC_API_KEY`. Run: `python python/claude_roundtrip.py`
- `js/claude-roundtrip.mjs`: the same in JavaScript. Needs `OPAMI_API_KEY` and `ANTHROPIC_API_KEY`. Run: `node js/claude-roundtrip.mjs`
- `python/errors.py`: handles API errors; on a rate limit or a busy model it waits the Retry-After the API sends and tries once more; any other error prints one line with the error code, the API's message and the request_id, and exits 1. Run: `python python/errors.py`
- `js/errors.mjs`: the same in JavaScript. Run: `node js/errors.mjs`
- `python/exclude.py`: keeps company names readable with `exclude=["organization"]` while names, email and tax number become placeholders, then sends the text to a stand-in model and puts the real details back. Run: `python python/exclude.py`
- `js/exclude.mjs`: the same in JavaScript. Run: `node js/exclude.mjs`
- `js/mcp-client.mjs`: starts the pinned `opami-protect-mcp` server over stdio, calls its `protect_text` tool, sends the badged text to a stand-in model and calls `restore_text` to put the real details back. Needs Node 22 or later and `OPAMI_API_KEY`. Run: `node js/mcp-client.mjs`
- `python/rag.py`: protects a small corpus with one call before it is indexed, so only badged chunks reach the vector store, then retrieves the two best chunks with a stand-in search, sends them to a stand-in model and puts the real details back. Run: `python python/rag.py`
- `python/replace.py`: swaps names, email and tax number for realistic fakes with `output="replace"` (live, billed at 2x), sends that to a stand-in model and maps the fakes back. Run: `python python/replace.py`
- `js/replace.mjs`: the same in JavaScript. Run: `node js/replace.mjs`
- `python/retry.py`: retries a dropped call once with your own `Idempotency-Key`, so the text is never charged twice; on 409 `idempotency_key_reused` it stops, because the first result is lost. Run: `python python/retry.py`
- `js/retry.mjs`: the same in JavaScript. Run: `node js/retry.mjs`
- `litellm-guardrail/`: a LiteLLM proxy guardrail that masks requests on the routes where LiteLLM runs guardrails and restores the answer. Other routes, such as token counting and pass-through, send text unmasked. Needs Python 3.11+. See [litellm-guardrail/README.md](litellm-guardrail/README.md).

## Licence

MIT. See [LICENSE](LICENSE).
