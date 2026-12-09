"use strict";

const opponentForm = document.getElementById("opponent-form");
const opponentMessage = document.getElementById("opponent-message");
const opponentProvenance = document.getElementById("opponent-provenance");
const opponentResults = document.getElementById("opponent-results");
const opponentFields = document.getElementById("opponent-fields");
const opponentNames = {
  defense: "Defensive efficiency allowed",
  pace: "Opponent pace",
  position: "Stats allowed by position",
  similar: "Stats allowed to similar roles and playstyles",
  scheme: "Scheme-specific evidence",
};

function opponentInput(labelText, name, type = "text") {
  const label = document.createElement("label");
  label.textContent = labelText;
  const input = document.createElement("input");
  input.name = name;
  input.type = type;
  if (type === "number") {
    input.min = name.endsWith("_n") ? "1" : "0";
    input.step = name.endsWith("_n") ? "1" : "any";
    if (name.endsWith("_n")) input.max = "10000";
  } else {
    input.maxLength = 200;
  }
  label.append(input);
  return label;
}

for (const [key, name] of Object.entries(opponentNames)) {
  const section = document.createElement("div");
  section.className = "entry";
  const title = document.createElement("h3");
  title.textContent = name;
  const fields = document.createElement("div");
  fields.className = "fields";
  fields.append(
    opponentInput("Metric, units, timeframe and sample unit", `${key}_definition`),
    opponentInput("Opponent value", `${key}_observed`, "number"),
    opponentInput("Reference value", `${key}_reference`, "number"),
    opponentInput("Opponent sample count", `${key}_observed_n`, "number"),
    opponentInput("Reference sample count", `${key}_reference_n`, "number"),
  );
  if (key !== "defense" && key !== "pace") {
    const label = document.createElement("label");
    label.textContent = "Direction favorable to player";
    const select = document.createElement("select");
    select.name = `${key}_direction`;
    for (const [value, text] of [["", "Not supplied"], ["higher", "Higher is favorable"], ["lower", "Lower is favorable"]]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      select.append(option);
    }
    label.append(select);
    fields.append(label);
  }
  section.append(title, fields);
  opponentFields.append(section);
}

function clearOpponent() {
  updateResearchSnapshot("opponent", null);
  opponentMessage.textContent = "Inputs changed; run the analysis again.";
  opponentProvenance.hidden = true;
  opponentResults.replaceChildren();
}

opponentForm.addEventListener("input", clearOpponent);
opponentForm.addEventListener("change", clearOpponent);

function opponentLine(title, value, flagged = false) {
  const paragraph = document.createElement("p");
  const label = document.createElement("strong");
  label.textContent = `${title}: `;
  paragraph.append(label, document.createTextNode(value));
  if (flagged) paragraph.className = "flag";
  opponentResults.append(paragraph);
}

function opponentValue(value) {
  return value === null ? "unavailable" : String(value);
}

opponentForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!opponentForm.reportValidity()) return;
  const inputs = {};
  for (const [key, value] of new FormData(opponentForm)) {
    if (value.trim()) inputs[key] = value.trim();
  }
  updateResearchSnapshot("opponent", null);
  const controls = opponentForm.querySelectorAll("input, select, button");
  for (const control of controls) control.disabled = true;
  opponentResults.replaceChildren();
  opponentProvenance.hidden = true;
  opponentMessage.textContent = "Analyzing supplied evidence…";
  try {
    const response = await fetch("/api/opponent", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(inputs),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    updateResearchSnapshot("opponent", inputs);
    opponentMessage.textContent = "Descriptive signals only; not a forecast or betting advice.";
    opponentProvenance.textContent = `Input source (user supplied): ${result.source} · Source last updated: ${result.source_updated_at || "not supplied"} · Analyzed: ${result.analyzed_at}`;
    opponentProvenance.hidden = false;
    opponentLine("Position", result.position || "Unavailable");
    opponentLine("Role and playstyle", result.role || "Unavailable");
    opponentLine("Comparable criteria", result.similar_criteria ?
      `${result.similar_criteria} — ${result.similar_confirmed === "confirmed" ? "confirmed by user" : "UNCONFIRMED"}` : "Unavailable", result.similar_confirmed === "unconfirmed");
    opponentLine("Defensive scheme", result.scheme_description ?
      `${result.scheme_description} — ${result.scheme_confirmed === "confirmed" ? "confirmed by user" : "UNCONFIRMED"}` : "Unavailable", result.scheme_confirmed === "unconfirmed");
    opponentLine("Comparison rule", `Threshold: ${result.threshold === null ? "unavailable" : `${result.threshold}%`}; minimum per group: ${opponentValue(result.min_sample)}.`);
    for (const factor of result.factors) {
      const card = document.createElement("article");
      card.className = "record";
      const heading = document.createElement("h3");
      heading.textContent = `${factor.name}: ${factor.classification}`;
      const evidence = document.createElement("p");
      evidence.className = "record-source";
      evidence.textContent = `Definition: ${factor.definition || "unavailable"} · Opponent: ${opponentValue(factor.observed)} (n=${opponentValue(factor.observed_n)}) · Reference: ${opponentValue(factor.reference)} (n=${opponentValue(factor.reference_n)}) · Relative difference: ${factor.relative_change_pct === null ? "unavailable" : `${factor.relative_change_pct.toFixed(2)}%`} · Favorable direction: ${factor.direction || "unavailable"}`;
      const assessment = document.createElement("p");
      assessment.textContent = factor.assessment;
      const explanation = document.createElement("p");
      explanation.textContent = factor.explanation;
      card.append(heading, evidence, assessment, explanation);
      opponentResults.append(card);
    }
  } catch (error) {
    opponentMessage.textContent = error.message || "Unable to analyze evidence.";
  } finally {
    for (const control of controls) control.disabled = false;
  }
});
