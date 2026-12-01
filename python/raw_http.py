# Opami Protect over plain HTTP with requests, no SDK. Needs OPAMI_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found, so the placeholder map in
# the response is the only way back. This script keeps it in memory.
import os
import sys

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")

import requests

URL = "https://api-protect.opami.ai/v1/detect"
HEADERS = {"Authorization": f"Bearer {os.environ['OPAMI_API_KEY']}"}

ticket = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)


def call_model(prompt):
    # Stand-in for your OpenAI or own-model call. It answers with the
    # badged ticket, so step 4 has placeholders to put back.
    return "Thanks for writing. We are checking this:\n" + prompt.split("\n", 1)[-1]


def restore(answer, real):
    for badge, original in real.items():
        answer = answer.replace(badge, original)
    return answer


# 1. Send text
body = {"model": "protect-v1", "text": ticket, "output": "placeholders"}
reply = requests.post(URL, headers=HEADERS, json=body, timeout=65)
reply.raise_for_status()

# 2. Get badges back: placeholder_text is safe to send to a model
result = reply.json()
safe_text = result["placeholder_text"]
real = {p["placeholder"]: p["text"] for p in result["placeholders"]}
print("Sent to the model:", safe_text)

# 3. Call your model
answer = call_model("Draft a short reply to this ticket:\n" + safe_text)

# 4. Put real details back
print("Answer:", restore(answer, real))
