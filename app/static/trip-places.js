import { isInFlorida } from "./geography.js?v=1";
import { bundledPlaceMatches, censusNamedPlaces, distanceMiles, isPlace, photonPlaces } from "./places.js?v=13";

const categoryNames = {
  supermarket: "Supermarkets",
  grocery_store: "Grocery stores",
  pharmacy: "Pharmacies",
  restaurant: "Restaurants",
  cafe: "Cafés",
  cinema: "Movie theaters",
  movie_theater: "Movie theaters",
  beach: "Beaches",
  hotel: "Hotels",
  park: "Parks",
  hospital: "Hospitals",
  car_repair: "Auto repair shops",
  automotive_repair: "Auto repair shops",
  video_games: "Video game stores",
  video_game_store: "Video game stores",
  games: "Tabletop game stores",
  stripclub: "Strip clubs",
};

export function tripCategoryName(category) {
  const value = category.split(":").at(-1);
  return Object.hasOwn(categoryNames, value) ? categoryNames[value] : value.replaceAll("_", " ");
}

function nameWords(text) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().match(/[\p{L}\p{N}]+/gu)?.join(" ") ?? "";
}

function relevantName(query, name) {
  const words = nameWords(query);
  return words && (" " + nameWords(name) + " ").includes(" " + words + " ");
}

async function findMappedName(name, city, origin, signal) {
  const query = city ? name + ", " + city : name;
  const found = await photonPlaces(query, null, undefined, AbortSignal.any([signal, AbortSignal.timeout(4200)]));
  const matching = found.filter(place => isPlace(place) && relevantName(name, place.name)
    && (!city || nameWords(place.area) === nameWords(city)));
  const valid = (await Promise.all(matching.map(async place => await isInFlorida(place) ? place : null))).filter(Boolean);
  const parks = valid.filter(place => place.mappedType === "theme_park");
  return (parks.length ? parks : valid).sort((a, b) =>
    Number(nameWords(b.name) === nameWords(name)) - Number(nameWords(a.name) === nameWords(name))
    || distanceMiles(origin, a) - distanceMiles(origin, b));
}

export async function findNamedTripPlaces(name, city, origin, signal) {
  const names = name.split(/\s+(?:and|&)\s+/i).map(part => part.trim()).filter(Boolean);
  const lookup = (query) => findMappedName(query, city, origin, signal).catch(() => []);
  const bundled = city ? [] : bundledPlaceMatches(name);
  let places = uniquePlaces([...bundled, ...await lookup(name)]);
  if (places.length) return places;
  if (names.length === 2) {
    const parts = await Promise.all(names.map(lookup));
    if (parts.every(matches => matches.length)) return uniquePlaces(parts.map(matches => matches[0]));
  }
  if (signal.aborted) return [];
  const [local, census] = await Promise.allSettled([
    findTripPlaces(null, city, name, origin, signal),
    city ? Promise.resolve([]) : censusNamedPlaces(name, AbortSignal.any([signal, AbortSignal.timeout(4000)])),
  ]);
  places = local.status === "fulfilled" ? local.value.filter(place => relevantName(name, place.name)) : [];
  const localities = census.status === "fulfilled" ? census.value : [];
  return uniquePlaces([...localities.filter(place => nameWords(place.name) === nameWords(name)), ...places]);
}

function uniquePlaces(places) {
  const matches = [];
  for (const place of places) {
    if (matches.some(other => nameWords(other.name) === nameWords(place.name) && distanceMiles(other, place) < 0.08)) continue;
    matches.push(place);
    if (matches.length === 8) break;
  }
  return matches;
}

export async function findTripPlaces(category, city, keyword, origin, signal) {
  const response = await fetch("/api/trip-places", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      category, city, keyword,
      region: { lat: Number(origin.lat.toFixed(4)), lon: Number(origin.lon.toFixed(4)) },
    }),
    signal,
  });
  if (!response.ok) throw new Error("Category search unavailable");
  const places = await response.json();
  if (category) places.sort((a, b) => distanceMiles(origin, a) - distanceMiles(origin, b));
  return uniquePlaces(places);
}
