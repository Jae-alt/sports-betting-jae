"use strict";

const predictionForm = document.getElementById("prediction-form");
const predictionMessage = document.getElementById("prediction-message");
const predictionProvenance = document.getElementById("prediction-provenance");
const predictionResults = document.getElementById("prediction-results");

function clearPrediction() {
  updateResearchSnapshot("prediction", null);
  predictionMessage.textContent = "Inputs changed; run the backtest again.";
  predictionProvenance.hidden = true;
  predictionResults.replaceChildren();
}

predictionForm.addEventListener("input", clearPrediction);
predictionForm.addEventListener("change", clearPrediction);

function predictionLine(title, value, flagged = false) {
  const paragraph = document.createElement("p");
  const label = document.createElement("strong");
  label.textContent = `${title}: `;
  paragraph.append(label, document.createTextNode(value));
  if (flagged) paragraph.className = "flag";
  predictionResults.append(paragraph);
}

predictionForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!predictionForm.reportValidity()) return;
  const inputs = {};
  for (const [key, value] of new FormData(predictionForm)) {
    if (value.trim()) inputs[key] = value.trim();
  }
  updateResearchSnapshot("prediction", null);
  const controls = predictionForm.querySelectorAll("input, textarea, select, button");
  for (const control of controls) control.disabled = true;
  predictionResults.replaceChildren();
  predictionProvenance.hidden = true;
  predictionMessage.textContent = "Running chronological backtests…";
  try {
    const response = await fetch("/api/prediction", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(inputs),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    updateResearchSnapshot("prediction", inputs);
    predictionMessage.textContent = "Estimates are conditional on supplied pre-game inputs and are not guarantees or betting advice.";
    predictionProvenance.textContent = `Input source (user supplied): ${result.source} · Source last updated: ${result.source_updated_at || "not supplied"} · Analyzed: ${result.analyzed_at}`;
    predictionProvenance.hidden = false;
    predictionLine("Selected model", result.selected_model === "historical_mean" ? "Historical mean" : "Regularized feature model");
    predictionLine(`Projected ${result.statistic}`, result.projected.toFixed(2));
    for (const [model, score] of Object.entries(result.validation)) {
      predictionLine(`Validation ${model}`, `MAE ${score.mae.toFixed(2)} over ${score.games} games`);
    }
    predictionLine("Selected model later holdout", `MAE ${result.holdout.mae.toFixed(2)} over ${result.holdout.games} games`);
    predictionLine("Holdout interval coverage", result.holdout.interval_coverage === null ?
      `Unavailable (n=${result.holdout.interval_games})` :
      `${(result.holdout.interval_coverage * 100).toFixed(1)}% of outcomes within prior-residual 90% intervals (n=${result.holdout.interval_games})`);
    predictionLine("Out-of-sample residuals", String(result.calibration_residuals));
    if (result.probabilities) {
      const percent = value => `${(value * 100).toFixed(1)}%`;
      predictionLine(`Line ${result.line}`, `Over ${percent(result.probabilities.over)} · Under ${percent(result.probabilities.under)} · Push ${percent(result.probabilities.push)}`);
      predictionLine("90% empirical interval", `${result.interval.lower.toFixed(2)} to ${result.interval.upper.toFixed(2)}`);
    } else {
      predictionLine("Probabilities and interval", "Unavailable: insufficient out-of-sample residuals.", true);
    }
    for (const warning of result.warnings) predictionLine("Warning", warning, true);
  } catch (error) {
    predictionMessage.textContent = error.message || "Unable to run prediction.";
  } finally {
    for (const control of controls) control.disabled = false;
  }
});
