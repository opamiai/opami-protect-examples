# Opami Protect: default detections, then the four steps. Needs OPAMI_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found, so the placeholder map in
# the response is the only way back. This script keeps it in memory.
import os
import sys

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")

from opami_protect import OpamiProtect

client = OpamiProtect()  # reads OPAMI_API_KEY and sends model protect-v1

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
# Two calls to show both kinds of result; each is billed. In your app, protect() alone
# is enough: its result has the same detections.
found = client.detect(ticket)  # no options: every type, offsets only
protected = client.protect(ticket)  # the same text, with placeholders

# 2. Get badges back
print(f"Found {len(found.detections)} detections:")
for d in found.detections:
    # start/end are code points, so ticket[d.start:d.end] == d.text
    print(f"  {d.type} {d.start}..{d.end} {d.text}")
print("Sent to the model:", protected.text)

# 3. Call your model
answer = call_model("Draft a short reply to this ticket:\n" + protected.text)

# 4. Put real details back
print("Answer:", protected.restore(answer))
