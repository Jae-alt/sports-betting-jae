"use strict";

const gradingForm = document.getElementById("grading-form");
const gradingMessage = document.getElementById("grading-message");
const gradingResults = document.getElementById("grading-results");
let gradingRevision = 0;

function clearGrading(event) {
  gradingRevision++;
  if (event.target && ["event", "side", "decimal_odds", "market_source", "market_updated_at"].includes(event.target.name)) {
    gradingForm.elements.identity_confirmed.value = "";
  }
  gradingMessage.textContent = "Inputs changed; grade again.";
  gradingResults.replaceChildren();
}
gradingForm.addEventListener("input", clearGrading);
gradingForm.addEventListener("change", clearGrading);

function gradingLine(title, value, flagged = false) {
  const paragraph = document.createElement("p");
  const label = document.createElement("strong");
  label.textContent = `${title}: `;
  paragraph.append(label, document.createTextNode(value));
  if (flagged) paragraph.className = "flag";
  gradingResults.append(paragraph);
}

function scheduleGradeExpiry(expiresAt, revision, formRevision) {
  const remaining = Date.parse(expiresAt) - Date.now();
  if (revision !== researchRevision || formRevision !== gradingRevision) return;
  if (remaining <= 0) {
    gradingRevision++;
    gradingMessage.textContent = "Evidence expired; refresh the sources and grade again.";
    gradingResults.replaceChildren();
    return;
  }
  setTimeout(() => scheduleGradeExpiry(expiresAt, revision, formRevision), Math.min(remaining, 2147483647));
}

gradingForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!gradingForm.reportValidity()) return;
  const inputs = {};
  for (const [key, value] of new FormData(gradingForm)) {
    if (value.trim()) inputs[key] = value.trim();
  }
  inputs.snapshots = {...researchSnapshots};
  const revision = researchRevision;
  const formRevision = ++gradingRevision;
  const controls = gradingForm.querySelectorAll("input, textarea, select, button");
  for (const control of controls) control.disabled = true;
  gradingResults.replaceChildren();
  gradingMessage.textContent = "Validating evidence and chronological backtest…";
  try {
    const response = await fetch("/api/grading", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(inputs),
    });
    const result = await response.json();
    if (revision !== researchRevision || formRevision !== gradingRevision) return;
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    gradingMessage.textContent = result.grade === null ? "Insufficient evidence: no numeric grade." :
      `Research grade: ${result.grade.toFixed(1)} / 100. This is not a win probability.`;
    for (const reason of result.reasons) gradingLine("Insufficient evidence", reason, true);
    if (!result.validation) return;
    scheduleGradeExpiry(result.expires_at, revision, formRevision);
    if (formRevision !== gradingRevision) return;
    gradingLine("Freshness", `Evaluated ${result.graded_at}; expires ${result.expires_at} or when inputs change.`);
    const test = result.validation;
    gradingLine("Weight selection", `${test.selected}; ${test.selection_props} props (${test.selection_wins} wins) in ${test.selection_groups} game-start groups. Candidate AUCs: ${Object.entries(test.selection_auc).map(([name, value]) => `${name} ${value.toFixed(3)}`).join(", ")}.`);
    gradingLine("Independent holdout", `Starts ${test.holdout_starts_at}; AUC ${test.holdout_auc.toFixed(3)}; equal-weight AUC ${test.equal_holdout_auc.toFixed(3)}; lower 95% bootstrap bound ${test.holdout_auc_lower_95.toFixed(3)}, improvement bound ${test.holdout_improvement_lower_95.toFixed(3)}; ${test.holdout_props} props (${test.holdout_wins} wins) in ${test.holdout_groups} groups; ${test.bootstrap_replicates} bootstrap samples; ${test.pushes_excluded} pushes excluded. ${test.validated ? "Passed" : "FAILED"}.`, !test.validated);
    const e = result.evidence;
    const descriptions = {
      data_quality: `Calibration residuals ${e.calibration_residuals}; score = min(100, 2 × residual count). This is only a sample-size proxy, not verified accuracy.`,
      role_stability: `Projected / recent / baseline minutes ${e.minutes_projected} / ${e.minutes_recent} / ${e.minutes_baseline}; largest relative change penalized; ${e.blowout_flag ? "25-point spread penalty" : "no spread penalty"} (home spread ${e.spread}, threshold ${e.spread_limit}).`,
      matchup_quality: `${e.matchup_key}, side-adjusted relative difference ${e.matchup_change_pct.toFixed(2)}%, threshold ${e.matchup_threshold}%; score = clamp(50 + 25 × difference / threshold).`,
      opportunity_consistency: `${e.opportunity_basis}: projected / recent / baseline ${e.opportunity_projected} / ${e.opportunity_recent} / ${e.opportunity_baseline}; largest relative change penalized; ${e.efficiency_flag ? "15-point unusual-efficiency penalty" : "no unusual-efficiency penalty"}. ${e.efficiency_assessment} (${e.efficiency_change_pct.toFixed(2)}%).`,
      projection_uncertainty: `90% interval width ${e.interval_width.toFixed(2)}; tolerance ${e.uncertainty_tolerance}; score = clamp(100 × (1 − width / tolerance)). Holdout coverage ${(100 * e.prediction_holdout_coverage).toFixed(1)}% across ${e.prediction_holdout_interval_games} games.`,
      market_value: `Estimated net return per unit ${(e.expected_return * 100).toFixed(2)}% at decimal odds ${e.decimal_odds}; score = clamp(50 + 100 × estimated net return). Pushes have zero return.`,
    };
    for (const [name, factor] of Object.entries(result.factors)) {
      gradingLine(name.replaceAll("_", " "), `${factor.score.toFixed(1)} × ${(factor.weight * 100).toFixed(1)}% = ${factor.contribution.toFixed(2)} points. ${descriptions[name]}`);
    }
    const p = result.estimated_probabilities;
    gradingLine("Separate model estimates", `${e.player}, ${e.event}, ${result.statistic}, ${e.side} ${result.line}: over ${(100 * p.over).toFixed(1)}%, under ${(100 * p.under).toFixed(1)}%, push ${(100 * p.push).toFixed(1)}%. Not derived from the grade.`);
    gradingLine("Data sources", `Statistics: ${e.stats_source}, user-reported update ${e.stats_updated_at}, retrieved ${e.data_retrieved_at.data_stats}. Props: ${e.props_source}, retrieved ${e.data_retrieved_at.data_props}. Market: ${e.market_source}, user-reported update ${e.market_updated_at}.`);
    gradingLine("Provider dataset last updated", `Statistics: ${e.provider_updated_at.data_stats || "not supplied"}; props: ${e.provider_updated_at.data_props || "not supplied"}.`);
    gradingLine("Provider search filters", `Statistics: ${JSON.stringify(e.data_filters.data_stats)}; props: ${JSON.stringify(e.data_filters.data_props)}. Verify the records match this player and event.`);
    for (const [name, source] of Object.entries(e.module_sources)) {
      gradingLine(`${name} source`, `${source.source}; user-reported last update ${source.updated_at}.`);
    }
    for (const item of e.availability_current) gradingLine(item.name, `${item.value} — confirmed by user.`);
    for (const item of e.teammates) gradingLine(`Teammate ${item.name}`, `${item.status} — confirmed by user.`);
    for (const comparison of e.availability_comparisons) {
      for (const [metric, values] of Object.entries(comparison.metrics)) {
        gradingLine(`Teammate ${comparison.teammate} / ${metric}`, `Available n=${values.available.count}, mean ${values.available.mean === null ? "unavailable" : values.available.mean.toFixed(2)}; unavailable n=${values.unavailable.count}, mean ${values.unavailable.mean === null ? "unavailable" : values.unavailable.mean.toFixed(2)}; difference ${values.difference === null ? "unavailable" : values.difference.toFixed(2)}. Descriptive only.`);
      }
    }
    for (const warning of e.prediction_warnings) gradingLine("Prediction warning", warning, true);
    gradingLine("Limitations", "All inputs, source times, prop matching, active status, historical pre-game scores and settlement times are user-supplied and unverified. A passing historical holdout does not guarantee future performance.");
  } catch (error) {
    if (revision === researchRevision && formRevision === gradingRevision) {
      gradingMessage.textContent = `No grade: ${error.message || "Unable to evaluate evidence."}`;
    }
  } finally {
    for (const control of controls) control.disabled = false;
  }
});
