import { floridaPoly } from "./geography.js?v=1";
import { installFlightOverlay, installRouteOverlay, routeExtent } from "./delivery-map.js?v=4";
import { installTrafficLayer } from "./traffic-layer.js?v=2";

const title = document.querySelector("#traffic-area");
const trafficStatus = document.querySelector("#traffic-status");
const trafficPanel = document.querySelector(".traffic-info");
const trafficToggle = document.querySelector("#traffic-toggle");
const trafficCount = document.querySelector("#traffic-count");

trafficToggle.addEventListener("click", () => {
  trafficToggle.setAttribute("aria-expanded", String(trafficToggle.getAttribute("aria-expanded") === "false"));
});
trafficPanel.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || trafficToggle.getAttribute("aria-expanded") !== "true" || !trafficToggle.offsetWidth) return;
  trafficToggle.setAttribute("aria-expanded", "false");
  trafficToggle.focus();
});

function setTrafficStatus(text, count = text) {
  trafficStatus.textContent = text;
  trafficCount.textContent = count;
}
const recenter = document.querySelector("#recenter-map");
const statewide = document.querySelector("#view-florida");
const controlsGuide = document.querySelector("#map-controls-guide");
const retryTraffic = document.querySelector("#retry-traffic");
const flightHud = document.querySelector("#flight-hud");
const MAX_SNAPSHOT_AGE = 15 * 60 * 1000;
const timeFormatter = new Intl.DateTimeFormat(undefined, {
  timeZone: "America/New_York",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});

function viewAt({ lat, lon }) {
  return { center: [lon, lat], zoom: 8.5, bearing: 0, pitch: 0 };
}

export function startMap() {
  if (!window.maplibregl) {
    setTrafficStatus("Map unavailable");
    return () => {};
  }

  let map;
  try {
    map = new maplibregl.Map({
      container: "traffic-map",
      style: "https://tiles.openfreemap.org/styles/dark",
      ...viewAt(floridaPoly),
      minZoom: 5,
      maxZoom: 15,
      attributionControl: false,
      scrollZoom: true,
    });
  } catch {
    setTrafficStatus("Map unavailable");
    return () => {};
  }

  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "bottom-right");
  let center = floridaPoly;
  let drawTraffic;
  let lastSnapshot;
  let trafficVersion;
  let deliveryMarkers = [];
  let deliveryBounds;
  let deliveryRoute;
  let drawRoute;
  let drawFlight;
  let flightFrame;
  let pending;
  let ready = false;

  function moveToArea() {
    if (deliveryBounds) {
      const mobile = window.matchMedia("(max-width: 760px)").matches;
      let padding = deliveryRoute ? { top: 110, right: 55, bottom: 110, left: 55 } :
        mobile ? { top: 88, right: 52, bottom: 112, left: 52 } : 110;
      if (flightFrame) {
        const top = mobile ? 55 : 90;
        const bottom = Math.min(flightHud.offsetHeight + (mobile ? 47 : 42),
          map.getContainer().clientHeight - top - 72);
        padding = { top, right: mobile ? 36 : 55, bottom: Math.max(0, bottom), left: mobile ? 36 : 55 };
      }
      map.fitBounds(deliveryBounds, {
        padding,
        maxZoom: deliveryRoute ? 13 : 10,
      });
    } else map.easeTo(viewAt(center));
  }

  function markStops(origin, destination, labels) {
    for (const marker of deliveryMarkers) marker.remove();
    deliveryMarkers = [];
    deliveryBounds = undefined;
    if (!destination) return;

    deliveryBounds = new maplibregl.LngLatBounds();
    for (const [label, point] of [[labels[0], origin], [labels[1], destination]]) {
      const coords = [point.lon, point.lat];
      const marker = document.createElement("span");
      marker.className = "delivery-stop";
      marker.textContent = label;
      marker.title = point.name;
      marker.setAttribute("role", "img");
      marker.setAttribute("aria-label", label + ": " + point.name);
      deliveryMarkers.push(new maplibregl.Marker({ element: marker }).setLngLat(coords).addTo(map));
      deliveryBounds.extend(coords);
    }
  }

  function clearMarkers() {
    drawTraffic([], false);
    delete trafficPanel.dataset.available;
    delete trafficPanel.dataset.delayed;
  }

  function isRecent(snapshot) {
    return Number.isFinite(snapshot?.observed_at) && Date.now() - snapshot.observed_at <= MAX_SNAPSHOT_AGE;
  }

  function showTrafficStatus(snapshot, delayed) {
    trafficPanel.toggleAttribute("data-available", !delayed);
    trafficPanel.toggleAttribute("data-delayed", delayed);
    drawTraffic(snapshot.aircraft, delayed);
    const time = timeFormatter.format(snapshot.observed_at);
    const count = snapshot.aircraft.length + " aircraft";
    const unavailable = snapshot.sectors.some(sector => sector.observed_at === null);
    if (unavailable) {
      setTrafficStatus(count + " · partial Florida coverage · last update " + time, "Partial traffic");
      retryTraffic.hidden = false;
      return;
    }
    setTrafficStatus(delayed ? "Aircraft feed delayed · last update " + time :
      count + " in the Florida coverage area · oldest snapshot " + time, delayed ? "Aircraft feed delayed" : count);
    retryTraffic.hidden = !delayed;
  }

  async function refreshTraffic() {
    if (pending || document.hidden) return;

    const controller = new AbortController();
    pending = controller;
    retryTraffic.disabled = true;
    if (lastSnapshot && !isRecent(lastSnapshot)) {
      clearMarkers();
      lastSnapshot = undefined;
      trafficVersion = undefined;
      setTrafficStatus("Refreshing aircraft positions…", "Updating aircraft…");
    }
    try {
      const response = await fetch("/api/air-traffic", {
        cache: "no-store",
        headers: trafficVersion ? { "If-None-Match": trafficVersion } : {},
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12500)]),
      });
      if (response.status === 304) return;
      if (!response.ok) throw new Error("Aircraft feed unavailable");
      const snapshot = await response.json();
      if (controller.signal.aborted) return;
      if (snapshot.scope !== "florida") throw new Error("Florida aircraft feed unavailable");
      if (!isRecent(snapshot)) {
        throw new Error("Aircraft feed is stale");
      }

      lastSnapshot = snapshot;
      trafficVersion = response.headers.get("ETag");
      showTrafficStatus(snapshot, snapshot.delayed === true);
    } catch {
      if (controller.signal.aborted) return;
      trafficVersion = undefined;
      if (isRecent(lastSnapshot)) showTrafficStatus(lastSnapshot, true);
      else {
        lastSnapshot = undefined;
        clearMarkers();
        setTrafficStatus("Aircraft feed unavailable · map and routes still work", "Aircraft unavailable");
        retryTraffic.hidden = false;
      }
    } finally {
      if (pending === controller) {
        pending = undefined;
        retryTraffic.disabled = false;
      }
    }
  }

  map.on("error", () => {
    if (!ready) setTrafficStatus("Map unavailable");
  });
  map.once("load", () => {
    ready = true;
    drawRoute = installRouteOverlay(map);
    drawFlight = installFlightOverlay(map);
    drawTraffic = installTrafficLayer(map);
    drawRoute(deliveryRoute);
    drawFlight(flightFrame);
    if (flightFrame) moveToArea();
    recenter.hidden = false;
    statewide.hidden = false;
    controlsGuide.hidden = false;
    recenter.addEventListener("click", moveToArea);
    statewide.addEventListener("click", () => map.fitBounds([[-87.68, 24.47], [-79.95, 31.06]], {
      padding: 25, bearing: 0, pitch: 0,
    }));
    retryTraffic.addEventListener("click", refreshTraffic);
    refreshTraffic();
    window.setInterval(refreshTraffic, 5000);
    document.addEventListener("visibilitychange", refreshTraffic);
  });

  const update = (point, destination, result, labels = ["Pickup", "Drop-off"]) => {
    deliveryRoute = result;
    map.resize();
    center = point;
    map.getContainer().setAttribute("aria-label", result ? "Simulated route map" : title.textContent + " map");
    recenter.textContent = result ? "Fit route" : "Recenter map";
    markStops(point, destination, labels);
    if (result) for (const coords of routeExtent(result)) deliveryBounds.extend(coords);
    drawRoute?.(result);
    moveToArea();
  };
  update.setDronePaths = (result, paths) => {
    if (deliveryRoute === result) drawRoute?.(result, paths);
  };
  update.setFlightFrame = (frame) => {
    const firstFrame = frame && !flightFrame;
    flightFrame = frame;
    drawFlight?.(frame);
    if (firstFrame && ready) moveToArea();
  };
  return update;
}
