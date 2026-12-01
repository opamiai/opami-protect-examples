# Opami Protect + OpenAI: only the badged text goes to OpenAI.
# Needs OPAMI_API_KEY and OPENAI_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found: `result` keeps the map.
import os
import sys

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")
if not os.environ.get("OPENAI_API_KEY"):
    sys.exit("Set OPENAI_API_KEY first")

from opami_protect import OpamiProtect
from openai import OpenAI

# OpenAI's cheapest current small chat model, checked on
# https://platform.openai.com/docs/models on 2026-11-20.
MODEL = "gpt-6-luna"

ticket = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)

client = OpamiProtect()  # reads OPAMI_API_KEY
openai_client = OpenAI()  # reads OPENAI_API_KEY

# 1. Send text
result = client.protect(ticket)

# 2. Get badges back: result.text is safe to send, result keeps the map
print("Sent to OpenAI:", result.text)

# 3. Call your model
completion = openai_client.chat.completions.create(
    model=MODEL,
    messages=[{"role": "user", "content": "Draft a short reply to this ticket:\n" + result.text}],
)
answer = completion.choices[0].message.content

# 4. Put real details back
print("Answer:", result.restore(answer))
