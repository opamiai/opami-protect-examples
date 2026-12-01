# Opami Protect: handle errors and wait for Retry-After. Needs OPAMI_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found, so the placeholder map in
# the response is the only way back. This script keeps it in memory.
import os
import sys
import time

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")

from opami_protect import (APIConnectionError, APIError, APITimeoutError,
                           InsufficientCreditError, ModelBusyError, OpamiProtect,
                           OpamiProtectError, RateLimitedError)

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


# 1. Send text
try:
    try:
        result = client.protect(ticket)
    except (RateLimitedError, ModelBusyError) as err:
        # The SDK has already retried. Wait as long as the API asks, then try once more.
        print(f"{err.code}: waiting {err.retry_after} s (request_id {err.request_id})",
              file=sys.stderr)
        time.sleep(err.retry_after)
        result = client.protect(ticket)
except InsufficientCreditError as err:
    sys.exit(f"{err.code}: {err.message} Top up at console.opami.ai (request_id {err.request_id})")
except (APIConnectionError, APITimeoutError) as err:
    sys.exit("The call may have run. Retry it with the same Idempotency-Key: see python/retry.py" if err.may_have_run else str(err))
except APIError as err:  # any other API error; never prints your text or key
    sys.exit(f"{err.code}: {err.message} (request_id {err.request_id})")
except OpamiProtectError as err:
    sys.exit(f"Opami Protect error: {err}")

# 2. Get badges back
print("Sent to the model:", result.text)

# 3. Call your model
answer = call_model("Draft a short reply to this ticket:\n" + result.text)

# 4. Put real details back
print("Answer:", result.restore(answer))
