# opami-protect-litellm

LiteLLM proxy guardrail: hides private data with Opami Protect before the model call and puts the real details back in the answer.

1. Send text: every message text in the request goes to Opami Protect, in batches of at most 20,000 characters.
2. Get badges back: the model only sees placeholders such as `[PERSON_1]`.
3. Call your model: LiteLLM calls it as usual.
4. Put real details back: the answer is restored with the placeholder map from step 1.

Placeholders are pseudonymisation, not anonymity: anything the detector misses stays in the text, and the rest of the text can still identify a person.

## Use it

```bash
pip install ./litellm-guardrail
export OPAMI_API_KEY=opk_...
litellm --config config.yaml
```

```yaml
guardrails:
  - guardrail_name: opami-protect
    litellm_params:
      guardrail: opami_protect_litellm.OpamiProtectGuardrail
      mode: [pre_call, post_call]
      default_on: true
      api_key: os.environ/OPAMI_API_KEY
```

`mode` needs both hooks: `pre_call` protects the request, `post_call` restores the answer.

## What to know

- **The map stays in memory.** The Opami API keeps neither the text nor what it found, so the placeholder map is the only way back. The guardrail keeps it in the proxy process, under an opaque id in the request metadata (never the map itself, so the map is not copied into request logs). The id is always set by the guardrail, and a value sent by the client is ignored. It is dropped once the answer is restored, or after `map_ttl_seconds` (default 900) for streamed answers.
- **Streaming.** On `/chat/completions` streamed answers are restored as they stream: the guardrail turns on LiteLLM's `streaming_transform_mode: incremental_diff` and holds back a placeholder that is only half streamed (`[PERS`) until it is complete. On other streamed routes LiteLLM does not apply text changes, so the client gets the badged answer (never the real details).
- **One call per 20,000 characters.** Message texts are joined by the line `<<<OPAMI_SPLIT>>>` into batches of at most 20,000 characters, separators included. Each batch is one protect call and is billed as one call. A message is never split, so one message over 20,000 characters is refused before any call with a fixed error that holds none of the text: nothing is billed and nothing reaches the model. Placeholder numbers restart in each call, so a later batch's badge that clashes with an earlier one is renamed, for example `[PERSON_1_r2]`. The same detail keeps the same badge across batches: if Ana Silva is `[PERSON_1]` in the first batch, she is `[PERSON_1]` in every later batch too. A badge still means one detail across the whole request. A message that contains the separator line is refused before any call, and nothing is sent to Opami or the model.
- **Errors fail closed.** If Opami Protect returns an error, the request fails and nothing reaches the model. An error on any batch means nothing reaches the model.
<!-- r63-live-check -->
- Batch separator checked against the live API on 2026-12-05: 20/20 samples came back unchanged (opami-protect 0.1.0, opami-protect-litellm 0.1.0).
<!-- /r63-live-check -->

## Tests

`uv run --locked pytest` in this folder. The tests use the installed LiteLLM release: unit tests stub only the Opami client, and `tests/test_proxy.py` starts a real LiteLLM proxy with this guardrail against the repo's CI mock (Opami API and model), checking that the model receives only badged text and the client gets the real details back, streamed or not.

`scripts/live_separator_check.py` is a manual check with a real key (20 calls), not part of the tests: `cd litellm-guardrail && OPAMI_API_KEY=... arch -arm64 uv run --locked python scripts/live_separator_check.py [--record]`. Run it natively: under a Rosetta shell (`uname -m` says x86_64) `uv` builds x86_64 wheels and `cryptography` fails. `arch -arm64 uv` only works if `uv --version` ends in `(aarch64-apple-darwin)` (otherwise install a native arm64 `uv`), and if `litellm-guardrail/.venv` was made under Rosetta, delete it first so `uv` recreates it on an arm64 Python.
