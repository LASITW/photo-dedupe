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
import pillow_heif
from PIL import Image

pillow_heif.register_heif_opener()

# Allow running as a module from the project root
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.schema import PhotoRecord, write_index

logger = logging.getLogger(__name__)

OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "apple_index.json"


def _phash(path: str) -> str:
    with Image.open(path) as img:
        return str(imagehash.phash(img))


def _largest_derivative(photo) -> str | None:
    """Return the biggest cached local preview file for a cloud-only photo, or None."""
    candidates = [p for p in (photo.path_derivatives or []) if os.path.exists(p)]
    if not candidates:
        return None
    return max(candidates, key=os.path.getsize)


def scan(db_path: str | None = None, skip_cloud: bool = False) -> list[PhotoRecord]:
    try:
        import osxphotos
    except ImportError:
        raise SystemExit("osxphotos is not installed. Run: pip install osxphotos")

    db = osxphotos.PhotosDB(dbfile=db_path) if db_path else osxphotos.PhotosDB()
    records: list[PhotoRecord] = []

    photos = db.photos()
    logger.info("Found %d photos in library", len(photos))

    cloud_hashed = 0
    for photo in photos:
        from_preview = False
        path = photo.path

        if photo.ismissing or not path or not os.path.exists(path):
            # Original isn't downloaded locally (iCloud-optimized storage).
            if skip_cloud:
                continue
            path = _largest_derivative(photo)
            if path is None:
                logger.debug("No local original or preview for %s", photo.uuid)
                continue
            from_preview = True

        try:
            with Image.open(path) as img:
                preview_width, preview_height = img.size
                ph = str(imagehash.phash(img))
        except Exception as exc:
            logger.warning("Could not process %s: %s", path, exc)
            continue

        # Prefer the library's recorded true resolution over a preview's dimensions,
        # so keeper_rule=higher_resolution still compares real sizes.
        width = photo.width or preview_width
        height = photo.height or preview_height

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
            from_preview=from_preview,
        )
        records.append(record)
        if from_preview:
            cloud_hashed += 1

    if cloud_hashed:
        logger.info("Hashed %d cloud-only photos from cached local previews (no download)", cloud_hashed)

    return records


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Scan Apple Photos library")
    parser.add_argument("--db", metavar="PATH", help="Path to Photos library (default: system library)")
    parser.add_argument("--out", metavar="PATH", default=str(OUTPUT_PATH), help="Output JSON path")
    parser.add_argument(
        "--skip-cloud", action="store_true",
        help="Skip iCloud-optimized photos with no local original (don't hash cached previews either)",
    )
    args = parser.parse_args()

    logger.info("Scanning Apple Photos library...")
    records = scan(db_path=args.db, skip_cloud=args.skip_cloud)
    out = Path(args.out)
    write_index(records, out)
    logger.info("Wrote %d records to %s", len(records), out)


if __name__ == "__main__":
    main()
