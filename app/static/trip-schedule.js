export function formatLocalInput(timestamp) {
  const date = new Date(timestamp);
  return new Date(timestamp - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export function parseLocalInput(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value ?? "")) return null;
  const timestamp = Date.parse(value);
  // Reject invalid dates and clock times skipped by daylight saving.
  return Number.isFinite(timestamp) && formatLocalInput(timestamp) === value ? timestamp : null;
}

export function normalizeSchedule(schedule) {
  if (!["pickup", "dropoff"].includes(schedule?.kind) ||
      typeof schedule.timestamp !== "number" ||
      !Number.isFinite(new Date(schedule.timestamp).getTime())) return null;
  return { kind: schedule.kind, timestamp: schedule.timestamp };
}

export function formatFlightDuration(minutes) {
  const total = Math.ceil(minutes);
  const hours = Math.floor(total / 60);
  const remainder = total % 60;
  return [hours ? hours + " hr" : "", remainder || !hours ? remainder + " min" : ""].filter(Boolean).join(" ");
}

export function estimateTripTimes(schedule, etaMinutes, previewedAt) {
  const duration = etaMinutes === null ? null : Math.ceil(etaMinutes) * 60_000;
  if (schedule?.kind === "dropoff") {
    return { pickup: duration === null ? null : schedule.timestamp - duration, dropoff: schedule.timestamp };
  }
  const pickup = schedule?.timestamp ?? (duration === null ? null : previewedAt);
  return { pickup, dropoff: duration === null ? null : pickup + duration };
}
