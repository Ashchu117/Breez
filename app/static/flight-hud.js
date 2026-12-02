import { createFlightRun, MAX_PLAYBACK_SPEED } from "./flight-playback.js?v=2";
import { distanceMiles } from "./places.js?v=16";
import { formatFlightDuration } from "./trip-schedule.js?v=2";

const conditions = {
  clear: "Clear skies", cloudy: "Cloudy skies", dry: "Mostly dry",
  rain: "Rain possible", thunder: "Thunderstorms possible", low_visibility: "Low visibility",
};
const distanceFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });

function timeRemaining(minutes) {
  if (minutes === 0) return "0 min";
  return minutes < 1 ? Math.ceil(minutes * 60) + " sec" : formatFlightDuration(minutes);
}

function routeNote(context, frame) {
  const samples = context?.weather?.samples ?? [];
  const fraction = Math.round(frame.progress * (samples.length - 1));
  const weather = conditions[samples[fraction]?.condition] ?? "Forecast unavailable";
  const position = { lon: frame.position[0], lat: frame.position[1] };
  const crossing = context?.simulated?.overlap_paths?.some(path => path.some(([lon, lat]) =>
    distanceMiles(position, { lon, lat }) < 0.4));
  return weather + (crossing ? " · Simulated drone path nearby" : "");
}

export function createFlightHud(draw, onStatus) {
  const hud = document.querySelector("#flight-hud");
  const heading = document.querySelector("#flight-hud-heading");
  const status = document.querySelector("#flight-hud-status");
  const progress = document.querySelector("#flight-hud-progress");
  const distance = document.querySelector("#flight-hud-distance");
  const remaining = document.querySelector("#flight-hud-time");
  const speedValue = document.querySelector("#flight-hud-groundspeed");
  const level = document.querySelector("#flight-hud-level");
  const note = document.querySelector("#flight-hud-note");
  const speed = document.querySelector("#flight-playback-speed");
  const multiplier = document.querySelector("#flight-speed-value");
  speed.max = MAX_PLAYBACK_SPEED;
  const play = document.querySelector("#flight-play-pause");
  const reset = document.querySelector("#flight-reset");
  const finishedKey = document.querySelector("#route-flown-key");
  const smallScreen = window.matchMedia("(max-width: 760px)");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let run;
  let context;
  let animation;
  let lastDraw = 0;
  let lastNote = -1;

  function setText(element, value) {
    if (element.textContent !== value) element.textContent = value;
  }

  function render(now) {
    const frame = run.sample(now);
    if (status.textContent !== frame.status) {
      status.textContent = frame.status;
      onStatus(frame.status);
    }
    hud.dataset.state = frame.state;
    progress.value = frame.progress;
    setText(distance, Math.floor(frame.progress * 100) + "% · " + distanceFormat.format(frame.distanceRemaining) + " mi left");
    setText(remaining, timeRemaining(frame.minutesRemaining));
    setText(speedValue, frame.groundspeed + " mph");
    const height = context?.altitude?.selected_agl_ft;
    const altitude = frame.altitudeFraction === 0 ? 0 :
      Number.isFinite(height) ? Math.round(height * frame.altitudeFraction) : null;
    const checked = context?.altitude && context.altitude.level_reason !== "obstacle_data_unavailable";
    setText(level, altitude === null ? (checked ? "No level found" : "Not checked") : altitude + " ft above ground");
    if (now - lastNote >= 250 || frame.state !== "running" || lastNote === -1) {
      setText(note, routeNote(context, frame));
      lastNote = now;
    }
    setText(play, frame.state === "running" ? "Pause" : frame.state === "complete" ? "Replay" : "Resume");
    play.disabled = frame.state === "held";
    reset.disabled = frame.progress === 0 && frame.state !== "running";
    finishedKey.hidden = frame.flown.length === 0;
    draw(frame);
  }

  function tick(now) {
    animation = undefined;
    if (now - lastDraw >= (reducedMotion.matches ? 200 : 25)) {
      render(now);
      lastDraw = now;
    }
    if (run.state === "running") animation = requestAnimationFrame(tick);
  }

  function refresh() {
    if (animation !== undefined) cancelAnimationFrame(animation);
    animation = undefined;
    lastDraw = performance.now();
    render(lastDraw);
    if (run.state === "running") animation = requestAnimationFrame(tick);
  }

  play.addEventListener("click", () => {
    if (!run || run.state === "held") return;
    const now = performance.now();
    if (run.state === "complete") run.replay(now);
    else if (run.state === "running") run.pause(now);
    else run.resume(now);
    refresh();
  });
  reset.addEventListener("click", () => {
    if (!run) return;
    run.reset();
    refresh();
  });
  function showSpeed() {
    const label = speed.value + "×";
    multiplier.textContent = label;
    speed.setAttribute("aria-valuetext", label);
  }

  speed.addEventListener("input", () => {
    if (!run) return;
    run.setSpeed(speed.valueAsNumber, performance.now());
    showSpeed();
    refresh();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden || run?.state !== "running") return;
    run.pause(performance.now());
    refresh();
  });

  return {
    get started() { return !hud.hidden; },
    get status() { return hud.hidden ? "" : status.textContent; },
    prepare(result) {
      if (animation !== undefined) cancelAnimationFrame(animation);
      animation = undefined;
      run = result ? createFlightRun(result) : null;
      context = undefined;
      lastNote = -1;
      status.textContent = "";
      speed.value = "1";
      showSpeed();
      hud.hidden = true;
      finishedKey.hidden = true;
      draw(null);
    },
    setContext(value) {
      context = value;
    },
    approve() {
      if (!run || !["ready", "held"].includes(run.state)) return;
      hud.hidden = false;
      run.approve(performance.now());
      refresh();
      heading.focus({ preventScroll: true });
      if (smallScreen.matches) hud.closest(".traffic").scrollIntoView({ block: "start", behavior: "instant" });
    },
    hold() {
      if (hud.hidden) return;
      run.hold(performance.now());
      refresh();
    },
  };
}
