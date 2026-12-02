# Breez

**Plan and simulate air-taxi trips and drone food deliveries across Florida.**

[Live demo](https://breez.skysoft.us/) · [Interactive API](https://breez.skysoft.us/docs) · [API and data reference](docs/delivery-contracts.md)

Breez is an Advanced Air Mobility prototype for the 2026 Florida Tech Showcase AI Hackathon. It gives someone planning a trip or delivery a way to describe what they want, compare simulated routes, and see the conditions that affect each route before making a review decision.

![Simulated Hawk flight from Florida Polytechnic University to Lakeland, with the route, surrounding aircraft, and playback controls visible.](docs/breez-demo.png)

## Try the demo

1. **Plan a trip with AI.** Pick a drone, choose **Go somewhere → Use AI**, and start at **Florida Polytechnic University**. Try “Take me to the closest coffee shop tomorrow at 10 a.m.” Pick a destination and select **Simulate trip route**. Trip planning supports both a requested pickup time and an arrival deadline.
2. **Review and fly.** Compare the route and estimated times with the weather, aircraft reports, simulated drone paths, and FAA notices. Select **Explain this route** for a plain-English briefing. When the candidate is eligible, **Approve for simulation** starts playback. Use the speed slider to accelerate the run and the controls to pause, reset, or replay.
3. **Try a published airspace overlap.** Plan a manual trip from Titusville to Cocoa Beach. The route view shows the overlapping area and the affected segment. Use **Find a detour** to look for another candidate.
4. **Try a food delivery.** Choose **Order food → Use AI**, set Florida Polytechnic University as the drop-off, and try “I’d like two Baconators from Wendy’s, no mayo, within one hour.” Confirm the restaurant and cart, then select **Simulate delivery route**. Menus and orders are for demonstration.

## What AI does

The concierge translates natural language into validated trip or delivery fields, such as destination type, timing, restaurant, item quantity, and customizations. It asks for missing details and hands off to Florida place search or the delivery flow. On the route screen, it uses the computed findings to explain the route, forecast, and selected flight level. Python determines the route geometry, time estimates, and screening results. The reviewer decides whether to run the simulation.

## What you can review

| Feature | What the demo shows |
| --- | --- |
| Route candidates | A direct path, overlaps with the bundled FAA airspace snapshot, and a detour when one can be found. Breez can also look for a detour when the current path has no usable tested flight level. |
| Drone choice and scheduling | Basic (40 mph), Hawk (65 mph), and Phoenix (90 mph) use different simulated cruise speeds for ETAs and playback. Saved trip and delivery drafts retain their drone model in the current tab. |
| Traffic | Statewide aircraft observations with feed freshness and coverage, plus 160 simulated drones. The map clusters aircraft and drones as you zoom out and highlights simulated paths that cross your route. |
| Conditions along the route | Sampled wind, visibility, precipitation, and thunderstorms for the planned window. The flight-level review considers timed simulated-drone encounters, listed structures, and the vertical limits of crossed published airspace where interpretable. Mapped FAA temporary restrictions are compared with the travel window. |
| Flight playback | Client-side animation traces the selected route and shows distance and time remaining, groundspeed, and simulated takeoff and landing. |

**Simulation limits.** Published airspace overlaps block candidates in the horizontal screening. Real aircraft observations indicate proximity to the path and have coverage and freshness limits. Weather and terrain are sampled, the obstacle dataset covers listed structures, and the notices check covers mapped temporary restrictions. Cruise estimates exclude takeoff, landing, and loading. Approval runs a visualization only. Breez is for demonstrations and does not provide flight clearance, bookings, payment, or dispatch.

## Run locally

Use Python 3.12 or later with SQLite FTS5 and trigram support. The Florida place index and FAA snapshots ship with the repository. Internet access provides map tiles, live feeds, and external lookups. The local Florida search, manual planning, and route simulation can run without an AI key.

```sh
git clone https://github.com/Ashchu117/Breez.git
cd Breez
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn main:app
```

On Windows PowerShell, use `py -3 -m venv .venv` and replace `.venv/bin/python` with `.\.venv\Scripts\python.exe`.

Open the [local app](http://127.0.0.1:8000/), [API reference](http://127.0.0.1:8000/docs), or [health endpoint](http://127.0.0.1:8000/health).

### Enable AI locally

Before starting Uvicorn, set `OPENROUTER_API_KEY` in the server environment to your own key with access to the model configured in [`app/concierge.py`](app/concierge.py). Set `BREEZ_CONCIERGE_STATE_DIR` to an existing writable directory outside the checkout. Breez keeps its SQLite request counter there.

For example, in PowerShell 7, run the following in the terminal where you’ll start Uvicorn. The key prompt masks what you type.

```powershell
$env:BREEZ_CONCIERGE_STATE_DIR = Join-Path $env:LOCALAPPDATA 'Breez'
New-Item -ItemType Directory -Force -Path $env:BREEZ_CONCIERGE_STATE_DIR | Out-Null
$env:OPENROUTER_API_KEY = Read-Host 'OpenRouter API key' -MaskInput
```

Use public places such as the campus preset in the demo and keep credentials in the server environment.

### Run the tests

```sh
.venv/bin/python -m unittest discover -s tests
node --test tests/flight-playback.test.mjs
```

The JavaScript tests use Node.js 22 or later. The suites cover trip intent, Florida place search, route and detour estimates, route review and briefings, traffic and forecast handling, and playback behavior.

## Source and attribution

The [FastAPI application](main.py) serves the [browser UI](app/static/) and Python route and search logic in [`app/`](app/). The [API and data reference](docs/delivery-contracts.md) lists source attribution, data coverage, and snapshot refresh instructions.

Breez’s original code and documentation are available under the [MIT License](LICENSE). Third-party datasets, services, and trademarks retain their respective terms and ownership.
