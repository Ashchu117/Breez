import { createPlaceSearch, isPlace, searchPlaces } from "./places.js?v=16";
import { floridaPoly, isInFlorida } from "./geography.js?v=1";
import { startMap } from "./traffic.js?v=13";
import { createFlightHud } from "./flight-hud.js?v=3";
import { createFoodOrder, readFoodMission } from "./food-order.js?v=11";
import { simulateMission } from "./simulation.js?v=4";
import { droneName, normalizeDroneModel } from "./drone-models.js?v=1";
import { findTripPlaces, tripCategoryName } from "./trip-places.js?v=11";
import { formatLocalInput, parseLocalInput, normalizeSchedule, estimateTripTimes, formatFlightDuration } from "./trip-schedule.js?v=2";

const planTypes = {
  trip: { title: "Plan a trip", label: "Where do you want to go?", placeholder: "Enter a destination", summary: "Trip draft" },
  delivery: { title: "Plan a delivery", label: "What would you like to order?", placeholder: "Enter an item", summary: "Delivery draft" },
};
const draftKey = "breez.planDrafts";
const drafts = loadDrafts();
const dialog = document.querySelector("#plan-dialog");
const planInput = document.querySelector("#plan-detail");
const simulateTrip = document.querySelector("#simulate-trip");
const tripProgress = document.querySelector("#trip-simulation-progress");
const scheduleKind = document.querySelector("#trip-schedule-kind");
const scheduleTime = document.querySelector("#trip-schedule-time");
const scheduleFields = document.querySelector("#trip-schedule-fields");
const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const scheduledTimeFormat = new Intl.DateTimeFormat(undefined, {
  month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
});
let tripRequest;
let tripAssistRequest;
let tripIntent;
const tripAssistant = document.querySelector("#trip-assistant");
const tripAssistForm = document.querySelector("#trip-assist-form");
const tripSearchAgain = document.querySelector("#trip-search-again");
const tripAssistMessage = document.querySelector("#trip-assist-message");
const tripAssistStatus = document.querySelector("#trip-assist-status");
const tripAssistSubmit = document.querySelector("#trip-assist-submit");
const tripAssistQuestion = document.querySelector("#trip-assist-question");
const tripAssistPrompt = document.querySelector("#trip-assist-prompt");
const tripAssistChoices = document.querySelector("#trip-assist-choices");
const tripAssistLabel = document.querySelector("#trip-assist-label");
const manualDestination = document.querySelector("#manual-destination");
const tripModeSwitch = document.querySelector("#switch-trip-mode");
const tripAiNavigation = document.querySelector("#trip-ai-navigation");
const tripSearchPanel = document.querySelector("#trip-search");
const tripPlanActions = document.querySelector("#trip-plan-actions");
const draftSection = document.querySelector("#drafts");
const draftList = document.querySelector("#draft-list");
const draftStatus = document.querySelector("#draft-status");
let draftRequest;
let activeDraftId;
let activeDroneModel = "basic";
let selectedPlan;
let selectedDestination;
let startingPoint = null;
const tripSearch = createPlaceSearch({
  input: planInput,
  list: document.querySelector("#destination-results"),
  status: document.querySelector("#destination-status"),
  getOrigin: () => startingPoint,
  standaloneResults: () => !tripAssistant.hidden,
  focusAfterSelect: () => tripAssistant.hidden ? planInput : simulateTrip,
  onSelect: (place) => {
    selectedDestination = place;
    if (!tripAssistant.hidden) tripAssistStatus.textContent = "Selected: " + place.name;
    resetTripSimulation();
  },
  onType: () => {
    selectedDestination = null;
    resetTripSimulation();
  },
});

function loadDrafts() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(draftKey) ?? "{}");
    const entries = Array.isArray(saved) ? saved : Object.keys(planTypes).map((type) =>
      ({ id: type, type, value: saved?.[type] }));
    return new Map(entries.flatMap((entry) => {
      const { id, type, value } = entry ?? {};
      if (typeof id !== "string" || !Object.hasOwn(planTypes, type)) return [];
      const detail = typeof value === "string" ? value : value?.detail;
      if (typeof detail !== "string" || !detail.trim() || detail.length > 240) return [];
      const mission = type === "delivery" ? readFoodMission(value?.mission) : null;
      const place = isPlace(value?.place) ? value.place : null;
      const route = value?.preview;
      let preview = null;
      if (["direct", "detour"].includes(route?.candidate)) {
        if (type === "delivery" && mission) preview = { candidate: route.candidate };
        else if (type === "trip" && place) {
          const origin = isPlace(route.origin) && route.origin.kind !== "device" ? route.origin : null;
          preview = { candidate: route.candidate, origin };
        }
      }
      const schedule = type === "trip" ? normalizeSchedule(value?.schedule) : null;
      const droneModel = normalizeDroneModel(mission?.droneModel ?? value?.droneModel);
      return [[id, { type, detail, place, mission, preview, schedule, droneModel }]];
    }));
  } catch {
    return new Map();
  }
}

function persistDrafts() {
  try {
    const saved = Array.from(drafts, ([id, { type, ...value }]) => {
      if (value.mission?.destination?.kind === "device") {
        value.mission = { ...value.mission, destination: null };
      }
      return { id, type, value };
    });
    sessionStorage.setItem(draftKey, JSON.stringify(saved));
  } catch {
    // Drafts remain available until the page closes if tab storage is disabled.
  }
}

function saveDraft(type, value) {
  activeDraftId ??= crypto.getRandomValues(new Uint32Array(4)).join("-");
  drafts.set(activeDraftId, { ...value, type, droneModel: value.mission?.droneModel ?? activeDroneModel });
  persistDrafts();
  renderDrafts();
}

function sameLocation(first, second) {
  return first && second && first.lat === second.lat && first.lon === second.lon;
}

function openPlan(type, place, useAI = false, schedule) {
  if (type === "delivery") {
    foodOrder.open(startingPoint, drafts.get(activeDraftId)?.mission, useAI, activeDroneModel);
    return;
  }
  selectedPlan = type;
  const plan = planTypes[type];
  document.querySelector("#dialog-title").textContent = plan.title;
  document.querySelector("#detail-label").textContent = plan.label;
  planInput.placeholder = plan.placeholder;
  const draft = drafts.get(activeDraftId);
  selectedDestination = place ?? draft?.place ?? null;
  planInput.value = place?.name ?? draft?.detail ?? "";
  planInput.setCustomValidity("");
  setTripSchedule(schedule === undefined ? draft?.schedule : schedule);
  setTripMode(useAI);
  document.querySelector("#distance-note").textContent = startingPoint
    ? "Distances are straight-line estimates." : "Set a starting point to see distances.";
  document.querySelector("#destination-status").textContent = selectedDestination?.address ?? "";
  dialog.showModal();
  (useAI ? selectedDestination ? simulateTrip : tripAssistMessage : planInput).focus();
}

function setTripMode(useAI) {
  cancelTripAssist();
  tripSearch.reset();
  tripIntent = null;
  tripAssistForm.reset();
  showTripQuestion();
  tripAssistStatus.textContent = useAI && selectedDestination ? "Selected: " + selectedDestination.name : "";
  showTripPrompt(!selectedDestination);
  tripAssistant.hidden = !useAI;
  manualDestination.hidden = useAI;
  planInput.disabled = useAI;
  tripAiNavigation.hidden = !useAI;
  tripModeSwitch.hidden = useAI;
  if (selectedDestination) {
    document.querySelector("#destination-status").textContent = selectedDestination.name + " · " + selectedDestination.address;
  }
  resetTripSimulation();
}

tripModeSwitch.addEventListener("click", () => {
  setTripMode(true);
  (selectedDestination ? simulateTrip : tripAssistMessage).focus();
});
document.querySelector("#trip-manual").addEventListener("click", () => {
  setTripMode(false);
  planInput.focus();
});
document.querySelector("#trip-back").addEventListener("click", () => {
  dialog.close();
  openPlanningModes("trip", true);
});

function planButton(type) {
  return document.querySelector(`[data-plan="${type}"]`);
}

function renderDrafts() {
  draftSection.hidden = drafts.size === 0;
  draftList.replaceChildren();
  for (const [id, draft] of drafts) {
    const { type } = draft;
    const row = document.createElement("li");
    row.className = "draft";
    const description = document.createElement("span");
    description.textContent = `${planTypes[type].summary}: ${draft.detail}`;
    const descriptionDetail = draft.mission
      ? draft.mission.origin.address + " · " + draft.mission.items.map((item) => `${item.quantity} × ${item.name}`).join(", ")
      : draft.place?.address;
    const details = document.createElement("small");
    details.textContent = [descriptionDetail, droneName(draft.droneModel)].filter(Boolean).join(" · ");
    description.append(details);
    const edit = document.createElement("button");
    edit.type = "button";
    edit.textContent = draft.preview ? "Open" : "Edit";
    edit.setAttribute("aria-label", `${edit.textContent} ${planTypes[type].summary.toLowerCase()}`);
    edit.addEventListener("click", () => {
      cancelDraftRestore();
      activeDraftId = id;
      activeDroneModel = draft.droneModel;
      if (draft.preview) {
        const point = type === "trip" ? draft.preview.origin : draft.mission.destination;
        if (point) restoreRouteDraft(type, draft, point);
        else askForLocation(type, draft);
        return;
      }
      if (draft.mission?.destination) foodOrder.open(draft.mission.destination, draft.mission);
      else if (startingPoint) {
        updateMap(startingPoint);
        openPlan(type);
      } else askForLocation(type);
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove ${planTypes[type].summary.toLowerCase()}`);
    remove.addEventListener("click", () => {
      cancelDraftRestore();
      drafts.delete(id);
      if (activeDraftId === id) activeDraftId = undefined;
      persistDrafts();
      renderDrafts();
      planButton(type).focus();
    });
    const actions = document.createElement("div");
    actions.className = "draft-actions";
    actions.append(edit, remove);
    row.append(description, actions);
    draftList.append(row);
  }
}

const planningModeDialog = document.querySelector("#planning-mode-dialog");
let planToStart;
let reuseStartingPoint;

function openPlanningModes(type, resume = false) {
  cancelDraftRestore();
  if (!resume) activeDroneModel = normalizeDroneModel(document.querySelector('input[name="drone"]:checked')?.value);
  planToStart = type;
  reuseStartingPoint = resume;
  const delivery = type === "delivery";
  document.querySelector("#planning-mode-title").textContent = delivery ? "Order food" : "Plan a trip";
  document.querySelector("#planning-ai-description").textContent = delivery
    ? "Describe what you’d like" : "Describe your destination";
  document.querySelector("#planning-manual-description").textContent = delivery
    ? "Browse restaurants and menus" : "Search by place or address";
  planningModeDialog.showModal();
}

for (const button of document.querySelectorAll("[data-plan]")) {
  button.addEventListener("click", () => {
    openPlanningModes(button.dataset.plan);
  });
}

document.querySelector("#close-planning-mode").addEventListener("click", () => planningModeDialog.close());
for (const [id, useAI] of [["choose-ai-plan", true], ["choose-manual-plan", false]]) {
  document.getElementById(id).addEventListener("click", () => {
    planningModeDialog.close();
    if (reuseStartingPoint && startingPoint) openPlan(planToStart, undefined, useAI);
    else {
      activeDraftId = undefined;
      askForLocation(planToStart, null, useAI);
    }
  });
}

document.querySelector("#close-dialog").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => {
  cancelTripAssist();
  tripSearch.reset();
  resetTripSimulation();
});

function updateScheduleFields() {
  scheduleFields.hidden = !scheduleKind.value;
  scheduleTime.disabled = scheduleFields.hidden;
  scheduleTime.required = !scheduleFields.hidden;
  scheduleTime.setCustomValidity("");
  document.querySelector("#trip-schedule-label").textContent = scheduleKind.value === "dropoff"
    ? "Drop-off date and time" : "Pickup date and time";
}

function setTripSchedule(schedule) {
  scheduleKind.value = schedule?.kind ?? "";
  scheduleTime.value = schedule ? formatLocalInput(schedule.timestamp) : "";
  updateScheduleFields();
}

function readTripSchedule() {
  if (!scheduleKind.value) return null;
  const timestamp = parseLocalInput(scheduleTime.value);
  const valid = timestamp !== null && timestamp > Date.now();
  scheduleTime.setCustomValidity(valid ? "" : "Choose a future date and time for your trip.");
  return valid ? { kind: scheduleKind.value, timestamp } : undefined;
}

document.querySelector("#trip-time-zone").textContent = "Times are in your device time zone (" + timeZone + ").";
scheduleKind.addEventListener("change", () => {
  updateScheduleFields();
  resetTripSimulation();
});
scheduleTime.addEventListener("input", () => {
  scheduleTime.setCustomValidity("");
  resetTripSimulation();
});

function resetTripSimulation() {
  tripRequest?.abort();
  tripRequest = undefined;
  const awaitingAiSelection = !tripAssistant.hidden && !selectedDestination;
  tripSearchPanel.hidden = awaitingAiSelection;
  tripPlanActions.hidden = awaitingAiSelection;
  simulateTrip.disabled = !startingPoint || !selectedDestination;
  tripProgress.textContent = simulateTrip.disabled ? "Choose a destination suggestion to simulate a route." : "";
}

simulateTrip.addEventListener("click", async () => {
  if (simulateTrip.disabled || !startingPoint || !selectedDestination) return;
  const schedule = readTripSchedule();
  if (schedule === undefined) {
    scheduleTime.reportValidity();
    return;
  }
  const mission = {
    mode: "trip", origin: startingPoint, destination: selectedDestination,
    useAI: !tripAssistant.hidden, schedule, droneModel: activeDroneModel,
  };
  const controller = new AbortController();
  tripRequest = controller;
  simulateTrip.disabled = true;
  tripProgress.textContent = "Simulating trip route…";
  try {
    const result = await simulateMission(mission, controller.signal);
    if (controller.signal.aborted || !dialog.open) return;
    dialog.close();
    showRoute(mission, result);
  } catch (error) {
    if (!controller.signal.aborted) tripProgress.textContent = error.message;
  } finally {
    if (tripRequest === controller) {
      tripRequest = undefined;
      simulateTrip.disabled = false;
    }
  }
});
function cancelTripAssist() {
  tripAssistRequest?.abort();
  tripAssistRequest = undefined;
  tripAssistSubmit.disabled = false;
}

function showTripPrompt(visible) {
  tripAssistForm.hidden = !visible;
  tripSearchAgain.hidden = visible;
}

tripSearchAgain.addEventListener("click", () => {
  selectedDestination = null;
  planInput.value = "";
  setTripMode(true);
  tripAssistMessage.focus();
});

function showTripQuestion(intent) {
  const question = intent?.follow_up;
  tripAssistQuestion.hidden = !question;
  tripAssistPrompt.textContent = question || "";
  tripAssistLabel.textContent = question ? "Your answer" : "Where would you like to go?";
  tripAssistMessage.placeholder = question ? "Type your own answer" : "I’d like to visit Cocoa Beach";
  tripAssistSubmit.textContent = question ? "Send answer" : "Find destination";
  tripAssistChoices.replaceChildren();
  if (!question) return;
  const replies = new Set(intent.reply_options ?? []);
  if ((intent.destination || intent.category) && /\b(city|area|location|where)\b/i.test(question)) {
    replies.add("Closest to me");
  }
  for (const reply of replies) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "text-button";
    button.textContent = reply;
    button.addEventListener("click", () => submitTripAssist(reply));
    tripAssistChoices.append(button);
  }
}

tripAssistForm.addEventListener("submit", (event) => {
  event.preventDefault();
  submitTripAssist(tripAssistMessage.value.trim());
});

async function submitTripAssist(message) {
  if (!message || tripAssistRequest) return;
  const controller = new AbortController();
  tripAssistRequest = controller;
  tripAssistSubmit.disabled = true;
  tripAssistStatus.textContent = "Reading your trip request…";
  try {
    const response = await fetch("/api/trip-assist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, previous: tripIntent, local_now: formatLocalInput(Date.now()) }),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(22000)]),
    });
    if (!response.ok) throw new Error("AI trip planning unavailable");
    const intent = await response.json();
    if (controller.signal.aborted || !dialog.open) return;
    tripIntent = intent;
    const requestedSchedule = normalizeSchedule({
      kind: intent.schedule?.kind, timestamp: parseLocalInput(intent.schedule?.local_time),
    });
    if (requestedSchedule) setTripSchedule(requestedSchedule);
    else if (/\b(?:as soon as possible|asap|right now)\b/i.test(message)) setTripSchedule(null);
    selectedDestination = null;
    planInput.value = "";
    tripSearch.reset();
    resetTripSimulation();
    const { destination, category, city, follow_up: followUp } = intent;
    if (followUp || (!destination && !category)) {
      showTripQuestion(followUp ? intent : { follow_up: "Which Florida city, address, or landmark should we use?" });
      tripAssistStatus.textContent = "";
      tripAssistMessage.value = "";
      (tripAssistChoices.firstElementChild || tripAssistMessage).focus();
      return;
    }

    showTripQuestion();
    showTripPrompt(false);
    tripSearchAgain.hidden = true;
    tripAssistMessage.value = "";
    const target = category
      ? tripCategoryName(category).toLowerCase() + (city ? " in " + city : " near your starting area")
      : destination;
    tripAssistStatus.textContent = "Looking for " + target + "…";
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(21000)]);
    let places;
    try {
      places = category ? await findTripPlaces(category, city, destination, startingPoint, signal) :
        (await searchPlaces(city ? destination + " in " + city : destination, signal, startingPoint)).places.filter(place => place.kind !== "completion");
    } catch {
      if (!controller.signal.aborted) {
        tripSearchAgain.hidden = false;
        tripAssistStatus.textContent =
          "I couldn’t look up " + target + " right now. Try again or switch to manual search.";
        tripSearchAgain.focus();
      }
      return;
    }
    if (controller.signal.aborted || !dialog.open) return;
    tripSearchAgain.hidden = false;
    tripSearch.setSuggestions(places);
    tripSearchPanel.hidden = places.length === 0;
    tripAssistStatus.textContent = places.length
      ? "Choose a destination below." + (category ? " Results use relevance and distance." : "")
      : "I didn’t find a mapped match for " + target
        + ". Try a specific place name, a nearby city, or manual search.";
    (document.querySelector("#destination-results li") || tripSearchAgain).focus();
  } catch {
    if (!controller.signal.aborted) tripAssistStatus.textContent = "AI trip planning is unavailable. Try again or switch to manual search.";
  } finally {
    if (tripAssistRequest === controller) cancelTripAssist();
  }
}

planInput.addEventListener("input", () => {
  if (tripAssistRequest) {
    cancelTripAssist();
    tripAssistStatus.textContent = "";
  }
  planInput.setCustomValidity("");
});

document.querySelector("#plan-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const detail = planInput.value.trim();
  if (!detail) {
    planInput.setCustomValidity("Fill in this field to save a draft.");
    planInput.reportValidity();
    return;
  }
  const previous = drafts.get(activeDraftId);
  const preview = sameLocation(previous?.place, selectedDestination) &&
    (sameLocation(previous.preview?.origin, startingPoint) || startingPoint?.kind === "device" && previous.preview?.origin === null)
    ? previous.preview : null;
  const schedule = readTripSchedule();
  if (schedule === undefined) {
    scheduleTime.reportValidity();
    return;
  }
  const draft = { detail, place: selectedDestination, preview, schedule };
  saveDraft(selectedPlan, draft);
  dialog.close();
  planButton(selectedPlan).focus();
});

renderDrafts();

const locationDialog = document.querySelector("#location-dialog");
const coverageDialog = document.querySelector("#coverage-dialog");
const originInput = document.querySelector("#origin-search");
const locationNote = document.querySelector("#location-note");
const locationPermission = document.querySelector("#location-permission");
const locationButton = document.querySelector("#change-origin");
const useLocation = document.querySelector("#use-location");
const canLocate = window.isSecureContext && Boolean(navigator.geolocation);
const updateMap = startMap();
const routeSummary = document.querySelector("#route-summary");
const home = document.querySelector(".home");
const routeFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const findDetour = document.querySelector("#find-detour");
const detourStatus = document.querySelector("#detour-status");
const routeChoice = document.querySelector("#route-choice");
const routeChoiceLabel = document.querySelector("#route-choice-label");
const briefingButton = document.querySelector("#request-briefing");
const briefingHint = document.querySelector("#briefing-hint");
const briefingText = document.querySelector("#briefing-text");
const approveRoute = document.querySelector("#approve-route");
const holdRoute = document.querySelector("#hold-route");
const reviewStatus = document.querySelector("#review-status");
const saveRouteDraft = document.querySelector("#save-route-draft");
const saveRouteStatus = document.querySelector("#save-route-status");
const reviews = new Map();
const briefings = new Map();
const attemptedBriefings = new WeakSet();
let selectedRoute;
let briefingRequest;
let routeMission;
let routePreviewedAt;
let directRoute;
let alternateRoute;
let levelDetour;
let levelBlocked = false;
let detourRequest;
let contextRequest;
let noticeOverlap = false;
let forecastReady = false;
const weatherClock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const playback = createFlightHud(frame => updateMap.setFlightFrame?.(frame), () => {
  if (selectedRoute) renderReview();
});

async function renderRouteContext(mission, result) {
  contextRequest?.abort();
  const controller = new AbortController();
  contextRequest = controller;
  const text = document.querySelector("#route-aircraft-review");
  const weatherText = document.querySelector("#route-weather-review");
  const weatherList = document.querySelector("#route-weather-samples");
  const weatherDetails = document.querySelector("#route-weather-detail");
  const altitudeText = document.querySelector("#route-altitude-review");
  const laneList = document.querySelector("#route-lanes");
  const profile = document.querySelector("#route-altitude-profile");
  const noticesText = document.querySelector("#route-notices-review");
  const noticesList = document.querySelector("#route-notices-list");
  noticeOverlap = false;
  levelBlocked = false;
  forecastReady = false;
  text.textContent = "Checking regional aircraft observations…";
  weatherText.textContent = "Checking the forecast along the route…";
  weatherList.replaceChildren();
  weatherDetails.textContent = "";
  document.querySelector("#route-drone-path-key").hidden = true;
  altitudeText.textContent = "Checking flight levels, simulated drones, and listed obstacles…";
  laneList.replaceChildren();
  profile.replaceChildren();
  noticesText.textContent = "Checking published FAA temporary restrictions…";
  noticesList.replaceChildren();
  const { pickup, dropoff } = estimateTripTimes(mission.schedule, result.eta_minutes, routePreviewedAt);
  const iso = (value) => value === null ? null : new Date(value).toISOString();
  try {
    const response = await fetch("/api/route-context", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        points: result.points, pickup: iso(pickup), dropoff: iso(dropoff),
        drone_model: mission.droneModel,
        find_level_detour: !levelDetour && result.eta_minutes !== null,
        arrive_by: mission.schedule?.kind === "dropoff",
      }),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(25_000)]),
    });
    if (!response.ok) throw new Error("Route checks unavailable");
    const { aircraft, simulated, weather, altitude, notices, level_detour: substitute } = await response.json();
    if (controller.signal.aborted) return;
    const coverage = aircraft.fresh_sectors + "/" + aircraft.total_sectors + " fresh Florida sectors.";
    const freshness = aircraft.observed_at
      ? " Oldest available snapshot: " + scheduledTimeFormat.format(aircraft.observed_at) + "." : "";
    const status = {
      future_snapshot_only: "Current observations cannot screen a future trip.",
      stale: "Real aircraft reports are out of date.",
      unavailable: "Fresh reports for real aircraft are unavailable here.",
      partial: "Real aircraft reports cover part of this route.",
      complete: "Real aircraft reports cover the sampled route.",
    }[aircraft.status];
    const contacts = aircraft.contact_count === undefined ? "" :
      " " + aircraft.contact_count + " observed aircraft within " + aircraft.corridor_nm + " NM of the path.";
    const closest = aircraft.contacts[0];
    const proximity = closest ? " Nearest observation: " + closest.distance_nm + " NM from the path" +
      (closest.altitude_ft === null ? "." : " at a reported barometric altitude of " + closest.altitude_ft + " ft.") : "";
    text.textContent = simulated.nearby + " simulated drones within about a mile of this path now. " +
      status + contacts + proximity + " " + coverage + freshness;
    updateMap.setDronePaths?.(result, simulated.overlap_paths);
    document.querySelector("#route-drone-path-key").hidden = !simulated.overlap_paths.length;
    forecastReady = weather.status !== "unavailable";
    renderWeather(weather, weatherText, weatherList, weatherDetails);
    renderAltitude(altitude, altitudeText, laneList, profile);
    renderNotices(notices, noticesText, noticesList);
    noticeOverlap = notices.matches.some(match => match.applicability === "window_overlap");
    levelBlocked = altitude.selected_agl_ft === null;
    playback.setContext({ weather, altitude, simulated });
    if (substitute) {
      levelDetour = substitute;
      selectDetour(substitute);
      detourStatus.textContent = "Breez found a detour with a tested flight level because the previous route had none.";
    } else if (levelBlocked && result.eta_minutes !== null && !levelDetour) {
      detourStatus.textContent = "No detour with a tested flight level was found for this route.";
    }
  } catch {
    if (!controller.signal.aborted) {
      levelBlocked = true;
      text.textContent = "Aircraft review unavailable.";
      weatherText.textContent = "Route forecast unavailable.";
      altitudeText.textContent = "Altitude profile unavailable.";
      noticesText.textContent = "FAA temporary restriction feed unavailable.";
    }
  } finally {
    if (contextRequest === controller) {
      contextRequest = undefined;
      if (selectedRoute === result) {
        briefingButton.disabled = Boolean(briefingRequest);
        renderReview();
      }
    }
  }
}

function readableAltitude(value) {
  return value.replace(/-?\d+\s+UNLTD\b|\bUNLTD\b/g, "No upper limit")
    .replace(/\s*(?:FT|')\s*(AGL|SFC)\b/i, " ft above ground")
    .replace(/\s*FT\s*MSL\b/i, " ft above sea level")
    .replace(/(\d+)\s+FL STD\b/i, (_, level) => "flight level " + level + " (standard pressure)");
}

function renderNotices(notices, status, list) {
  if (!notices.observed_at) {
    status.textContent = "FAA temporary restriction feed unavailable.";
    return;
  }
  const checked = scheduledTimeFormat.format(new Date(notices.observed_at));
  status.textContent = notices.matches.length + " mapped notices intersect the path · checked " + checked + "." +
    (notices.status === "partial" ? " Coverage or timing is incomplete." : "");
  for (const notice of notices.matches) {
    const item = document.createElement("li");
    const label = {
      window_overlap: "Published window overlaps this trip",
      outside_window: "Outside the planned window",
      time_unverified: "Published timing needs review",
    }[notice.applicability];
    const period = [notice.effective, notice.expires].filter(Boolean)
      .map(time => scheduledTimeFormat.format(new Date(time))).join(" – ");
    item.textContent = notice.id + " · " + notice.title + " · " + label + (period ? " · " + period : "");
    list.append(item);
  }
}

function renderAltitude(altitude, status, list, profile) {
  const { selected_agl_ft: lane, obstacle_date: date, listed_buildings: buildings } = altitude;
  const obstacle = { balloon: "balloon", tower: "tower", bldg: "building" }[altitude.highest_obstacle_type] ?? "obstacle";
  const reasons = {
    published_airspace: "The route crosses a published FAA area.",
    no_flight_window: "This route has no flight time to check against simulated traffic.",
    obstacle_data_unavailable: "Breez couldn’t check listed obstacles for this route.",
    obstacle_above_tested_levels: "A listed " + obstacle + " near the path reaches " + altitude.highest_obstacle_ft +
      " ft above ground. With the " + altitude.obstacle_buffer_ft + " ft buffer, all tested levels are too low.",
    tested_levels_in_use: "Every tested level has a listed obstacle or a timed encounter with a simulated drone.",
  };
  status.textContent = (lane === null ? reasons[altitude.level_reason] ?? "No tested flight level fits this path." :
    "Selected flight level: " + lane + " ft above ground.") +
    (date ? " FAA obstacle file " + date + " · " + buildings + " listed buildings near the path." : " FAA obstacle data unavailable.");
  for (const entry of altitude.lanes) {
    const item = document.createElement("li");
    const drones = entry.drone_encounters === null ? "drone timing unavailable" :
      entry.drone_encounters ? "simulated drone traffic" : "";
    const obstacles = entry.listed_obstacles === null ? "obstacle data unavailable" :
      entry.listed_obstacles ? entry.listed_obstacles + " listed obstacles" : "";
    const zones = entry.published_airspace;
    const vertical = zones.length ? " · " + zones.map(zone =>
      zone.name + " (" + readableAltitude(zone.lower) + "–" + readableAltitude(zone.upper) + ", " + {
        possible_overlap: "possible vertical overlap",
        outside_sampled_band: "outside sampled altitude band",
        unknown: "vertical relationship unknown",
      }[zone.result] + ")").join(", ") : "";
    item.textContent = [entry.agl_ft + " ft above ground", drones, obstacles].filter(Boolean).join(" · ") + vertical;
    list.append(item);
  }
  for (const sample of altitude.terrain) {
    const row = profile.insertRow();
    row.insertCell().textContent = Math.round(sample.fraction * 100) + "%";
    row.insertCell().textContent = sample.ground_ft === null ? "Unknown" : Math.round(sample.ground_ft) + " ft";
    row.insertCell().textContent = sample.estimated_msl_ft === null ? "—" : sample.estimated_msl_ft + " ft";
  }
}

function renderWeather(weather, status, list, details) {
  const conditions = {
    clear: ["☀", "Clear"], cloudy: ["☁", "Cloudy"], dry: ["◌", "Mostly dry"],
    rain: ["☂", "Rain possible"], thunder: ["ϟ", "Storms possible"],
    low_visibility: ["≋", "Low visibility"], unknown: ["—", "Unknown"],
  };
  status.textContent = weather.overview;
  if (weather.status === "unavailable") return;
  for (const sample of weather.samples) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const time = weatherClock.format(new Date(sample.at));
    const [glyph, condition] = conditions[sample.condition] ?? conditions.unknown;
    const icon = document.createElement("span");
    icon.className = "weather-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = glyph;
    const text = document.createElement("span");
    text.textContent = condition;
    const label = document.createElement("small");
    label.textContent = (sample.fraction === 0 ? "Start · " : sample.fraction === 1 ? "End · " : "") + time;
    button.append(label, icon, text);
    button.setAttribute("aria-pressed", "false");
    const metric = (value, suffix) => Number.isFinite(value) ? value + suffix : "unknown";
    button.addEventListener("click", () => {
      list.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-pressed", "true");
      details.textContent = "Wind " + metric(sample.wind_mph, " mph") +
        (Number.isFinite(sample.gust_mph) ? ", gusts " + sample.gust_mph + " mph" : "") +
        " · Visibility " + metric(sample.visibility_mi, " mi") + " · Rain chance " +
        metric(sample.precipitation_pct, "%") + " · Thunderstorm chance " + metric(sample.thunder_pct, "%");
    });
    item.append(button);
    list.append(item);
  }
}

function cancelDraftRestore() {
  draftRequest?.abort();
  draftRequest = undefined;
  draftStatus.textContent = "";
}

async function restoreRouteDraft(type, draft, point) {
  if (draftRequest) return;
  const controller = new AbortController();
  draftRequest = controller;
  draftStatus.textContent = "Checking your saved route…";
  const mission = type === "trip"
    ? { mode: "trip", origin: point, destination: draft.place, schedule: draft.schedule, droneModel: draft.droneModel }
    : { ...draft.mission, destination: point };
  try {
    const result = await simulateMission(mission, controller.signal);
    let detour;
    let notice;
    if (draft.preview.candidate === "detour") {
      if (result.status === "blocked") {
        detour = await simulateMission(mission, controller.signal, { detour: true });
        if (!detour) notice = "The saved detour is unavailable in the current check. The direct route is shown for review.";
      }
    }
    if (controller.signal.aborted) return;
    startingPoint = point;
    locationButton.textContent = point.name;
    showRoute(mission, result, { detour, notice });
  } catch {
    if (!controller.signal.aborted) draftStatus.textContent = "Couldn’t reopen the route. Your draft is still saved. Try again.";
  } finally {
    if (draftRequest === controller) draftRequest = undefined;
  }
}

function showRoute(mission, result, { detour, notice = "" } = {}) {
  cancelDraftRestore();
  detourRequest?.abort();
  detourRequest = undefined;
  routeMission = mission;
  activeDroneModel = mission.droneModel;
  routePreviewedAt = Date.now();
  reviews.clear();
  briefings.clear();
  directRoute = result;
  alternateRoute = undefined;
  levelDetour = undefined;
  findDetour.hidden = result.status !== "blocked";
  findDetour.disabled = false;
  detourStatus.textContent = notice;
  routeChoiceLabel.hidden = true;
  routeChoice.value = "direct";
  saveRouteDraft.textContent = mission.mode === "trip" ? "Save trip draft" : "Save order draft";
  if (detour) selectDetour(detour);
  else renderRoute(mission, result);
  routeSummary.scrollTop = 0;
  if (window.matchMedia("(max-width: 760px)").matches) {
    document.querySelector("#traffic-map canvas")?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "instant" });
  } else document.querySelector("#route-title").focus();
}

function renderRoute(mission, result) {
  playback.prepare(result);
  const trip = mission.mode === "trip";
  const labels = trip ? ["Start", "Destination"] : ["Pickup", "Drop-off"];
  const blocked = result.status === "blocked";
  home.dataset.routeView = "";
  locationButton.hidden = true;
  routeSummary.hidden = false;
  routeSummary.dataset.status = result.status;
  document.querySelector("#route-title").textContent = trip ? "Trip simulation" : "Delivery simulation";
  document.querySelector("#back-to-order").textContent = trip ? "← Back to trip" : "← Back to order";
  document.querySelector("#route-origin-label").textContent = labels[0];
  document.querySelector("#route-destination-label").textContent = labels[1];
  document.querySelector("#route-status").textContent = blocked
    ? "FAA airspace overlap — review required" : "No overlap with listed FAA areas";
  document.querySelector("#route-pickup").textContent = [mission.origin.name, mission.origin.address].filter(Boolean).join(" · ");
  document.querySelector("#route-dropoff").textContent = mission.destination.name;
  document.querySelector("#route-distance").textContent = routeFormat.format(result.distance_miles) + " mi";
  document.querySelector("#route-eta-row").hidden = result.eta_minutes === null;
  document.querySelector("#route-eta").textContent = result.eta_minutes === null
    ? "" : formatFlightDuration(result.eta_minutes);
  document.querySelector("#route-assumptions").textContent = result.eta_minutes === null
    ? "Flight time is unavailable for this blocked candidate."
    : droneName(mission.droneModel) + " at " + routeFormat.format(result.assumed_speed_mph) +
      " mph. Excludes takeoff and landing." + (trip ? "" : " Loading time is excluded.");
  renderTripSchedule(mission, result);
  const finding = document.querySelector("#route-finding");
  const zoneNames = result.restrictions.filter((zone) => result.findings.some((item) => item.zone_id === zone.id))
    .map((zone) => zone.name + ([zone.lower, zone.upper].some(Boolean) ?
      " (" + [zone.lower, zone.upper].filter(Boolean).map(readableAltitude).join("–") + ")" : ""));
  const snapshot = new Date(result.airspace_retrieved_at);
  document.querySelector("#route-source-date").textContent = Number.isNaN(snapshot.getTime()) ? "" :
    " · Retrieved " + new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeZone: "UTC"}).format(snapshot) + " UTC";
  finding.hidden = !zoneNames.length;
  finding.textContent = zoneNames.length ? "The dashed segment crosses published airspace for " + zoneNames.join(", ") + "." : "";
  document.querySelector("#route-line-label").textContent = blocked ? "Segment for review" :
    result === alternateRoute ? "Selected detour" : "Candidate route";
  document.querySelector("#route-zone-key").hidden = false;
  updateMap(mission.origin, mission.destination, result, labels);
  briefingRequest?.abort();
  briefingRequest = undefined;
  selectedRoute = result;
  renderRouteContext(mission, result);
  saveRouteStatus.textContent = "";
  briefingText.textContent = briefings.get(result) ?? "";
  briefingButton.hidden = briefings.has(result);
  briefingButton.disabled = Boolean(contextRequest);
  briefingHint.hidden = attemptedBriefings.has(result);
  renderReview();
}

function renderTripSchedule(mission, result) {
  const panel = document.querySelector("#route-trip-schedule");
  panel.hidden = mission.mode !== "trip";
  if (panel.hidden) return;
  const { schedule } = mission;
  const { pickup, dropoff } = estimateTripTimes(schedule, result.eta_minutes, routePreviewedAt);
  const byDropoff = schedule?.kind === "dropoff";
  document.querySelector("#route-pickup-time-label").textContent = schedule?.kind === "pickup"
    ? "Scheduled pickup" : "Estimated pickup";
  document.querySelector("#route-pickup-time").textContent = pickup === null
    ? schedule ? "Unavailable" : "As soon as possible"
    : scheduledTimeFormat.format(pickup);
  document.querySelector("#route-dropoff-time-label").textContent = byDropoff ? "Drop-off target" : "Estimated drop-off";
  document.querySelector("#route-dropoff-time").textContent = dropoff === null
    ? "Unavailable" : scheduledTimeFormat.format(dropoff);
  document.querySelector("#route-schedule-status").textContent = tripScheduleExpired(mission, result)
    ? "The planned time has passed. Go back and choose a later time."
    : "Times are for this simulation.";
}

saveRouteDraft.addEventListener("click", () => {
  if (!routeMission || !selectedRoute) return;
  const { mode, origin, destination } = routeMission;
  const candidate = selectedRoute === alternateRoute ? "detour" : "direct";
  if (mode === "trip") {
    saveDraft(mode, {
      detail: destination.name,
      place: destination,
      schedule: routeMission.schedule,
      preview: {
        candidate,
        origin: origin.kind === "device" ? null : { ...origin, address: origin.address ?? "" },
      },
    });
  } else {
    saveDraft(mode, { detail: origin.name, mission: routeMission, preview: { candidate } });
  }
  const label = mode === "trip" ? "Trip draft" : "Order draft";
  saveRouteStatus.textContent = label + " saved with the " + (candidate === "detour" ? "detour." : "direct route.");
});

function tripScheduleExpired(mission, result) {
  if (mission.mode !== "trip" || !mission.schedule) return false;
  const { pickup } = estimateTripTimes(mission.schedule, result.eta_minutes, routePreviewedAt);
  return (pickup ?? mission.schedule.timestamp) <= Date.now();
}

function renderReview() {
  const blocked = selectedRoute.status === "blocked";
  const expired = tripScheduleExpired(routeMission, selectedRoute);
  const approvalUnavailable = blocked || expired || noticeOverlap || levelBlocked || Boolean(contextRequest);
  if (noticeOverlap && reviews.get(selectedRoute) === "approved") reviews.delete(selectedRoute);
  const recorded = reviews.get(selectedRoute);
  const decision = approvalUnavailable && recorded === "approved" ? undefined : recorded;
  approveRoute.disabled = approvalUnavailable || (decision === "approved" && playback.started);
  approveRoute.setAttribute("aria-pressed", String(decision === "approved"));
  holdRoute.setAttribute("aria-pressed", String(decision === "held"));
  reviewStatus.textContent = decision === "held" && playback.started ? "On hold. Approve again to continue." :
    decision === "approved" && playback.started ? playback.status + "." :
    decision === "approved" ? "Approved for this simulation." :
    decision === "held" ? "On hold for this simulation." :
    blocked ? "Only Hold is available because this route overlaps listed FAA airspace." :
    expired ? "Choose a later trip time to approve this simulation." :
    noticeOverlap ? "Only Hold is available because a mapped FAA restriction overlaps the planned window." :
    contextRequest ? "Checking current route context…" :
    levelBlocked ? "Only Hold is available until Breez finds a tested flight level." :
    "Awaiting your decision.";
}

approveRoute.addEventListener("click", () => {
  if (selectedRoute?.status !== "no_listed_overlap" || noticeOverlap || levelBlocked || contextRequest) return;
  if (tripScheduleExpired(routeMission, selectedRoute)) {
    renderTripSchedule(routeMission, selectedRoute);
    renderReview();
    return;
  }
  reviews.set(selectedRoute, "approved");
  playback.approve();
  renderReview();
});
holdRoute.addEventListener("click", () => {
  if (!selectedRoute) return;
  reviews.set(selectedRoute, "held");
  playback.hold();
  renderReview();
});

briefingButton.addEventListener("click", async () => {
  if (!selectedRoute || briefingRequest || contextRequest) return;
  const route = selectedRoute;
  const controller = new AbortController();
  briefingRequest = controller;
  attemptedBriefings.add(route);
  briefingHint.hidden = true;
  briefingButton.disabled = true;
  briefingText.textContent = "Generating the explanation…";
  const { origin, destination } = routeMission;
  const { pickup, dropoff } = estimateTripTimes(routeMission.schedule, route.eta_minutes, routePreviewedAt);
  const coordinates = ({ lat, lon }) => ({ lat, lon });
  try {
    const response = await fetch("/api/route-briefing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        origin: coordinates(origin), destination: coordinates(destination), confirmed: true,
        drone_model: routeMission.droneModel,
        candidate: route === alternateRoute ? "detour" : "direct",
        level_detour_points: route === levelDetour ? route.points : null,
        pickup: pickup === null ? null : new Date(pickup).toISOString(),
        dropoff: dropoff === null ? null : new Date(dropoff).toISOString(),
        include_weather: forecastReady,
      }),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(23000)]),
    });
    if (!response.ok) throw new Error("Briefing unavailable");
    const { explanation } = await response.json();
    if (typeof explanation !== "string" || !explanation.trim()) throw new Error("Briefing missing");
    if (controller.signal.aborted) return;
    briefings.set(route, explanation);
    briefingText.textContent = explanation;
    briefingButton.hidden = true;
  } catch {
    if (!controller.signal.aborted) {
      briefingText.textContent = "The AI briefing is unavailable. You can still use the route results and record a decision.";
    }
  } finally {
    if (briefingRequest === controller) {
      briefingRequest = undefined;
      briefingButton.disabled = false;
    }
  }
});

function selectDetour(result) {
  alternateRoute = result;
  routeChoice.options[0].textContent = directRoute.status === "blocked" ? "Direct route · review required" :
    "Direct route · " + formatFlightDuration(directRoute.eta_minutes);
  routeChoice.options[1].textContent = (result === levelDetour ? "Flight-level detour" : "Shortest detour found") +
    " · " + formatFlightDuration(result.eta_minutes);
  routeChoiceLabel.hidden = false;
  routeChoice.value = "detour";
  findDetour.hidden = true;
  renderRoute(routeMission, result);
}

findDetour.addEventListener("click", async () => {
  if (findDetour.disabled || !routeMission) return;
  const controller = new AbortController();
  detourRequest = controller;
  findDetour.disabled = true;
  detourStatus.textContent = "Searching for a detour…";
  try {
    const result = await simulateMission(routeMission, controller.signal, { detour: true });
    if (controller.signal.aborted) return;
    if (!result) {
      detourStatus.textContent = "No detour found within the search area. Try a different start or destination.";
      return;
    }
    selectDetour(result);
    routeChoice.focus();
    detourStatus.textContent = "Detour shown on the map.";
  } catch (error) {
    if (!controller.signal.aborted) detourStatus.textContent = error.message;
  } finally {
    if (detourRequest === controller) {
      detourRequest = undefined;
      findDetour.disabled = false;
    }
  }
});
routeChoice.addEventListener("change", () => {
  renderRoute(routeMission, routeChoice.value === "detour" ? alternateRoute : directRoute);
  detourStatus.textContent = "";
});

const foodOrder = createFoodOrder({
  onBackToModes: () => openPlanningModes("delivery", true),
  onRoute: showRoute,
  onSave(mission) {
    const previous = drafts.get(activeDraftId);
    const sameDropoff = previous?.mission?.destination === null ||
      sameLocation(previous?.mission?.destination, mission.destination);
    const preview = sameLocation(previous?.mission?.origin, mission.origin) && sameDropoff ? previous.preview : null;
    saveDraft("delivery", { detail: mission.origin.name, mission, preview });
    updateMap(mission.origin, mission.destination);
  },
});
document.querySelector("#back-to-order").addEventListener("click", () => {
  const mission = routeMission;
  playback.prepare(null);
  detourRequest?.abort();
  detourRequest = undefined;
  briefingRequest?.abort();
  briefingRequest = undefined;
  contextRequest?.abort();
  contextRequest = undefined;
  selectedRoute = undefined;
  routeMission = undefined;
  routeSummary.hidden = true;
  delete home.dataset.routeView;
  locationButton.hidden = false;
  if (mission.mode === "trip") {
    startingPoint = mission.origin;
    updateMap(mission.origin);
    openPlan("trip", mission.destination, mission.useAI, mission.schedule ?? null);
  } else {
    updateMap(mission.origin, mission.destination);
    foodOrder.open(mission.destination, mission);
  }
});
let locationAttempt = 0;
let pendingPlan = null;
let pendingUseAI = false;
let pendingRouteDraft = null;
let locationBusy = false;
let permissionState;
let stopDeviceWatch;

function cancelDeviceWatch() {
  if (!stopDeviceWatch) return;
  stopDeviceWatch();
  stopDeviceWatch = undefined;
  locationAttempt++;
}

function updateLocationButton() {
  useLocation.disabled = !canLocate || locationBusy || permissionState === "denied";
}

function showPermission(state) {
  permissionState = state;
  locationPermission.dataset.state = state;
  locationPermission.textContent = {
    granted: "Location permission granted.",
    denied: "Location access is blocked. Check this site’s browser permissions.",
    prompt: "Your browser may ask for permission when you use your location.",
  }[state] ?? "";
  updateLocationButton();
}

async function watchLocationPermission() {
  if (!canLocate || !navigator.permissions?.query) return;
  try {
    const status = await navigator.permissions.query({ name: "geolocation" });
    showPermission(status.state);
    status.addEventListener("change", () => showPermission(status.state));
  } catch {
    // Browsers without a geolocation permission query can still locate on click.
  }
}

function setLocationBusy(busy) {
  locationBusy = busy;
  updateLocationButton();
}

watchLocationPermission();

async function setStartingPoint(point) {
  cancelDeviceWatch();
  const attempt = ++locationAttempt;
  setLocationBusy(true);
  locationNote.textContent = "Checking Florida coverage…";
  let supported;
  try {
    supported = point === floridaPoly || await isInFlorida(point);
  } catch {
    if (attempt === locationAttempt && locationDialog.open) {
      setLocationBusy(false);
      locationNote.textContent = "Couldn’t verify that location. Try again or use Florida Polytechnic University.";
    }
    return;
  }

  if (attempt !== locationAttempt || !locationDialog.open) return;
  locationDialog.close();
  if (!supported) {
    coverageDialog.showModal();
    return;
  }

  startingPoint = point;
  locationButton.textContent = point.name;
  updateMap(point);
  const plan = pendingPlan;
  const routeDraft = pendingRouteDraft;
  const useAI = pendingUseAI;
  pendingPlan = null;
  pendingUseAI = false;
  pendingRouteDraft = null;
  if (routeDraft) restoreRouteDraft(plan, routeDraft, point);
  else if (plan) openPlan(plan, undefined, useAI);
}

const originSearch = createPlaceSearch({
  input: originInput,
  list: document.querySelector("#origin-results"),
  status: document.querySelector("#origin-status"),
  onSelect: setStartingPoint,
  onType: () => {
    if (!stopDeviceWatch) return;
    cancelDeviceWatch();
    setLocationBusy(false);
    locationNote.textContent = "";
  },
});

function askForLocation(type = null, routeDraft = null, useAI = false) {
  cancelDraftRestore();
  pendingPlan = type;
  pendingUseAI = useAI;
  pendingRouteDraft = routeDraft;
  originInput.value = "";
  originSearch.reset();
  setLocationBusy(false);
  document.querySelector("#location-title").textContent = type === "delivery" ? "Where should we deliver?" : "Where are you starting?";
  document.querySelector("#location-instructions").textContent = type === "delivery"
    ? "Choose a drop-off point in Florida." : "Choose a starting point in Florida.";
  locationNote.textContent = !window.isSecureContext
    ? "Device location requires HTTPS. You can search below."
    : canLocate ? "" : "This browser cannot provide device location. You can search below.";
  locationDialog.showModal();
  if (useLocation.disabled) originInput.focus();
}

function requestDeviceLocation() {
  const attempt = ++locationAttempt;
  const isCurrent = () => attempt === locationAttempt && locationDialog.open;
  setLocationBusy(true);
  locationNote.textContent = "Getting your location…";

  const waiting = setTimeout(() => {
    if (isCurrent()) locationNote.textContent = "Still waiting on your device. You can search below or choose Florida Polytechnic University.";
  }, 8_000);
  const deadline = setTimeout(() => {
    fail("Your device didn’t provide a location. Check device location services, or search below.");
  }, 45_000);

  let watchId;
  stopDeviceWatch = () => {
    clearTimeout(waiting);
    clearTimeout(deadline);
    if (watchId !== undefined) navigator.geolocation.clearWatch(watchId);
  };

  function fail(message) {
    if (!isCurrent()) return;
    cancelDeviceWatch();
    setLocationBusy(false);
    locationNote.textContent = message;
  }

  try {
    watchId = navigator.geolocation.watchPosition(({ coords }) => {
      if (!isCurrent()) return;
      showPermission("granted");
      setStartingPoint({ name: "Current location", lat: coords.latitude, lon: coords.longitude, kind: "device" });
    }, (error) => {
      if (!isCurrent() || error.code !== 1) return;
      fail(permissionState === "granted"
        ? "Your device blocked location access. Check device location services, or search below."
        : "Location access was blocked. Check this site’s browser permission, or search below.");
    }, { maximumAge: 5 * 60_000, enableHighAccuracy: false });
  } catch {
    fail("Your browser couldn’t start location lookup. Search below or choose Florida Polytechnic University.");
  }
}

useLocation.addEventListener("click", requestDeviceLocation);

locationButton.addEventListener("click", () => askForLocation());
document.querySelector("#use-campus").addEventListener("click", () => setStartingPoint(floridaPoly));
document.querySelector("#cancel-location").addEventListener("click", () => locationDialog.close());
document.querySelector("#retry-location").addEventListener("click", () => coverageDialog.close());
coverageDialog.addEventListener("close", () => askForLocation(pendingPlan, pendingRouteDraft, pendingUseAI));
locationDialog.addEventListener("close", () => {
  cancelDeviceWatch();
  locationAttempt++;
  setLocationBusy(false);
  originSearch.reset();
});
