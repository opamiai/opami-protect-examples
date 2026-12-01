# Opami Protect + LiteLLM: your own code hides private data before completion()
# and puts it back after. There is no Opami plugin or callback for LiteLLM.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# Needs OPAMI_API_KEY and OPENAI_API_KEY. `result` keeps the placeholder map.
import os
import sys

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")
if not os.environ.get("OPENAI_API_KEY"):
    sys.exit("Set OPENAI_API_KEY first")

from litellm import completion
from opami_protect import OpamiProtect

# OpenAI's cheapest current small chat model, checked on
# https://platform.openai.com/docs/models on 2026-11-20.
MODEL = "gpt-6-luna"

ticket = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)

client = OpamiProtect()  # reads OPAMI_API_KEY

# 1. Send text
result = client.protect(ticket)

# 2. Get badges back: result.text is safe to send, result keeps the map
print("Sent to LiteLLM:", result.text)

# 3. Call your model
# LiteLLM reads OPENAI_API_KEY; "openai/" picks the provider.
response = completion(
    model="openai/" + MODEL,
    messages=[{"role": "user", "content": "Draft a short reply to this ticket:\n" + result.text}],
)
answer = response.choices[0].message.content

# 4. Put real details back
print("Answer:", result.restore(answer))
