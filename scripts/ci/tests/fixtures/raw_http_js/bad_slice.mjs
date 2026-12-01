// Deliberate bug for the TS-15 negative control, not an example: it slices with API offsets.
const text = process.env.NONBMP_TEXT;
const response = await fetch("https://api-protect.opami.ai/v1/detect", {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.OPAMI_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({ model: "protect-v1", text, output: "placeholders" }),
});
const result = await response.json();
const badges = new Map(result.placeholders.map((p) => [p.entity_id, p.placeholder]));
let safe = text;
for (const d of [...result.detections].reverse()) {
  // Bug: d.start and d.end are code points, but slice takes UTF-16 indexes.
  safe = safe.slice(0, d.start) + badges.get(d.entity_id) + safe.slice(d.end);
}
console.log("Sent to the model:", safe);
let answer = "Thanks for writing. We are checking this:\n" + safe;
for (const p of result.placeholders) {
  answer = answer.split(p.placeholder).join(p.text);
}
console.log("Answer:", answer);
