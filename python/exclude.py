# Opami Protect: keep some types readable with exclude. Needs OPAMI_API_KEY.
# Placeholders are pseudonymisation, not anonymity: anything the model misses
# stays in the text, and the rest of the text can still identify a person.
# The API keeps neither your text nor what it found, so the placeholder map in
# the response is the only way back. This script keeps it in memory.
import os
import sys

if not os.environ.get("OPAMI_API_KEY"):
    sys.exit("Set OPAMI_API_KEY first")

from opami_protect import OpamiProtect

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
# exclude takes a category ("organization"), a category.sub pair or a full type.
# Excluded types get no placeholder and stay readable.
# The text is billed in full whether or not you exclude types.
result = client.protect(ticket, exclude=["organization"])
# client.protect(ticket, exclude=["organisation"])  # typo: raises UnknownCategoryError (400 unknown_category)

# 2. Get badges back: Lusomar stays readable; names, email and tax number are badges
print("Sent to the model:", result.text)

# 3. Call your model
answer = call_model("Draft a short reply to this ticket:\n" + result.text)

# 4. Put real details back
print("Answer:", result.restore(answer))
