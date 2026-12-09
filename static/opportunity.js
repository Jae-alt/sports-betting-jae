"use strict";

const opportunityForm = document.getElementById("opportunity-form");
const opportunityMessage = document.getElementById("opportunity-message");
const opportunityProvenance = document.getElementById("opportunity-provenance");
const opportunityResults = document.getElementById("opportunity-results");
const opportunityFields = document.getElementById("opportunity-fields");
const opportunityBasis = document.getElementById("efficiency-basis");
const opportunityNames = {
  minutes: "Minutes", usage: "Usage rate (%)", fga: "Field goal attempts",
  touches: "Touches", potential_assists: "Potential assists", rebound_chances: "Rebound chances",
  possessions: "Player possession volume",
};

for (const [key, name] of Object.entries(opportunityNames)) {
  const row = document.createElement("div");
  row.className = "fields";
  for (const [period, title] of [["projected", "Projected"], ["recent", "Recent"], ["baseline", "Baseline"]]) {
    const label = document.createElement("label");
    label.textContent = `${title} ${name.toLowerCase()}`;
    const input = document.createElement("input");
    input.name = `${period}_${key}`;
    input.type = "number";
    input.min = "0";
    input.step = "any";
    if (key === "usage") input.max = "100";
    label.append(input);
    row.append(label);
  }
  opportunityFields.append(row);
  if (key !== "usage") {
    const item = document.createElement("option");
    item.value = key;
    item.textContent = name;
    opportunityBasis.append(item);
  }
}

function clearOpportunity() {
  updateResearchSnapshot("opportunity", null);
  opportunityMessage.textContent = "Inputs changed; run the analysis again.";
  opportunityProvenance.hidden = true;
  opportunityResults.replaceChildren();
}

opportunityForm.addEventListener("input", clearOpportunity);
opportunityForm.addEventListener("change", clearOpportunity);

function opportunityLine(title, text, flagged = false) {
  const row = document.createElement("p");
  const heading = document.createElement("strong");
  heading.textContent = `${title}: `;
  row.append(heading, document.createTextNode(text));
  if (flagged) row.className = "flag";
  opportunityResults.append(row);
}

function displayNumber(value) {
  return value === null ? "unavailable" : String(value);
}

opportunityForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!opportunityForm.reportValidity()) return;
  const inputs = {};
  for (const [key, value] of new FormData(opportunityForm)) {
    if (value.trim()) inputs[key] = value.trim();
  }
  updateResearchSnapshot("opportunity", null);
  const controls = opportunityForm.querySelectorAll("input, select, button");
  for (const control of controls) control.disabled = true;
  opportunityResults.replaceChildren();
  opportunityProvenance.hidden = true;
  opportunityMessage.textContent = "Analyzing supplied inputs…";
  try {
    const response = await fetch("/api/opportunity", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(inputs),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    updateResearchSnapshot("opportunity", inputs);
    opportunityMessage.textContent = "Descriptive comparisons only; not a forecast or betting advice.";
    opportunityProvenance.textContent = `Input source (user supplied): ${result.source} · Source last updated: ${result.source_updated_at || "not supplied"} · Analyzed: ${result.analyzed_at}`;
    opportunityProvenance.hidden = false;
    opportunityLine("Player role", result.role === null ? "Unavailable" :
      `${result.role} — ${result.role_confirmed === "confirmed" ? "confirmed by user" : "UNCONFIRMED"}. Role can affect involvement and playing time.`, result.role_confirmed === "unconfirmed");
    for (const metric of result.metrics) {
      const card = document.createElement("article");
      card.className = "record";
      const heading = document.createElement("h3");
      heading.textContent = metric.name;
      const values = document.createElement("p");
      values.className = "record-source";
      values.textContent = `Projected: ${displayNumber(metric.projected)}; recent: ${displayNumber(metric.recent)}; baseline: ${displayNumber(metric.baseline)}. ${metric.comparisons.join(" ")}`;
      const explanation = document.createElement("p");
      explanation.textContent = metric.explanation;
      card.append(heading, values, explanation);
      opportunityResults.append(card);
    }
    const efficiency = result.efficiency;
    opportunityLine("Efficiency basis", efficiency.basis ? `${efficiency.production_label || "Production"} per ${opportunityNames[efficiency.basis].toLowerCase()}` : "Unavailable");
    opportunityLine("Efficiency rates", `Recent: ${displayNumber(efficiency.recent_rate)}; baseline: ${displayNumber(efficiency.baseline_rate)}; relative change: ${efficiency.relative_change_pct === null ? "unavailable" : `${efficiency.relative_change_pct.toFixed(2)}%`}.`);
    opportunityLine("Sample / threshold", `Recent games: ${displayNumber(result.samples.recent_games)}; baseline games: ${displayNumber(result.samples.baseline_games)}; minimum each: ${displayNumber(result.samples.min_games)}; unusual increase threshold: ${result.samples.efficiency_threshold === null ? "unavailable" : `${result.samples.efficiency_threshold}%`}.`);
    opportunityLine("Assessment", efficiency.assessment);
  } catch (error) {
    opportunityMessage.textContent = error.message || "Unable to analyze inputs.";
  } finally {
    for (const control of controls) control.disabled = false;
  }
});
