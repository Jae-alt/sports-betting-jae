"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.value = "";
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(event, callback) { this.listeners[event] = callback; }
  querySelectorAll() { return []; }
  reportValidity() { return true; }
}

const elements = new Map();
const document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  createElement() { return new Element(); },
  createTextNode(value) { return {textContent: value}; },
};
document.getElementById("league").value = "nba";
const requests = [];
let resolveGrading;
let resolveResearch;
const result = {
  source: "User-supplied inputs", source_updated_at: null, analyzed_at: "time",
  role: "Starter", role_confirmed: "unconfirmed",
  metrics: [{name: "Minutes", projected: 0, recent: null, baseline: null,
             comparisons: [], explanation: "Playing time matters."}],
  efficiency: {basis: null, production_label: null, recent_rate: null,
               baseline_rate: null, relative_change_pct: null, assessment: "Unavailable"},
  samples: {recent_games: null, baseline_games: null, min_games: null, efficiency_threshold: null},
};
const opponentResult = {
  source: "User-supplied inputs", source_updated_at: null, analyzed_at: "time",
  position: "Guard", role: null, similar_criteria: null, similar_confirmed: null,
  scheme_description: "Zone", scheme_confirmed: "unconfirmed", threshold: 10, min_sample: 5,
  factors: [{name: "Opponent pace", classification: "Favorable", definition: "Possessions per game",
             observed: 110, reference: 100, observed_n: 8, reference_n: 20,
             relative_change_pct: 10, direction: "higher", assessment: "Favorable", explanation: "More plays."}],
};
const predictionResult = {
  source: "User-supplied inputs", source_updated_at: null, analyzed_at: "time",
  selected_model: "historical_mean", projected: 10, statistic: "points", line: 9.5,
  validation: {historical_mean: {mae: 1, games: 12}, ridge_features: {mae: 2, games: 12}},
  holdout: {mae: 1, games: 6, interval_coverage: null, interval_games: 0},
  calibration_residuals: 18, probabilities: null, interval: null, warnings: [],
};
const fetch = async (url, options) => {
  requests.push({url, options});
  let data;
  if (url === "/api/capabilities") data = [{id: "nba", name: "NBA", datasets: {}}];
  else if (url === "/api/availability") data = {players: []};
  else if (url === "/api/opportunity") data = result;
  else if (url === "/api/opponent") data = opponentResult;
  else if (url === "/api/prediction") data = predictionResult;
  else if (url === "/api/grading") data = await new Promise(resolve => { resolveGrading = resolve; });
  else if (url === "/api/nba-events") data = {source: "The Odds API", retrieved_at: "time",
    events: [{id: "a".repeat(32), away_team: "Away", home_team: "Home", commence_time: "time"}]};
  else if (url === "/api/research") data = await new Promise(resolve => { resolveResearch = resolve; });
  else throw new Error(`Unexpected request: ${url}`);
  return {ok: true, json: async () => data};
};
class FormData {
  constructor(form) { this.entries = form.entries || []; }
  [Symbol.iterator]() { return this.entries[Symbol.iterator](); }
}
const timers = [];
let clock = Date.now();
class MockDate extends Date { static now() { return clock; } }
const context = vm.createContext({document, fetch, FormData, URLSearchParams, console, Date: MockDate,
  setTimeout(callback) { timers.push(callback); }});
vm.runInContext(fs.readFileSync("static/app.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/opportunity.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/opponent.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/prediction.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/grading.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/research.js", "utf8"), context);

async function main() {
  assert.equal(typeof document.getElementById("add-teammate").listeners.click, "function");
  assert.equal(document.getElementById("opportunity-fields").children.length, 7);
  assert.equal(document.getElementById("efficiency-basis").children.length, 6);
  const form = document.getElementById("opportunity-form");
  form.entries = [["projected_minutes", "0"], ["role", "Starter"], ["role_confirmed", "unconfirmed"]];
  await form.listeners.submit({preventDefault() {}});
  const request = requests.find(item => item.url === "/api/opportunity");
  assert.deepEqual(JSON.parse(request.options.body), {
    projected_minutes: "0", role: "Starter", role_confirmed: "unconfirmed",
  });
  assert.equal(document.getElementById("opportunity-message").textContent,
    "Descriptive comparisons only; not a forecast or betting advice.");
  assert.equal(document.getElementById("opportunity-results").children[0].className, "flag");
  assert.equal(document.getElementById("opportunity-provenance").hidden, false);
  assert.equal(document.getElementById("opponent-fields").children.length, 5);
  const opponentForm = document.getElementById("opponent-form");
  opponentForm.entries = [["position", "Guard"], ["scheme_description", "Zone"], ["scheme_confirmed", "unconfirmed"]];
  await opponentForm.listeners.submit({preventDefault() {}});
  const opponentRequest = requests.find(item => item.url === "/api/opponent");
  assert.deepEqual(JSON.parse(opponentRequest.options.body), {
    position: "Guard", scheme_description: "Zone", scheme_confirmed: "unconfirmed",
  });
  assert.equal(document.getElementById("opponent-results").children[3].className, "flag");
  assert.equal(document.getElementById("opponent-provenance").hidden, false);
  const predictionForm = document.getElementById("prediction-form");
  predictionForm.entries = [["statistic", "points"], ["line", "9.5"], ["history_csv", "history"]];
  await predictionForm.listeners.submit({preventDefault() {}});
  const predictionRequest = requests.find(item => item.url === "/api/prediction");
  assert.deepEqual(JSON.parse(predictionRequest.options.body), {statistic: "points", line: "9.5", history_csv: "history"});
  const predictionLines = document.getElementById("prediction-results").children;
  assert.equal(predictionLines[predictionLines.length - 1].className, "flag");
  assert.equal(document.getElementById("prediction-provenance").hidden, false);

  const gradingForm = document.getElementById("grading-form");
  gradingForm.entries = [["side", "over"], ["history_csv", "history"]];
  const pending = gradingForm.listeners.submit({preventDefault() {}});
  const gradeRequest = requests.find(item => item.url === "/api/grading");
  const gradeBody = JSON.parse(gradeRequest.options.body);
  assert.equal(gradeBody.snapshots.prediction.line, "9.5");
  assert.equal(gradeBody.snapshots.opportunity.role, "Starter");
  form.listeners.input();
  resolveGrading({grade: 90, reasons: []});
  await pending;
  assert.equal(document.getElementById("grading-message").textContent, "Research changed; grade again.");
  assert.equal(document.getElementById("grading-results").children.length, 0);

  await document.getElementById("research-events-button").listeners.click();
  assert.equal(document.getElementById("research-event").children.length, 2);
  assert.match(document.getElementById("research-events-message").textContent, /1 upcoming/);
  const researchForm = document.getElementById("research-form");
  researchForm.entries = [["game_id", "10"], ["side", "over"], ["identity_confirmed", "yes"]];
  const waiting = researchForm.listeners.submit({preventDefault() {}});
  const researchRequest = requests.find(item => item.url === "/api/research");
  assert.equal(JSON.parse(researchRequest.options.body).snapshots.prediction.line, "9.5");
  predictionForm.listeners.input();
  resolveResearch({quote: {}});
  await waiting;
  assert.equal(document.getElementById("research-message").textContent, "Research changed; run the assistant again.");
  assert.equal(document.getElementById("research-results").children.length, 0);
  const researchResult = researchForm.listeners.submit({preventDefault() {}});
  resolveResearch({
    quote: {player: "Player A", game: "Away at Home", statistic: "points", side: "over", line: 9.5,
      book: "draftkings", american_odds: -110, game_time: "time", expires_at: "2100-01-01T00:00:00Z",
      sources: [{name: "Provider", url: "https://example.com", reference: "game 1", timestamp_kind: "last updated", updated_at: "time", retrieved_at: "time"}]},
    order: ["data", "environment", "availability", "opportunity", "opponent", "prediction"],
    phases: {
      data: {status: "corroborated", findings: [{polarity: "context", text: "Matching quote."}]},
      environment: {status: "missing", findings: []}, availability: {status: "missing", findings: []},
      opportunity: {status: "missing", findings: []}, opponent: {status: "missing", findings: []},
      prediction: {status: "user-supplied; not independently corroborated", source: "User", updated_at: null,
        findings: [{polarity: "support", text: "Conditional estimate."}]},
    },
    prediction: {selected_model: "historical_mean", projected: 10, line: 9.5,
      holdout: {mae: 1, games: 6, interval_coverage: 0.8, interval_games: 5}, calibration_residuals: 28,
      probabilities: {over: 1, under: 0, push: 0}, interval: {lower: 10, upper: 10}},
    limitations: ["Conditional only."],
  });
  await researchResult;
  assert.match(document.getElementById("research-message").textContent, /Corroborated quote/);
  assert.ok(document.getElementById("research-results").children.some(line => line.children.some(child =>
    child.textContent && child.textContent.includes("Separate model probabilities"))));
  clock = Date.parse("2100-01-01T00:00:00Z") + 1;
  timers.shift()();
  assert.match(document.getElementById("research-message").textContent, /expired/);
  clock = Date.parse("2098-01-01T00:00:00Z");
  const retry = gradingForm.listeners.submit({preventDefault() {}});
  resolveGrading({grade: null, reasons: ["Missing opportunity"]});
  await retry;
  assert.equal(document.getElementById("grading-message").textContent, "Insufficient evidence: no numeric grade.");
  assert.equal(document.getElementById("grading-results").children[0].className, "flag");
  const successful = gradingForm.listeners.submit({preventDefault() {}});
  resolveGrading({
    grade: 60, reasons: [], statistic: "points", line: 9.5,
    graded_at: "2026-01-01T00:00:00Z", expires_at: "2099-01-01T00:00:00Z",
    validation: {selected: "equal", selection_props: 40, selection_wins: 20, selection_groups: 20,
      selection_auc: {equal: 0.8}, holdout_starts_at: "time", holdout_auc: 0.8, equal_holdout_auc: 0.8,
      holdout_auc_lower_95: 0.6, holdout_improvement_lower_95: 0, holdout_props: 40, holdout_wins: 20,
      holdout_groups: 20, bootstrap_replicates: 400, pushes_excluded: 0, validated: true},
    factors: {data_quality: {score: 60, weight: 1, contribution: 60}},
    estimated_probabilities: {over: 0.5, under: 0.4, push: 0.1},
    evidence: {calibration_residuals: 30, minutes_projected: 30, minutes_recent: 30, minutes_baseline: 30,
      blowout_flag: false, spread: 3, spread_limit: 10, matchup_key: "position", matchup_change_pct: 10,
      matchup_threshold: 10, opportunity_basis: "fga", opportunity_projected: 10, opportunity_recent: 10,
      opportunity_baseline: 10, efficiency_flag: false, efficiency_assessment: "Stable", efficiency_change_pct: 0,
      interval_width: 5, uncertainty_tolerance: 10, prediction_holdout_coverage: 0.8,
      prediction_holdout_interval_games: 5, expected_return: 0.05, decimal_odds: 1.9,
      player: "Player A", event: "Event A", side: "over", stats_source: "Provider", stats_updated_at: "time",
      props_source: "Provider", market_source: "Book", market_updated_at: "time",
      data_retrieved_at: {data_stats: "time", data_props: "time"},
      provider_updated_at: {data_stats: null, data_props: null},
      data_filters: {data_stats: {player_id: "1"}, data_props: {game_id: "2"}},
      module_sources: {}, availability_current: [], teammates: [], availability_comparisons: [], prediction_warnings: []},
  });
  await successful;
  assert.match(document.getElementById("grading-message").textContent, /60\.0 \/ 100.*not a win probability/);
  assert.ok(document.getElementById("grading-results").children.some(line =>
    line.children.some(child => child.textContent && child.textContent.includes("Separate model estimates"))));
  clock = Date.parse("2099-01-01T00:00:00Z") + 1;
  timers.shift()();
  assert.match(document.getElementById("grading-message").textContent, /expired/);
  assert.equal(document.getElementById("grading-results").children.length, 0);
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
