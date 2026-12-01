# Opami Protect: realistic fakes with output="replace". Needs OPAMI_API_KEY.
# Replace is live and billed at 2x the placeholder price.
# Fakes are pseudonymisation, not anonymity: anything the model misses stays in
# the text, among realistic fakes that make it harder to spot.
# The API keeps nothing, so the replacements list is the only way back.
import os
import re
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
    # ticket it got, so step 4 has fakes to put back.
    return "Thanks for writing. We are checking this:\n" + prompt.split("\n", 1)[-1]


# 1. Send text
# protect()/restore() support placeholders only, so this uses detect() and
# maps the fakes back by hand in step 4.
result = client.detect(ticket, output="replace")

# 2. Get badges back: every detection is now a realistic fake
print("Sent to the model:", result.replaced_text)

# 3. Call your model
answer = call_model("Draft a short reply to this ticket:\n" + result.replaced_text)

# 4. Put real details back
# Each replacement names the ticket slice it replaced (start:end, code points)
# and the fake written there. A fake used for two different originals, such as
# [REDACTED], cannot be mapped back and stays as written.
seen: dict[str, set[str]] = {}
for r in result.replacements:
    seen.setdefault(r.value, set()).add(ticket[r.start:r.end])
back = {fake: orig.pop() for fake, orig in seen.items() if len(orig) == 1}
if back:  # one pass, longest fake first, so a full fake name wins over its first name
    pattern = "|".join(re.escape(f) for f in sorted(back, key=len, reverse=True))
    answer = re.sub(pattern, lambda m: back[m.group(0)], answer)
print("Answer:", answer)
