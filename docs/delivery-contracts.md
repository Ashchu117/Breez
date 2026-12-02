# Breez API and data reference

For installation, AI configuration, and a walkthrough, see the [README](../README.md). The [interactive API reference](https://breez.skysoft.us/docs) documents the request and response schemas.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Check application availability. |
| `POST /api/trip-assist` | Extract trip intent and schedule, or ask a follow-up question. |
| `POST /api/concierge` | Extract an order draft from a message and previous answers. |
| `POST /api/place-suggestions` | Return Florida place suggestions for typeahead. |
| `POST /api/trip-places` | Resolve a named or category-based destination. |
| `POST /api/address-search` | Look up Florida street and address suggestions. |
| `POST /api/route-simulation` | Calculate a simulated route and check horizontal overlap with the FAA snapshot. |
| `POST /api/route-alternative` | Find a simulated detour or return `null` if none is found. |
| `POST /api/route-briefing` | Explain the computed findings, forecast, and selected flight level when available. |
| `POST /api/route-context` | Review the path and planned window for real and simulated traffic, forecast points, flight levels, and published TFRs. |
| `GET /api/air-traffic` | Return deduplicated Florida aircraft positions and per-sector freshness. |
| `GET /api/simulated-drones` | Return 160 repeatable synthetic tracks and their assigned flight levels. |
| `GET /api/airspace-map` | Return a simplified statewide map layer from the bundled FAA snapshot. |

## Route estimates and drafts

The simulation, detour, route context, and briefing requests accept `drone_model` values of `basic`, `hawk`, or `phoenix`. The default is `basic`. The server assigns each model a simulated cruise speed of 40, 65, or 90 mph, respectively. The browser uses the resulting ETA to calculate the planned travel window and uses the route response for playback. For scheduled arrivals, the browser works backward from the requested arrival time.

The browser keeps drafts in tab storage. Drafts retain the selected drone and omit exact coordinates obtained from the device. Reopening a saved route reruns the checks against available data.

## External requests

The concierge sends request text and applicable conversation context to OpenRouter. Route briefings send computed review facts. Manual planning is available without the AI integration. External place and address lookups may send search inputs to their providers.

## Data sources and attribution

| Data | Sources and terms |
| --- | --- |
| Florida place index | [Overture Maps Foundation Places](https://docs.overturemaps.org/guides/places/) and its [source attribution and license terms](https://docs.overturemaps.org/attribution/#places), [Florida DEP Coastal Access Guide](https://floridadep.gov/rcp/coastal-access-guide/content/florida-coastal-access-guide), [U.S. Census TIGERweb](https://tigerweb.geo.census.gov/tigerwebmain/TIGERweb_geography_details.html), and selected mapped landmarks from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). |
| Base map | [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js/blob/main/LICENSE.txt) (BSD 3-Clause), [OpenFreeMap](https://openfreemap.org/), [OpenMapTiles](https://openmaptiles.org/), and [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL). |
| Address and place fallback | [Photon](https://github.com/komoot/photon) (Apache 2.0 software, OpenStreetMap data under ODbL), [U.S. Census Geocoder](https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html), and [TIGERweb roads](https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Transportation/MapServer). |
| Restaurant branch references | [McDonald’s](https://www.mcdonalds.com/us/en-us/restaurant-directory/florida/lakeland.html), [Wendy’s](https://locations.wendys.com/united-states/fl/lakeland), [Burger King](https://www.bk.com/store-locator), and [LoveBird](https://www.lovebirdeats.com/). |
| FAA airspace | [National Security UAS Flight Restrictions](https://udds-faa.opendata.arcgis.com/datasets/0270b9d8a5d34217856cc03aaf833309_0) and [Special Use Airspace](https://adds-faa.opendata.arcgis.com/datasets/dd0d1b726e504137ab3c41b21835d05b_0). Breez’s Special Use Airspace screening uses prohibited and restricted areas. |
| Aircraft observations | [adsb.lol](https://www.adsb.lol/docs/open-data/api) under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Recent positions are shown on the map and reviewed for proximity to the candidate route. |
| Weather and terrain samples | [National Weather Service gridded forecasts](https://www.weather.gov/documentation/services-web-api) at five points along the path. Weather is sampled at estimated passage times. Grid elevation is a coarse terrain estimate. |
| Listed structures | [FAA Daily Digital Obstacle File](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/dailydof/) for published obstacle and building heights near the path. The bundle is a Florida subset and does not represent all buildings. |
| Temporary restrictions | [FAA TFR service](https://tfr.faa.gov/) for mapped notice geometry and published windows. Missing, recurring, or unresolved times are identified separately. The interface links to [FAA NOTAM Search](https://notams.aim.faa.gov/notamSearch/) for broader notices. |

Aircraft proximity uses recent observations near the candidate path. The browser checks the shared snapshot every five seconds with a conditional request. The upstream refresh remains subject to the feed quota. The flight-level check uses timed encounters against simulated tracks and a buffer around listed obstacles. Blue dashed lines show geometric crossings even when travel times differ. Static airspace screening uses the full shapes in two dimensions.

## Refresh the bundled data

- **FAA snapshot.** The repository workflow refreshes it weekly. To refresh manually, run `python scripts/update_faa_airspace.py` from the repository root.
- **FAA obstacle snapshot.** Run `python scripts/update_faa_obstacles.py` to refresh the Florida subset.
- **Florida place index.** Install DuckDB and run `python scripts/build_florida_places.py` on a build machine with network access and space for staging. The application uses the resulting compressed index on disk and does not need DuckDB at runtime.
