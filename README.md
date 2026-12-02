# Breez

**Plan and simulate air-taxi trips and drone food deliveries across Florida.**

[Try the live demo](https://breez.skysoft.us/) · [Interactive API](https://breez.skysoft.us/docs) · [API and data reference](docs/delivery-contracts.md)

Breez is an Advanced Air Mobility prototype for the 2026 Florida Tech Showcase AI Hackathon. It helps people turn a trip or delivery request into a mapped route they can review. The interface puts possible airspace overlaps, estimated travel time, and the review decision together on one screen.

## Try a trip or delivery

- **Go somewhere.** Choose **Use AI** and use Florida Polytechnic University as your start. Try “Take me to a coffee shop near me tomorrow at 10 a.m.” Pick a result and select **Simulate trip route**. The planner supports a requested pickup time or arrival deadline.
- **Order food.** Choose **Use AI** and use Florida Polytechnic University as your drop-off. Try “I'd like two Baconators from Wendy’s, no mayo, within one hour.” Confirm the branch and cart, then select **Simulate delivery route**. The three featured dishes per chain are for demo orders.
- **Review and replay a route.** For an airspace-overlap example, try a manual trip from Titusville to Cocoa Beach. If offered, select **Find a detour** to see another candidate. Select **Explain this route** for an AI briefing. **Approve for simulation** starts flight playback at 1×. Use the slider to speed it up to 100×. You can pause, reset, replay, or select **Hold** to stop the run until you approve it again.

## How it works

1. **AI interprets the request.** The concierge extracts destinations, categories, timing, and order details into validated fields. It asks for missing information when needed. Users can also enter the details manually.
2. **Breez finds places and computes routes.** Trip search ranks Florida results using a bundled SQLite index with category aliases, prefix and typo matching, and distance. Addresses and unindexed names can fall back to Photon and U.S. Census services. Restaurant lookup uses mapped chain locations with a small local fallback. The Python engine checks route geometry against a dated FAA snapshot, looks for a detour when applicable, and estimates travel time.
3. **A person reviews the result.** The LLM explains computed findings, including the forecast and selected flight level when available. The map shows observed aircraft and 160 simulated drones, with clusters that expand as you zoom in. Route review shows aircraft-feed freshness, intersecting simulated drone paths, sampled weather and elevations, listed obstacles, and mapped FAA temporary restrictions.

**Simulation scope.** Breez checks horizontal overlap against a bundled FAA snapshot and compares mapped TFR notices with the planned window. It uses observed aircraft positions for proximity and simulated drone tracks for timed encounters at different flight levels. Forecast and terrain samples, published obstacle records, and mapped TFRs have coverage limits. Estimated flight time uses the selected drone’s simulated cruise speed (Basic 40 mph, Hawk 65 mph, Phoenix 90 mph) and excludes takeoff, landing, and loading. Breez simulates planning and review. Real flight clearance, booking, payment, and dispatch are outside the prototype.

## Run locally

Use Python 3.12 or later with SQLite FTS5 and trigram support. The Florida place index and FAA snapshot ship with the repository. Internet access is needed for map tiles, live traffic, external address lookups, and the optional AI provider.

```sh
git clone https://github.com/Ashchu117/Breez.git
cd Breez
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn main:app
```

On Windows PowerShell, use `py -3 -m venv .venv` and replace `.venv/bin/python` with `.\.venv\Scripts\python.exe` in the remaining commands.

Open [the local app](http://127.0.0.1:8000/) or [the local API reference](http://127.0.0.1:8000/docs). The [health endpoint](http://127.0.0.1:8000/health) reports whether the app is running.

### Enable the AI concierge and briefings

Set these environment variables in the server process before starting Uvicorn, then restart the process if it is already running.

| Variable | Value |
| --- | --- |
| `OPENROUTER_API_KEY` | Your own OpenRouter API key with access to the configured model. Set it through your shell or secret manager. |
| `BREEZ_CONCIERGE_STATE_DIR` | An absolute path to an existing writable directory outside the checkout. Breez uses this directory for a SQLite request counter. |

Manual planning and route simulation work without the AI configuration. Use public landmarks or the campus preset when trying the demo. Keep credentials in the server environment and out of screenshots, recordings, and source control.

### Run the tests

```sh
.venv/bin/python -m unittest discover -s tests
```

The suite covers trip intent, place ranking against the bundled Florida index, route simulation and briefings, and aircraft feed behavior.

Run `node --test tests/flight-playback.test.mjs` with Node.js 22 or later to test the client-side flight playback.

## Code and data

- **Application** — FastAPI and Python in [`app/`](app/), with the browser UI in [`app/static/`](app/static/).
- **Map and search** — MapLibre GL JS, OpenFreeMap, OpenMapTiles, OpenStreetMap contributors, Overture Maps, Florida DEP, and the U.S. Census Bureau.
- **Airspace, weather, and traffic** — Published FAA airspace, TFRs, and obstacles, NWS gridded forecasts, and the best-effort adsb.lol aircraft feed. The route view shows where coverage or timing is incomplete.

Breez's original code and documentation are available under the [MIT License](LICENSE). Third-party datasets and services retain their own terms. See the [API and data reference](docs/delivery-contracts.md#data-sources-and-attribution) for source links and refresh instructions.
