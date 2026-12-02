from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import address_search, air_traffic, concierge, drone_traffic, faa_airspace, route_context, route_simulation, routes, trip_places

app = FastAPI(title="Breez")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "app" / "static"), name="static")
app.include_router(routes.router)
app.include_router(air_traffic.router)
app.include_router(faa_airspace.router)
app.include_router(drone_traffic.router)
app.include_router(address_search.router)
app.include_router(concierge.router)
app.include_router(route_simulation.router)
app.include_router(route_context.router)
app.include_router(trip_places.router)
