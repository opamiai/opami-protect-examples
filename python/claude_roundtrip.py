# Opami Protect + Claude: only the badged text goes to Claude.
# Needs OPAMI_API_KEY and ANTHROPIC_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found: `result` keeps the map.
import os
import sys

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")
if not os.environ.get("ANTHROPIC_API_KEY"):
    sys.exit("Set ANTHROPIC_API_KEY first")

from anthropic import Anthropic
from opami_protect import OpamiProtect

MODEL = "claude-haiku-5-5"

ticket = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)

client = OpamiProtect()  # reads OPAMI_API_KEY
claude = Anthropic()  # reads ANTHROPIC_API_KEY

# 1. Send text
result = client.protect(ticket)

# 2. Get badges back: result.text is safe to send, result keeps the map
print("Sent to Claude:", result.text)

# 3. Call your model
message = claude.messages.create(
    model=MODEL,
    max_tokens=16000,
    messages=[{"role": "user", "content": "Draft a short reply to this ticket:\n" + result.text}],
)
if message.stop_reason != "end_turn":  # for example "refusal" or "max_tokens"
    sys.exit(f"Claude stopped early: {message.stop_reason}")
# Claude may send a thinking block first, so keep only the text blocks.
answer = "".join(block.text for block in message.content if block.type == "text")

# 4. Put real details back
print("Answer:", result.restore(answer))
