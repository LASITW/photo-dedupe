"""
Scan the local Apple Photos library and write data/apple_index.json.

Usage:
    python -m apple_scanner.scan
    python -m apple_scanner.scan --db /path/to/Photos.photoslibrary
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import imagehash
from PIL import Image

# Allow running as a module from the project root
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.schema import PhotoRecord, write_index

logger = logging.getLogger(__name__)

OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "apple_index.json"


def _phash(path: str) -> str:
    with Image.open(path) as img:
        return str(imagehash.phash(img))


def scan(db_path: str | None = None) -> list[PhotoRecord]:
    try:
        import osxphotos
    except ImportError:
        raise SystemExit("osxphotos is not installed. Run: pip install osxphotos")

    db = osxphotos.PhotosDB(dbfile=db_path) if db_path else osxphotos.PhotosDB()
    records: list[PhotoRecord] = []

    photos = db.photos()
    logger.info("Found %d photos in library", len(photos))

    for photo in photos:
        # Skip cloud-only or missing assets
        if photo.ismissing or not photo.path:
            continue

        path = photo.path
        if not os.path.exists(path):
            logger.debug("Skipping missing file: %s", path)
            continue

        try:
            with Image.open(path) as img:
                width, height = img.size
                ph = str(imagehash.phash(img))
        except Exception as exc:
            logger.warning("Could not process %s: %s", path, exc)
            continue

        ts = photo.date.isoformat() if photo.date else None
        gps = photo.location if photo.location and all(v is not None for v in photo.location) else None

        record = PhotoRecord(
            source="apple",
            source_id=photo.uuid,
            file_path=path,
            timestamp=ts,
            gps=tuple(gps) if gps else None,
            width=width,
            height=height,
            file_size=os.path.getsize(path),
            phash=ph,
        )
        records.append(record)

    return records


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Scan Apple Photos library")
    parser.add_argument("--db", metavar="PATH", help="Path to Photos library (default: system library)")
    parser.add_argument("--out", metavar="PATH", default=str(OUTPUT_PATH), help="Output JSON path")
    args = parser.parse_args()

    logger.info("Scanning Apple Photos library...")
    records = scan(db_path=args.db)
    out = Path(args.out)
    write_index(records, out)
    logger.info("Wrote %d records to %s", len(records), out)


if __name__ == "__main__":
    main()
