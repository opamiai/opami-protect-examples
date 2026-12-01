// Opami Protect over plain HTTP with Node's built-in fetch: no SDK, no npm install.
// Needs OPAMI_API_KEY and Node 22 or later. Run: node js/raw-http.mjs
// Placeholders are pseudonymisation, not anonymity: anything the model misses
// stays in the text, and the rest of the text can still identify a person.
// The API keeps nothing: the placeholder map in the response, kept here in memory, is the only way back.

if (!process.env.OPAMI_API_KEY) {
  console.error("Set OPAMI_API_KEY first");
  process.exit(1);
}

const ticket =
  "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on " +
  "invoice 2041. She wrote from ana.silva@lusomar.example and wants " +
  "Bruno Costa to call her. Ana also asked Marta Reis to join.";

function callModel(prompt) {
  // Stand-in for your OpenAI or own-model call. It answers with the
  // badged ticket, so step 4 has placeholders to put back.
  return "Thanks for writing. We are checking this:\n" + prompt.slice(prompt.indexOf("\n") + 1);
}

function restore(answer, real) {
  for (const [badge, original] of real) {
    answer = answer.split(badge).join(original);
  }
  return answer;
}

// 1. Send text
const response = await fetch("https://api-protect.opami.ai/v1/detect", {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.OPAMI_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({ model: "protect-v1", text: ticket, output: "placeholders" }),
  signal: AbortSignal.timeout(65_000),
});
if (!response.ok) {
  const { error, request_id } = await response.json().catch(() => ({}));
  const why = error ? `${error.code}: ${error.message}` : "no JSON error body";
  console.error(`Opami API error ${response.status} ${why} (request_id ${request_id ?? "none"})`);
  process.exit(1);
}

// 2. Get badges back: placeholder_text is safe to send to a model
const result = await response.json();
const safeText = result.placeholder_text;
const real = new Map(result.placeholders.map((p) => [p.placeholder, p.text]));
console.log("Sent to the model:", safeText);

// 3. Call your model
const answer = callModel("Draft a short reply to this ticket:\n" + safeText);

// 4. Put real details back
console.log("Answer:", restore(answer, real));
