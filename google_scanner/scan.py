"""
Scan a Google Photos Takeout export directory and write data/google_index.json.

Usage:
    python -m google_scanner.scan --takeout /path/to/Takeout
    python -m google_scanner.scan  # uses takeout_path from config.yaml
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import imagehash
import pillow_heif
import yaml
from PIL import Image

pillow_heif.register_heif_opener()

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.schema import PhotoRecord, write_index

logger = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".gif", ".tiff", ".tif", ".bmp", ".webp"}
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "google_index.json"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.yaml"


_COLLISION_SUFFIX = re.compile(r"^(?P<base>.*)\((?P<n>\d+)\)$")


def _sidecar_candidates(image_path: Path) -> list[Path]:
    """
    Google Takeout sidecar naming has shifted over time and has a quirky
    collision scheme. For "IMG_0806(1).JPG" the sidecar is NOT
    "IMG_0806(1).JPG.supplemental-metadata.json" — Google strips the "(1)"
    from the base name and appends it after "supplemental-metadata" instead:
    "IMG_0806.JPG.supplemental-metadata(1).json".
    """
    name = image_path.name
    stem_match = _COLLISION_SUFFIX.match(image_path.stem)
    if stem_match:
        dedup_suffix = f"({stem_match.group('n')})"
        base_name = stem_match.group("base") + image_path.suffix
    else:
        dedup_suffix = ""
        base_name = name

    return [
        image_path.parent / f"{base_name}.supplemental-metadata{dedup_suffix}.json",
        image_path.parent / f"{name}.supplemental-metadata.json",  # no collision suffix on either side
        image_path.parent / f"{name}.json",  # legacy Takeout format
    ]


def _load_sidecar(image_path: Path) -> dict:
    """Return parsed sidecar JSON for image_path, or {} if not found."""
    for sidecar in _sidecar_candidates(image_path):
        if sidecar.exists():
            try:
                return json.loads(sidecar.read_text())
            except json.JSONDecodeError:
                continue
    return {}


def _parse_timestamp(meta: dict) -> str | None:
    raw = meta.get("photoTakenTime", {}).get("timestamp")
    if raw is None:
        return None
    try:
        ts = int(raw)
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    except (ValueError, OSError):
        return None


def _parse_gps(meta: dict) -> tuple[float, float] | None:
    geo = meta.get("geoData") or meta.get("geoDataExif")
    if not geo:
        return None
    lat = geo.get("latitude")
    lon = geo.get("longitude")
    if lat is None or lon is None or (lat == 0.0 and lon == 0.0):
        return None
    return (float(lat), float(lon))


def scan(takeout_dir: str | Path) -> list[PhotoRecord]:
    root = Path(takeout_dir).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"Takeout directory not found: {root}")

    records: list[PhotoRecord] = []

    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            path = Path(dirpath) / fname
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue

            try:
                with Image.open(path) as img:
                    width, height = img.size
                    ph = str(imagehash.phash(img))
            except Exception as exc:
                logger.warning("Could not process %s: %s", path, exc)
                continue

            meta = _load_sidecar(path)
            ts = _parse_timestamp(meta)
            gps = _parse_gps(meta)
            url = meta.get("url")
            source_id = str(path.relative_to(root))

            record = PhotoRecord(
                source="google",
                source_id=source_id,
                file_path=str(path),
                timestamp=ts,
                gps=gps,
                width=width,
                height=height,
                file_size=path.stat().st_size,
                phash=ph,
                source_url=url,
            )
            records.append(record)

    return records


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Scan Google Photos Takeout export")
    parser.add_argument("--takeout", metavar="PATH", help="Path to Takeout directory")
    parser.add_argument("--out", metavar="PATH", default=str(OUTPUT_PATH), help="Output JSON path")
    args = parser.parse_args()

    takeout_path = args.takeout
    if not takeout_path and CONFIG_PATH.exists():
        cfg = yaml.safe_load(CONFIG_PATH.read_text()) or {}
        takeout_path = cfg.get("takeout_path")

    if not takeout_path:
        parser.error("Provide --takeout or set takeout_path in config.yaml")

    logger.info("Scanning Takeout export at %s ...", takeout_path)
    records = scan(takeout_path)
    out = Path(args.out)
    write_index(records, out)
    logger.info("Wrote %d records to %s", len(records), out)


if __name__ == "__main__":
    main()
