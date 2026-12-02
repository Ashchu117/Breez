"""Build the bundled Florida obstacle subset from the FAA Daily DOF CSV."""

import argparse
import csv
import gzip
import io
import json
from datetime import date
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

SOURCE = "https://aeronav.faa.gov/Obst_Data/DAILY_DOF_CSV.ZIP"
TARGET = Path(__file__).resolve().parents[1] / "app/data/florida-obstacles.json.gz"
MAX_BYTES = 32 * 1024 * 1024


def build(source):
    with ZipFile(source) as archive, archive.open("DOF.CSV") as raw:
        records = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace"))
        obstacles = []
        for row in records:
            if row["STATE"] != "FL" or row["ACTION"] == "D":
                continue
            try:
                height, top = int(row["AGL"]), int(row["AMSL"])
                lat, lon = float(row["LATDEC"]), float(row["LONDEC"])
            except (TypeError, ValueError):
                continue
            if 24 <= lat <= 31.5 and -88 <= lon <= -79.5 and height > 0:
                obstacles.append([round(lat, 6), round(lon, 6), height, top, row["TYPE"].strip()])
        stamp = date(*archive.getinfo("DOF.CSV").date_time[:3])
    if len(obstacles) < 100:
        raise ValueError("FAA obstacle file did not contain the expected Florida records")
    data = json.dumps({"source_date": stamp.isoformat(), "obstacles": obstacles}, separators=(",", ":"))
    compressed = gzip.compress(data.encode(), mtime=0)
    staged = TARGET.with_suffix(".new")
    staged.write_bytes(compressed)
    staged.replace(TARGET)
    return len(obstacles)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, help="Use a previously downloaded FAA archive")
    args = parser.parse_args()
    if args.zip:
        count = build(args.zip)
    else:
        with urlopen(SOURCE, timeout=45) as response:
            payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("FAA archive exceeds size limit")
        count = build(io.BytesIO(payload))
    print(f"Bundled {count:,} Florida obstacles.")
