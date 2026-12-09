"use strict";

const league = document.getElementById("league");
const dataset = document.getElementById("dataset");
const filters = document.getElementById("filters");
const form = document.getElementById("search-form");
const message = document.getElementById("message");
const status = document.getElementById("status");
const records = document.getElementById("records");
const provenance = document.getElementById("provenance");
const next = document.getElementById("next");
const searchButton = document.getElementById("search-button");
let leagues = [];
let currentQuery = null;
let nextCursor = null;
let busy = false;
const researchSnapshots = {};
let researchRevision = 0;

function updateResearchSnapshot(key, value) {
  if (value === null) delete researchSnapshots[key];
  else researchSnapshots[key] = value;
  researchRevision++;
  const gradeFields = document.getElementById("grading-form").elements;
  if (gradeFields) {
    for (const name of ["identity_confirmed", "active_confirmed", "teammate_effects_confirmed"]) {
      gradeFields[name].value = "";
    }
  }
  document.getElementById("grading-message").textContent = "Research changed; grade again.";
  document.getElementById("grading-results").replaceChildren();
  const assistantFields = document.getElementById("research-form").elements;
  if (assistantFields) assistantFields.identity_confirmed.value = "";
  document.getElementById("research-message").textContent = "Research changed; run the assistant again.";
  document.getElementById("research-results").replaceChildren();
}

function option(value, text) {
  const item = document.createElement("option");
  item.value = value;
  item.textContent = text;
  return item;
}

function updateDatasets() {
  const selected = leagues.find(item => item.id === league.value);
  dataset.replaceChildren();
  for (const [id, info] of Object.entries(selected.datasets)) {
    dataset.append(option(id, info.label));
  }
  updateFilters();
}

function updateFilters() {
  const selected = leagues.find(item => item.id === league.value);
  filters.replaceChildren();
  for (const field of selected.datasets[dataset.value].fields) {
    const label = document.createElement("label");
    label.textContent = field.label + (field.required ? " (required)" : " (optional)");
    const input = document.createElement("input");
    input.name = field.name;
    input.required = field.required;
    input.type = field.name === "date" ? "date" : "text";
    if (field.name === "player_id" || field.name === "game_id") input.inputMode = "numeric";
    label.append(input);
    filters.append(label);
  }
  clearResults();
}

function clearResults() {
  currentQuery = null;
  nextCursor = null;
  records.replaceChildren();
  provenance.hidden = true;
  next.hidden = true;
  message.textContent = "Select filters and get data.";
  status.textContent = "No request yet";
}

function setBusy(value) {
  busy = value;
  searchButton.disabled = value;
  next.disabled = value;
  league.disabled = value;
  dataset.disabled = value;
  for (const input of filters.querySelectorAll("input")) input.disabled = value;
}

function renderRecord(record, retrievedAt) {
  const card = document.createElement("article");
  card.className = "record";
  const heading = document.createElement("h3");
  const subject = record && typeof record === "object" ? record : {};
  const player = subject.player && typeof subject.player === "object" ? subject.player : {};
  const name = player.display_name || player.full_name || player.nickname ||
    [player.first_name, player.last_name].filter(Boolean).join(" ") ||
    subject.display_name || subject.full_name || subject.nickname ||
    [subject.first_name, subject.last_name].filter(Boolean).join(" ");
  heading.textContent = name || (subject.id != null ? `Record ${subject.id}` : "Provider record");
  const source = document.createElement("p");
  source.className = "record-source";
  source.textContent = `Source: BALLDONTLIE · Retrieved: ${retrievedAt} · Source updated: ${subject.updated_at || "not supplied"}`;
  const detail = document.createElement("pre");
  detail.textContent = JSON.stringify(record, null, 2);
  card.append(heading, source, detail);
  records.append(card);
}

async function load(query, append = false) {
  if (busy) return;
  const researchKey = query.get("dataset") === "stats" ? "data_stats" :
    query.get("dataset") === "props" ? "data_props" : null;
  if (researchKey) updateResearchSnapshot(researchKey, null);
  setBusy(true);
  status.textContent = "Loading";
  message.textContent = "Requesting provider data…";
  next.hidden = true;
  if (!append) {
    records.replaceChildren();
    provenance.hidden = true;
  }
  try {
    const response = await fetch(`/api/data?${query}`, {cache: "no-store"});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    const rows = Array.isArray(result.data) ? result.data : [result.data];
    if (researchKey) updateResearchSnapshot(researchKey, {
      source: result.source, source_updated_at: result.source_updated_at,
      retrieved_at: result.retrieved_at, league: result.league, dataset: result.dataset,
      record_count: rows.filter(row => row && typeof row === "object" && Object.keys(row).length).length,
      filters: Object.fromEntries([...query.entries()].filter(([name]) => !["league", "dataset", "cursor"].includes(name))),
    });
    for (const row of rows) renderRecord(row, result.retrieved_at);
    provenance.textContent = `Latest page — source: ${result.source} · Retrieved: ${result.retrieved_at} · Dataset last updated: ${result.source_updated_at || "not supplied by provider"}. Individual records may include their own update timestamps.`;
    provenance.hidden = false;
    message.textContent = rows.length ? `${rows.length} record(s) on this page.` : "No records returned for this request.";
    status.textContent = `${result.league} / ${result.dataset}`;
    nextCursor = result.next_cursor;
    next.hidden = !nextCursor;
  } catch (error) {
    message.textContent = error.message || "Unable to load data.";
    status.textContent = "Request failed";
    next.hidden = !append || !nextCursor;
  } finally {
    setBusy(false);
  }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  if (!form.reportValidity()) return;
  currentQuery = new URLSearchParams({league: league.value, dataset: dataset.value});
  for (const input of filters.querySelectorAll("input")) {
    const value = input.value.trim();
    if (value) currentQuery.set(input.name, value);
  }
  nextCursor = null;
  load(currentQuery);
});

next.addEventListener("click", () => {
  if (!currentQuery || !nextCursor) return;
  const query = new URLSearchParams(currentQuery);
  query.set("cursor", nextCursor);
  load(query, true);
});

league.addEventListener("change", updateDatasets);
dataset.addEventListener("change", updateFilters);

async function initialize() {
  try {
    const response = await fetch("/api/capabilities");
    if (!response.ok) throw new Error(`Could not load league options (${response.status}).`);
    leagues = await response.json();
    for (const item of leagues) league.append(option(item.id, item.name));
    updateDatasets();
  } catch (error) {
    message.textContent = error.message || "Could not load league options.";
    status.textContent = "Error";
    searchButton.disabled = true;
  }
}
initialize();

const environmentForm = document.getElementById("environment-form");
const environmentMessage = document.getElementById("environment-message");
const environmentProvenance = document.getElementById("environment-provenance");
const environmentFactors = document.getElementById("environment-factors");
const environmentButton = document.getElementById("environment-button");

environmentForm.addEventListener("input", () => {
  updateResearchSnapshot("environment", null);
  environmentMessage.textContent = "Inputs changed; run the analysis again.";
  environmentProvenance.hidden = true;
  environmentFactors.replaceChildren();
});

environmentForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!environmentForm.reportValidity()) return;
  const inputs = {};
  for (const [key, value] of new FormData(environmentForm)) {
    if (value.trim()) inputs[key] = value.trim();
  }
  updateResearchSnapshot("environment", null);
  environmentButton.disabled = true;
  for (const input of environmentForm.querySelectorAll("input")) input.disabled = true;
  environmentFactors.replaceChildren();
  environmentProvenance.hidden = true;
  environmentMessage.textContent = "Analyzing supplied inputs…";
  try {
    const response = await fetch("/api/game-environment", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(inputs),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    updateResearchSnapshot("environment", inputs);
    environmentMessage.textContent = "Descriptive context only; not a prediction or betting advice.";
    environmentProvenance.textContent = `Input source (user supplied): ${result.source} · Source last updated: ${result.source_updated_at || "not supplied"} · Analyzed: ${result.analyzed_at}`;
    environmentProvenance.hidden = false;
    for (const factor of result.factors) {
      const card = document.createElement("article");
      card.className = "record";
      const heading = document.createElement("h3");
      heading.textContent = factor.name;
      const assessment = document.createElement("p");
      assessment.className = "record-source";
      assessment.textContent = factor.assessment;
      const explanation = document.createElement("p");
      explanation.textContent = factor.explanation;
      card.append(heading, assessment, explanation);
      environmentFactors.append(card);
    }
  } catch (error) {
    environmentMessage.textContent = error.message || "Unable to analyze inputs.";
  } finally {
    environmentButton.disabled = false;
    for (const input of environmentForm.querySelectorAll("input")) input.disabled = false;
  }
});

const availabilityForm = document.getElementById("availability-form");
const availabilityMessage = document.getElementById("availability-message");
const availabilityProvenance = document.getElementById("availability-provenance");
const availabilityResults = document.getElementById("availability-results");
const currentFields = document.getElementById("availability-current");
const teammateRows = document.getElementById("availability-teammates");
const logRows = document.getElementById("availability-logs");
const savedPlayers = document.getElementById("saved-players");
const loadPlayerButton = document.getElementById("load-player");
const currentLabels = {
  injury: "Injury description",
  status: "Availability / questionable status",
  lineup: "Starting lineup status",
  rotation: "Rotation changes",
  restriction: "Minutes restriction",
};

function makeInput(labelText, name, type = "text") {
  const label = document.createElement("label");
  label.textContent = labelText;
  const input = document.createElement("input");
  input.name = name;
  input.type = type;
  if (type === "number") input.step = "any";
  label.append(input);
  return label;
}

function makeSelect(labelText, name, choices) {
  const label = document.createElement("label");
  label.textContent = labelText;
  const select = document.createElement("select");
  select.name = name;
  for (const [value, title] of choices) select.append(option(value, title));
  label.append(select);
  return label;
}

const confirmationChoices = [["", "Choose confirmation"], ["true", "Confirmed"], ["false", "Unconfirmed"]];
for (const [key, label] of Object.entries(currentLabels)) {
  const row = document.createElement("div");
  row.className = "fields";
  row.append(makeInput(label, key), makeSelect(`${label} confirmation`, `${key}_confirmed`, confirmationChoices));
  currentFields.append(row);
}

function addAvailabilityRow(kind, values = {}) {
  const container = kind === "teammate" ? teammateRows : logRows;
  const row = document.createElement("div");
  row.className = "entry";
  const rowFields = document.createElement("div");
  rowFields.className = "fields";
  if (kind === "teammate") {
    rowFields.append(makeInput("Teammate name / unique ID", "name"),
      makeInput("Current status", "status"),
      makeSelect("Status confirmation", "confirmed", confirmationChoices));
  } else {
    rowFields.append(makeInput("Game ID", "game_id"), makeInput("Teammate name / unique ID", "teammate"),
      makeSelect("Teammate availability", "availability", [
        ["", "Choose availability"], ["available", "Available"], ["unavailable", "Unavailable"], ["unknown", "Unknown"],
      ]),
      makeSelect("Availability confirmation", "availability_confirmed", confirmationChoices),
      makeSelect("Player stats confirmation", "stats_confirmed", confirmationChoices),
      makeInput("Minutes", "minutes", "number"), makeInput("Usage %", "usage", "number"),
      makeInput("Production", "production", "number"));
  }
  for (const input of rowFields.querySelectorAll("input, select")) {
    if (values[input.name] !== undefined && values[input.name] !== null) input.value = String(values[input.name]);
  }
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "secondary";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => {
    row.remove();
    clearAvailability();
  });
  row.append(rowFields, remove);
  container.append(row);
}

function clearAvailability() {
  updateResearchSnapshot("availability", null);
  availabilityMessage.textContent = "Inputs changed; save and analyze again.";
  availabilityProvenance.hidden = true;
  availabilityResults.replaceChildren();
}

function setAvailabilityBusy(busy) {
  for (const element of availabilityForm.querySelectorAll("input, select, button")) element.disabled = busy;
  savedPlayers.disabled = busy;
  loadPlayerButton.disabled = busy;
}

document.getElementById("add-teammate").addEventListener("click", () => {
  addAvailabilityRow("teammate");
  clearAvailability();
});
document.getElementById("add-log").addEventListener("click", () => {
  addAvailabilityRow("log");
  clearAvailability();
});
availabilityForm.addEventListener("input", clearAvailability);
availabilityForm.addEventListener("change", clearAvailability);

function rowValues(row) {
  const values = {};
  for (const input of row.querySelectorAll("input, select")) values[input.name] = input.value.trim();
  return values;
}

function checkedConfirmation(value, label) {
  if (value !== "true" && value !== "false") throw new Error(`Choose confirmation for ${label}.`);
  return value === "true";
}

function collectAvailability() {
  const formValues = new FormData(availabilityForm);
  const data = {
    player: formValues.get("player").trim(), source: formValues.get("source").trim(),
    source_updated_at: formValues.get("source_updated_at").trim(),
    production_label: formValues.get("production_label").trim(), current: {}, teammates: [], logs: [],
  };
  for (const [key, label] of Object.entries(currentLabels)) {
    const value = formValues.get(key).trim();
    const confirmed = formValues.get(`${key}_confirmed`);
    if (value) data.current[key] = {value, confirmed: checkedConfirmation(confirmed, label)};
    else if (confirmed) throw new Error(`Enter ${label} or clear its confirmation.`);
  }
  for (const row of teammateRows.children) {
    const item = rowValues(row);
    item.confirmed = checkedConfirmation(item.confirmed, "teammate status");
    data.teammates.push(item);
  }
  for (const row of logRows.children) {
    const item = rowValues(row);
    item.availability_confirmed = checkedConfirmation(item.availability_confirmed, "historical availability");
    item.stats_confirmed = checkedConfirmation(item.stats_confirmed, "historical stats");
    for (const metric of ["minutes", "usage", "production"]) {
      item[metric] = item[metric] === "" ? null : Number(item[metric]);
      if (item[metric] !== null && !Number.isFinite(item[metric])) throw new Error(`Invalid ${metric}.`);
    }
    data.logs.push(item);
  }
  return data;
}

function availabilityLine(title, value, flagged = false) {
  const row = document.createElement("p");
  const heading = document.createElement("strong");
  heading.textContent = `${title}: `;
  row.append(heading, document.createTextNode(value));
  if (flagged) row.className = "flag";
  availabilityResults.append(row);
}

function renderAvailability(result) {
  availabilityResults.replaceChildren();
  availabilityProvenance.textContent = `Input source (user supplied): ${result.source} · Source last updated: ${result.source_updated_at || "not supplied"} · Analyzed: ${result.analyzed_at}`;
  availabilityProvenance.hidden = false;
  for (const entry of result.current) {
    availabilityLine(entry.name, entry.value === null ? "Unavailable" :
      `${entry.value} — ${entry.confirmed ? "confirmed by user" : "UNCONFIRMED"}`, entry.confirmed === false);
  }
  if (!result.teammates.length) availabilityLine("Teammates", "No current teammate statuses supplied.");
  for (const teammate of result.teammates) {
    availabilityLine(`Teammate ${teammate.name}`, `${teammate.status} — ${teammate.confirmed ? "confirmed by user" : "UNCONFIRMED"}`, !teammate.confirmed);
  }
  for (const row of result.observations) {
    if (!row.availability_confirmed || !row.stats_confirmed || row.availability === "unknown") {
      availabilityLine(`Game ${row.game_id} / ${row.teammate}`,
        `EXCLUDED: ${row.availability === "unknown" ? "availability unknown" : "availability " + (row.availability_confirmed ? "confirmed" : "UNCONFIRMED")}; stats ${row.stats_confirmed ? "confirmed" : "UNCONFIRMED"}.`, true);
    }
  }
  for (const comparison of result.comparisons) {
    availabilityLine(`Historical comparison: ${comparison.teammate}`,
      `${comparison.observations} observation(s); ${comparison.excluded} excluded for unknown or unconfirmed data.`);
    for (const [metric, values] of Object.entries(comparison.metrics)) {
      const label = metric === "production" ? `Production (${result.production_label || "metric not supplied"})` : metric === "usage" ? "Usage (%)" : "Minutes";
      const display = group => group.mean === null ? `unavailable (n=${group.count})` : `${group.mean.toFixed(2)} (n=${group.count})`;
      availabilityLine(label, `Available: ${display(values.available)}; unavailable: ${display(values.unavailable)}; difference (unavailable − available): ${values.difference === null ? "unavailable" : values.difference.toFixed(2)}.`);
    }
  }
  if (!result.comparisons.length) availabilityLine("History", "No teammate observations supplied.");
}

async function refreshSavedPlayers(selected = "") {
  const response = await fetch("/api/availability", {cache: "no-store"});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Could not load saved players.");
  savedPlayers.replaceChildren(option("", "Select a saved player"));
  for (const player of result.players) savedPlayers.append(option(player, player));
  savedPlayers.value = selected;
}

function fillAvailability(data) {
  availabilityForm.reset();
  teammateRows.replaceChildren();
  logRows.replaceChildren();
  for (const key of ["player", "source", "source_updated_at", "production_label"]) {
    availabilityForm.elements[key].value = data[key] || "";
  }
  for (const [key, entry] of Object.entries(data.current || {})) {
    availabilityForm.elements[key].value = entry.value;
    availabilityForm.elements[`${key}_confirmed`].value = String(entry.confirmed);
  }
  for (const entry of data.teammates || []) addAvailabilityRow("teammate", entry);
  for (const entry of data.logs || []) addAvailabilityRow("log", entry);
  clearAvailability();
}

loadPlayerButton.addEventListener("click", async () => {
  if (!savedPlayers.value) {
    availabilityMessage.textContent = "Select a saved player first.";
    return;
  }
  setAvailabilityBusy(true);
  try {
    const response = await fetch(`/api/availability?${new URLSearchParams({player: savedPlayers.value})}`, {cache: "no-store"});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Unable to load player.");
    fillAvailability(result);
    availabilityMessage.textContent = "Saved inputs loaded; save and analyze to view results.";
  } catch (error) {
    availabilityMessage.textContent = error.message || "Unable to load player.";
  } finally {
    setAvailabilityBusy(false);
  }
});

availabilityForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!availabilityForm.reportValidity()) return;
  try {
    updateResearchSnapshot("availability", null);
    const data = collectAvailability();
    setAvailabilityBusy(true);
    availabilityMessage.textContent = "Saving and analyzing…";
    availabilityProvenance.hidden = true;
    availabilityResults.replaceChildren();
    const response = await fetch("/api/availability", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Unable to save analysis.");
    updateResearchSnapshot("availability", data);
    renderAvailability(result);
    availabilityMessage.textContent = "Saved. Comparisons are descriptive, not causal or predictive; sample sizes and missing data matter.";
    try {
      await refreshSavedPlayers(result.player);
    } catch (error) {
      availabilityMessage.textContent += ` Could not refresh saved players: ${error.message}`;
    }
  } catch (error) {
    availabilityMessage.textContent = error.message || "Unable to save analysis.";
  } finally {
    setAvailabilityBusy(false);
  }
});

refreshSavedPlayers().catch(error => {
  availabilityMessage.textContent = error.message || "Unable to load saved players.";
});
