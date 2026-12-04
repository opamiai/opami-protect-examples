# Opami Protect: protect a corpus before indexing it. Needs OPAMI_API_KEY.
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
docs = [
    ticket,
    "Rui Matos at Portocal says delivery 877 arrived late: rui.matos@portocal.example.",
    "Inês Duarte asked Lusomar for a refund on order 5120: ines.duarte@mail.example.",
]


def retrieve(question, chunks, k=2):
    # Stand-in for your vector DB (swap in your vector DB): top k by shared words.
    words = lambda t: set(t.lower().replace("?", " ").replace(".", " ").split())  # noqa: E731
    return sorted(chunks, key=lambda c: -len(words(question) & words(c)))[:k]


def call_model(prompt):
    # Stand-in for your model call. It answers with the badged chunks.
    return "Thanks for writing. We are checking this:\n" + prompt.split("\n", 1)[-1]


# 1. Send text
# One call, one shared map. A call takes up to 20,000 characters.
# Placeholder numbers restart in each call: never mix chunks from different
# calls in one prompt. A question that can hold personal data must be
# protected in the same call, as one more document.
result = client.protect("\n\n".join(docs))

# 2. Get badges back: only badged text reaches the embedding model and the store
chunks = result.text.split("\n\n")
if len(chunks) != len(docs):
    sys.exit(f"Expected {len(docs)} chunks, got {len(chunks)}: do not index them")
print("Stored in the vector store:")
for chunk in chunks:
    print("-", chunk)

# 3. Call your model
question = "What is wrong with invoice 2041?"
answer = call_model("Answer from these notes:\n" + "\n".join(retrieve(question, chunks)))

# 4. Put real details back
print("Answer:", result.restore(answer))
