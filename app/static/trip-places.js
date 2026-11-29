import { bundledPlaceMatches, distanceMiles } from "./places.js?v=12";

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
  const bundled = category || city ? [] : bundledPlaceMatches(keyword ?? "");
  const ranked = [...bundled, ...places].map((place) => ({ place, distance: distanceMiles(origin, place) }));
  if (category || bundled.length) ranked.sort((a, b) => a.distance - b.distance);
  const matches = [];
  for (const { place } of ranked) {
    if (matches.some((other) => other.name === place.name && distanceMiles(other, place) < 0.08)) continue;
    matches.push(place);
    if (matches.length === 8) break;
  }
  return matches;
}
