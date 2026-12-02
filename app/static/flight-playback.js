import { distanceMiles } from "./places.js?v=16";

export const MAX_PLAYBACK_SPEED = 100;
const MAX_CLIMB_OR_DESCENT_MS = 60_000;
const DEG = Math.PI / 180;

function projectedLat(lat) {
  return Math.log(Math.tan(Math.PI / 4 + lat * DEG / 2));
}

function routePath(points) {
  const coordinates = [[points[0].lon, points[0].lat]];
  const miles = [0];
  for (let index = 1; index < points.length; index++) {
    const distance = distanceMiles(points[index - 1], points[index]);
    if (!distance) continue;
    miles.push(miles.at(-1) + distance);
    coordinates.push([points[index].lon, points[index].lat]);
  }
  return { coordinates, miles };
}

function pointAt(path, progress) {
  const distance = path.miles.at(-1) * progress;
  let end = path.miles.findIndex(mile => mile >= distance);
  if (end <= 0) end = end === 0 ? 1 : path.miles.length - 1;
  const [startLon, startLat] = path.coordinates[end - 1];
  const [endLon, endLat] = path.coordinates[end];
  const share = (distance - path.miles[end - 1]) / (path.miles[end] - path.miles[end - 1]);
  const y = projectedLat(startLat) + (projectedLat(endLat) - projectedLat(startLat)) * share;
  const position = progress === 0 || progress === 1 ? path.coordinates[progress ? end : 0] :
    [startLon + (endLon - startLon) * share, (2 * Math.atan(Math.exp(y)) - Math.PI / 2) / DEG];
  return { position, flown: progress > 0 ? [...path.coordinates.slice(0, end), position] : [] };
}

function flightStatus(state, progress, ramp) {
  if (state === "held") return "On hold";
  if (state === "paused" || state === "ready") return progress ? "Paused" : "Ready at the start";
  if (state === "complete") return "Simulation complete";
  if (progress < ramp) return "Taking off";
  if (progress >= 1 - ramp) return "Landing";
  if (progress >= .88) return "Approaching the destination";
  if (progress >= .45 && progress < .55) return "Halfway there";
  return "In flight";
}

export function createFlightRun(result) {
  if (result.status !== "no_listed_overlap" || !(result.eta_minutes > 0) || result.points.length < 2) return null;
  const path = routePath(result.points);
  if (path.coordinates.length < 2) return null;
  const duration = result.eta_minutes * 60_000;
  const ramp = Math.min(0.1, MAX_CLIMB_OR_DESCENT_MS / duration);
  let state = "ready";
  let elapsed = 0;
  let lastTick = 0;
  let speed = 1;

  function advance(now) {
    if (state !== "running") return;
    elapsed = Math.min(duration, elapsed + Math.max(0, now - lastTick) * speed);
    lastTick = now;
    if (elapsed === duration) state = "complete";
  }

  function start(now) {
    lastTick = now;
    state = "running";
  }

  return {
    get state() { return state; },
    approve(now) {
      if (state !== "ready" && state !== "held") return;
      if (elapsed === duration) elapsed = 0;
      start(now);
    },
    pause(now) {
      advance(now);
      if (state === "running") state = "paused";
    },
    resume(now) {
      if (state === "paused") start(now);
    },
    hold(now) {
      advance(now);
      if (state !== "ready") state = "held";
    },
    reset() {
      if (state === "ready") return;
      elapsed = 0;
      if (state !== "held") state = "paused";
    },
    replay(now) {
      if (state !== "complete") return;
      elapsed = 0;
      start(now);
    },
    setSpeed(value, now) {
      if (!Number.isInteger(value) || value < 1 || value > MAX_PLAYBACK_SPEED) return;
      advance(now);
      speed = value;
    },
    sample(now) {
      advance(now);
      const progress = elapsed / duration;
      const climb = Math.min(1, progress / ramp, (1 - progress) / ramp);
      return {
        state, progress, status: flightStatus(state, progress, ramp), ...pointAt(path, progress),
        distanceRemaining: result.distance_miles * (1 - progress), minutesRemaining: (duration - elapsed) / 60_000,
        groundspeed: state === "running" ? result.assumed_speed_mph : 0,
        altitudeFraction: climb * climb * (3 - 2 * climb),
      };
    },
  };
}
