# Opami Protect: retry safely with your own Idempotency-Key. Needs OPAMI_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found, so the placeholder map in
# the response is the only way back. This script keeps it in memory.
import os
import sys
import uuid

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")

from opami_protect import (APIConnectionError, APITimeoutError,
                           IdempotencyKeyReusedError, OpamiProtect)

client = OpamiProtect()  # reads OPAMI_API_KEY

ticket = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)


def call_model(prompt):
    # Stand-in for your OpenAI or own-model call. It answers with the
    # badged ticket, so step 4 has placeholders to put back.
    return "Thanks for writing. We are checking this:\n" + prompt.split("\n", 1)[-1]


# One key for this piece of work, sent on every attempt (in your app, the ticket
# id). The random part lets you rerun the demo: a used key is refused for 24 hours.
key = "ticket-2041-" + uuid.uuid4().hex

# 1. Send text
# The SDK already retries 429 and 503 on its own, with one key per call. It also
# retries failures before it is sent: refused connection, failed TLS handshake,
# connect timeout, pool timeout, proxy error. It does not retry a call that was
# sent and then dropped or timed out (read or write), because the call may have
# run. Retry that yourself with the same key, so the text is never charged twice.
try:
    result = client.protect(ticket, idempotency_key=key)
except (APIConnectionError, APITimeoutError):
    print("No answer, so the call may have run. Retrying once with the same key.")
    try:
        result = client.protect(ticket, idempotency_key=key)
    except IdempotencyKeyReusedError:
        # A reused key loses the first result, because the API keeps nothing.
        # Retrying with a new key would charge the text again: decide that yourself.
        sys.exit("The first call may have run and was not charged again. Its result is lost.")

# 2. Get badges back
print("Sent to the model:", result.text)

# 3. Call your model
answer = call_model("Draft a short reply to this ticket:\n" + result.text)

# 4. Put real details back
print("Answer:", result.restore(answer))
