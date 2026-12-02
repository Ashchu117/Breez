const sourceId = "delivery-simulation";
const routeColor = "#78ead5";
const warningColor = "#ffad83";

function coordinate({ lat, lon }) {
  return [lon, lat];
}

function feature(type, coordinates, kind) {
  return { type: "Feature", geometry: { type, coordinates }, properties: { kind } };
}

function routeFeatures(result, paths) {
  if (!result) return [];
  const blocked = new Set(result.findings.map((finding) => finding.segment_index));
  const segments = result.points.slice(1).map((end, index) => feature(
    "LineString", [coordinate(result.points[index]), coordinate(end)], blocked.has(index) ? "blocked" : "route",
  ));
  return [
    ...result.restrictions.map((zone) => feature("MultiPolygon", zone.polygons, "zone")),
    ...segments,
    ...paths.map(path => feature("LineString", path, "drone")),
  ];
}

export function routeExtent(result) {
  return result.points.map(coordinate);
}

export function installRouteOverlay(map) {
  const overview = "breez-airspace-overview";
  const empty = { type: "FeatureCollection", features: [] };
  let overviewRequested = false;
  map.addSource(overview, { type: "geojson", data: empty });
  map.addLayer({ id: overview + "-fill", type: "fill", source: overview,
    layout: { visibility: "none" }, paint: { "fill-color": warningColor, "fill-opacity": .11 } });
  map.addLayer({ id: overview + "-outline", type: "line", source: overview,
    layout: { visibility: "none" }, paint: { "line-color": warningColor, "line-opacity": .63, "line-width": 1 } });
  map.addSource(sourceId, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  const zoneFilter = ["==", ["get", "kind"], "zone"];
  const lineLayout = { "line-cap": "round", "line-join": "round" };
  for (const layer of [
    { id: "delivery-zone-fill", type: "fill", filter: zoneFilter,
      paint: { "fill-color": warningColor, "fill-opacity": 0.2 } },
    { id: "delivery-zone-border", type: "line", filter: zoneFilter,
      paint: { "line-color": warningColor, "line-width": 2, "line-dasharray": [2, 2] } },
    { id: "delivery-line-outline", type: "line", filter: ["in", ["get", "kind"], ["literal", ["route", "blocked"]]], layout: lineLayout,
      paint: { "line-color": "#17231d", "line-width": 10 } },
    { id: "delivery-line", type: "line", filter: ["==", ["get", "kind"], "route"], layout: lineLayout,
      paint: { "line-color": routeColor, "line-width": 5 } },
    { id: "delivery-blocked-line", type: "line", filter: ["==", ["get", "kind"], "blocked"], layout: lineLayout,
      paint: { "line-color": warningColor, "line-width": 5, "line-dasharray": [2, 2] } },
    { id: "drone-overlap-line", type: "line", filter: ["==", ["get", "kind"], "drone"], layout: lineLayout,
      paint: { "line-color": "#8bdfff", "line-width": 4, "line-dasharray": [1, 2] } },
  ]) map.addLayer({ source: sourceId, ...layer });

  return (result, paths = []) => {
    const visibility = result ? "visible" : "none";
    map.setLayoutProperty(overview + "-fill", "visibility", visibility);
    map.setLayoutProperty(overview + "-outline", "visibility", visibility);
    if (result && !overviewRequested) {
      overviewRequested = true;
      fetch("/api/airspace-map").then(response => {
        if (!response.ok) throw new Error("Airspace overview unavailable");
        return response.json();
      }).then(data => map.getSource(overview).setData(data)).catch(() => { overviewRequested = false; });
    }
    map.getSource(sourceId).setData({ type: "FeatureCollection", features: routeFeatures(result, paths) });
  };
}
