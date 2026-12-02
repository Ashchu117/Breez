import { isPlace, localPlaceRequest, mergePlaces } from "./places.js?v=16";

const categoryNames = {
  supermarket: "Supermarkets",
  grocery_store: "Grocery stores",
  movie_theater: "Movie theaters",
  game_store: "Game stores",
  auto_repair: "Auto repair shops",
  arcade: "Arcades",
  beach: "Beaches",
  coffee: "Coffee shops",
  pharmacy: "Pharmacies",
  restaurant: "Restaurants",
  cafe: "Cafés",
  park: "Parks",
  hospital: "Hospitals",
  car_repair: "Auto repair shops",
  video_games: "Video game stores",
  games: "Tabletop game stores",
  stripclub: "Strip clubs",
};

export function tripCategoryName(category) {
  const value = category.split(":").at(-1);
  return Object.hasOwn(categoryNames, value) ? categoryNames[value] : value.replaceAll("_", " ");
}

export async function findTripPlaces(category, city, keyword, origin, signal) {
  const places = await localPlaceRequest("/api/trip-places", { category, city, keyword }, origin, signal);
  return mergePlaces(places.filter(isPlace));
}
