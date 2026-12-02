const source = "breez-traffic";

function makeIcon(context, color, drone) {
  context.fillStyle = color;
  context.strokeStyle = color;
  context.lineWidth = 2.5;
  if (drone) {
    context.beginPath();
    context.moveTo(7, 7);
    context.lineTo(25, 25);
    context.moveTo(25, 7);
    context.lineTo(7, 25);
    context.stroke();
    for (const [x, y] of [[7, 7], [25, 7], [7, 25], [25, 25], [16, 16]]) {
      context.beginPath();
      context.arc(x, y, 4, 0, 2 * Math.PI);
      context.fill();
    }
    return;
  }
  context.beginPath();
  for (const [x, y] of [[16, 2], [18, 5], [18, 12], [30, 20], [30, 23], [18, 19],
    [18, 25], [22, 28], [22, 30], [16, 28], [10, 30], [10, 28], [14, 25],
    [14, 19], [2, 23], [2, 20], [14, 12], [14, 5]]) context.lineTo(x, y);
  context.fill();
}

function point(lon, lat, properties) {
  return { type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] }, properties };
}

function dronePoint(drone, seconds) {
  const phase = ((seconds + drone.phase_seconds) % drone.period_seconds) / drone.period_seconds;
  const progress = 1 - Math.abs(2 * phase - 1);
  const { start, end } = drone;
  return point(start.lon + (end.lon - start.lon) * progress,
    start.lat + (end.lat - start.lat) * progress, { icon: "sim-drone", heading: 0, delayed: false });
}

export function installTrafficLayer(map) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 32;
  const context = canvas.getContext("2d");
  for (const [id, color] of [["observed-plane", "#d0fb88"], ["sim-drone", "#8bdfff"]]) {
    context.clearRect(0, 0, 32, 32);
    makeIcon(context, color, id === "sim-drone");
    map.addImage(id, context.getImageData(0, 0, 32, 32), { pixelRatio: 2 });
    const icon = document.querySelector('[data-traffic-icon="' + id + '"]');
    if (icon) makeIcon(icon.getContext("2d"), color, id === "sim-drone");
  }
  map.addSource(source, {
    type: "geojson", data: { type: "FeatureCollection", features: [] },
    cluster: true, clusterRadius: 35, clusterMaxZoom: 10,
    clusterProperties: { drones: ["+", ["case", ["==", ["get", "icon"], "sim-drone"], 1, 0]] },
  });
  const clusters = ["has", "point_count"];
  map.addLayer({
    id: "breez-traffic-clusters", type: "circle", source, filter: clusters,
    paint: {
      "circle-color": ["case", ["==", ["get", "drones"], 0], "#d0fb88",
        ["==", ["get", "drones"], ["get", "point_count"]], "#8bdfff", "#a5edc9"],
      "circle-radius": ["step", ["get", "point_count"], 12, 15, 16, 60, 20],
      "circle-stroke-width": 2, "circle-stroke-color": "#17231d",
    },
  });
  map.addLayer({
    id: "breez-traffic-counts", type: "symbol", source, filter: clusters,
    layout: { "text-field": ["get", "point_count_abbreviated"], "text-size": 11 },
    paint: { "text-color": "#17231d" },
  });
  map.on("click", "breez-traffic-clusters", async ({ features }) => {
    const cluster = features?.[0];
    if (!cluster) return;
    try {
      const zoom = await map.getSource(source).getClusterExpansionZoom(cluster.properties.cluster_id);
      map.easeTo({ center: cluster.geometry.coordinates, zoom });
    } catch {
      // Moving drone tracks can regenerate a cluster while it is being selected.
      map.easeTo({ center: cluster.geometry.coordinates, zoom: map.getZoom() + 2 });
    }
  });
  map.addLayer({
    id: "breez-traffic-icons", type: "symbol", source, filter: ["!", clusters],
    layout: {
      "icon-image": ["get", "icon"], "icon-rotate": ["get", "heading"],
      "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
    },
    paint: { "icon-opacity": ["case", ["get", "delayed"], 0.48, 1] },
  });
  let aircraft = [];
  let drones = [];
  const draw = () => map.getSource(source).setData({
    type: "FeatureCollection",
    features: [...aircraft, ...drones.map(drone => dronePoint(drone, Date.now() / 1000))],
  });
  const droneStatus = document.querySelector("#sim-drone-status");
  fetch("/api/simulated-drones", { signal: AbortSignal.timeout(6000) })
    .then(response => {
      if (!response.ok) throw new Error("Simulation unavailable");
      return response.json();
    })
    .then(result => {
      if (!result.simulated || !Array.isArray(result.drones)) throw new Error("Invalid simulation");
      drones = result.drones;
      droneStatus.textContent = drones.length + " simulated drones";
      draw();
    })
    .catch(() => { droneStatus.textContent = "Simulated drones unavailable"; });
  window.setInterval(() => {
    if (drones.length && !document.hidden) draw();
  }, 5000);
  return (records, delayed) => {
    aircraft = records.map(({ latitude, longitude, heading }) =>
      point(longitude, latitude, { icon: "observed-plane", heading: heading ?? 0, delayed }));
    draw();
  };
}
