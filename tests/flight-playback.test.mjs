import assert from "node:assert/strict";
import { test } from "node:test";
import { createFlightRun } from "../app/static/flight-playback.js";

const route = {
  status: "no_listed_overlap",
  eta_minutes: 40,
  distance_miles: 26.7,
  assumed_speed_mph: 40,
  points: [{ lat: 28, lon: -82 }, { lat: 28.1, lon: -82 }, { lat: 28.1, lon: -81.9 }],
};

test("approval is required and demo playback follows the candidate to completion", () => {
  assert.equal(createFlightRun({ ...route, status: "blocked" }), null);
  const run = createFlightRun(route);
  run.reset();
  run.resume(0);
  assert.equal(run.sample(9000).state, "ready");
  run.approve(9000);
  assert.deepEqual(run.sample(9000).position, [-82, 28]);
  assert.equal(run.sample(9001).status, "Leaving the start");
  assert.equal(run.sample(20000).status, "Halfway there");
  const arriving = run.sample(30000);
  assert.equal(arriving.status, "Approaching the destination");
  assert.deepEqual(arriving.flown[1], [-82, 28.1]);
  const finished = run.sample(31500);
  assert.equal(finished.status, "Simulation complete");
  assert.equal(finished.distanceRemaining, 0);
  assert.equal(finished.minutesRemaining, 0);
  assert.deepEqual(finished.position, [-81.9, 28.1]);
  assert.equal(finished.groundspeed, 0);
});

test("changing speed, pausing and holding preserve elapsed flight progress", () => {
  const run = createFlightRun(route);
  run.setSpeed("1", 0);
  run.approve(0);
  assert.equal(run.sample(60_000).minutesRemaining, 39);
  run.setSpeed("5", 60_000);
  run.pause(120_000);
  assert.equal(run.sample(400_000).minutesRemaining, 34);
  run.resume(400_000);
  assert.equal(run.sample(460_000).minutesRemaining, 29);
  run.hold(460_000);
  run.resume(490_000);
  const held = run.sample(500_000);
  assert.equal(held.status, "On hold");
  assert.equal(held.minutesRemaining, 29);
  assert.equal(held.groundspeed, 0);
  run.approve(510_000);
  assert.equal(run.sample(570_000).minutesRemaining, 24);
});

test("reset clears the flown part and replay starts over without a new route", () => {
  const run = createFlightRun(route);
  run.approve(0);
  assert.equal(run.sample(23_000).state, "complete");
  run.replay(25_000);
  assert.equal(run.sample(25_001).state, "running");
  run.reset();
  const reset = run.sample(36_000);
  assert.equal(reset.state, "paused");
  assert.equal(reset.progress, 0);
  assert.deepEqual(reset.flown, []);
  run.hold(36_000);
  run.reset();
  run.resume(38_000);
  assert.equal(run.sample(38_000).state, "held");
});
