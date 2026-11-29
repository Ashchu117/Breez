import { localPlaceRequest } from "./places.js?v=15";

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

export function findTripPlaces(category, city, keyword, origin, signal) {
  return localPlaceRequest("/api/trip-places", { category, city, keyword }, origin, signal);
}
