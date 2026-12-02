const names = { basic: "Basic", hawk: "Hawk", phoenix: "Phoenix" };

export function normalizeDroneModel(model) {
  return Object.hasOwn(names, model) ? model : "basic";
}

export function droneName(model) {
  return names[normalizeDroneModel(model)];
}
