"use strict";

const assistantForm = document.getElementById("research-form");
const assistantMessage = document.getElementById("research-message");
const assistantResults = document.getElementById("research-results");
let assistantRevision = 0;

function clearAssistant(event) {
  assistantRevision++;
  if (assistantForm.elements && event.target && event.target.name !== "identity_confirmed") {
    assistantForm.elements.identity_confirmed.value = "";
  }
  assistantMessage.textContent = "Inputs changed; run the assistant again.";
  assistantResults.replaceChildren();
}
assistantForm.addEventListener("input", clearAssistant);
assistantForm.addEventListener("change", clearAssistant);

const researchEventsButton = document.getElementById("research-events-button");
const researchEventsMessage = document.getElementById("research-events-message");
const researchEvent = document.getElementById("research-event");
researchEventsButton.addEventListener("click", async () => {
  clearAssistant({target: {name: "odds_event_id"}});
  researchEventsButton.disabled = true;
  researchEvent.disabled = true;
  researchEvent.replaceChildren(option("", "Choose an event"));
  researchEventsMessage.textContent = "Loading upcoming NBA events…";
  try {
    const response = await fetch("/api/nba-events", {cache: "no-store"});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    for (const event of result.events) {
      researchEvent.append(option(event.id, `${event.away_team} at ${event.home_team} — ${event.commence_time}`));
    }
    researchEventsMessage.textContent = `${result.events.length} upcoming event(s). ${result.source}; retrieved ${result.retrieved_at}.`;
  } catch (error) {
    researchEventsMessage.textContent = error.message || "Unable to load events.";
  } finally {
    researchEventsButton.disabled = false;
    researchEvent.disabled = false;
  }
});

function assistantLine(title, text, flagged = false) {
  const row = document.createElement("p");
  const label = document.createElement("strong");
  label.textContent = `${title}: `;
  row.append(label, document.createTextNode(text));
  if (flagged) row.className = "flag";
  assistantResults.append(row);
}

function expireAssistant(expiresAt, revision, requestRevision) {
  if (revision !== researchRevision || requestRevision !== assistantRevision) return;
  const remaining = Date.parse(expiresAt) - Date.now();
  if (remaining <= 0) {
    assistantRevision++;
    assistantMessage.textContent = "The corroborated quote expired; refresh the report.";
    assistantResults.replaceChildren();
  } else {
    setTimeout(() => expireAssistant(expiresAt, revision, requestRevision), Math.min(remaining, 2147483647));
  }
}

assistantForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!assistantForm.reportValidity()) return;
  const data = {};
  for (const [key, value] of new FormData(assistantForm)) {
    if (value.trim()) data[key] = value.trim();
  }
  data.snapshots = {...researchSnapshots};
  const revision = researchRevision;
  const requestRevision = ++assistantRevision;
  const controls = assistantForm.querySelectorAll("input, select, button");
  for (const control of controls) control.disabled = true;
  assistantResults.replaceChildren();
  assistantMessage.textContent = "Retrieving and corroborating the quote, then consulting the local model…";
  try {
    const response = await fetch("/api/research", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
    });
    const result = await response.json();
    if (revision !== researchRevision || requestRevision !== assistantRevision) return;
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    expireAssistant(result.quote.expires_at, revision, requestRevision);
    if (requestRevision !== assistantRevision) return;
    assistantMessage.textContent = "Corroborated quote; all other phase inputs remain unverified. The local model only orders the report.";
    const quote = result.quote;
    assistantLine("Corroborated quote", `${quote.player}, ${quote.game}, ${quote.statistic} ${quote.side} ${quote.line}, ${quote.book}, American odds ${quote.american_odds}. Game ${quote.game_time}; quote expires ${quote.expires_at}.`);
    for (const source of quote.sources) {
      const row = document.createElement("p");
      const link = document.createElement("a");
      link.href = source.url;
      link.textContent = source.name;
      row.append(link, document.createTextNode(` — ${source.reference}; ${source.timestamp_kind} ${source.updated_at || "not supplied"}; retrieved ${source.retrieved_at}.`));
      assistantResults.append(row);
    }
    for (const [polarity, label] of [["support", "Conditional supporting evidence"], ["oppose", "Conditional opposing evidence"]]) {
      const findings = result.order.flatMap(name => result.phases[name].findings
        .filter(finding => finding.polarity === polarity).map(finding => {
          const phase = result.phases[name];
          return `${name}: ${finding.text} [User-reported source: ${phase.source || "not supplied"}; updated: ${phase.updated_at || "not supplied"}; not independently corroborated.]`;
        }));
      assistantLine(label, findings.length ? findings.join(" ") : "None available; absence of evidence is not evidence for the other side.", true);
    }
    for (const name of result.order) {
      const phase = result.phases[name];
      assistantLine(name, phase.status === "missing" ? "Unavailable: this analysis was not supplied." :
        `${phase.status}. ${phase.source ? `User-reported source: ${phase.source}; last updated: ${phase.updated_at || "not supplied"}.` : ""}`, phase.status !== "corroborated");
      for (const finding of phase.findings) assistantLine("Finding", finding.text, phase.status !== "corroborated");
    }
    const prediction = result.prediction;
    assistantLine("Authoritative model calculation", `${prediction.selected_model}; projection ${prediction.projected.toFixed(2)}, line ${prediction.line}; holdout MAE ${prediction.holdout.mae.toFixed(2)} over ${prediction.holdout.games} games; residuals ${prediction.calibration_residuals}; holdout interval coverage ${prediction.holdout.interval_coverage === null ? "unavailable" : `${(prediction.holdout.interval_coverage * 100).toFixed(1)}%`} (n=${prediction.holdout.interval_games}). Conditional on unverified inputs.`);
    if (prediction.probabilities && prediction.interval) {
      const p = prediction.probabilities;
      assistantLine("Separate model probabilities", `Over ${(p.over * 100).toFixed(1)}%; under ${(p.under * 100).toFixed(1)}%; push ${(p.push * 100).toFixed(1)}%. 90% empirical interval ${prediction.interval.lower.toFixed(2)} to ${prediction.interval.upper.toFixed(2)}.`);
    } else {
      assistantLine("Model probabilities", "Unavailable; insufficient out-of-sample residuals.", true);
    }
    for (const limitation of result.limitations) assistantLine("Limitation", limitation, true);
  } catch (error) {
    if (revision === researchRevision && requestRevision === assistantRevision) {
      assistantMessage.textContent = `Report unavailable: ${error.message || "Unable to analyze the prop."}`;
    }
  } finally {
    for (const control of controls) control.disabled = false;
  }
});
