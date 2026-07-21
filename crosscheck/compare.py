"""
Load both indexes, find duplicate pairs via perceptual hash, write a report.

Usage:
    python -m crosscheck.compare
    python -m crosscheck.compare --apple data/apple_index.json \
                                  --google data/google_index.json \
                                  --out data/report.json \
                                  --threshold 5
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from collections import defaultdict
from pathlib import Path

import imagehash
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.schema import PhotoRecord, read_index

logger = logging.getLogger(__name__)

APPLE_INDEX = Path(__file__).resolve().parents[1] / "data" / "apple_index.json"
GOOGLE_INDEX = Path(__file__).resolve().parents[1] / "data" / "google_index.json"
REPORT_PATH = Path(__file__).resolve().parents[1] / "data" / "report.json"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.yaml"

DEFAULT_THRESHOLD = 5
# Bucket by first N hex chars of phash; 2 chars = 256 buckets
BUCKET_PREFIX_LEN = 2


def _phash_obj(hex_str: str) -> imagehash.ImageHash:
    return imagehash.hex_to_hash(hex_str)


def _pixel_count(r: PhotoRecord) -> int:
    return r.width * r.height


def _keeper(a: PhotoRecord, g: PhotoRecord, rule: str = "higher_resolution") -> str:
    """Return source_id of the preferred record to keep."""
    if rule == "earlier_timestamp":
        if a.timestamp and g.timestamp:
            return a.source_id if a.timestamp <= g.timestamp else g.source_id
        return a.source_id

    # higher_resolution (default)
    if _pixel_count(a) != _pixel_count(g):
        return a.source_id if _pixel_count(a) > _pixel_count(g) else g.source_id
    # Tie-break: earlier timestamp wins (keep the original)
    if a.timestamp and g.timestamp:
        return a.source_id if a.timestamp <= g.timestamp else g.source_id
    # Fallback: keep apple
    return a.source_id


def find_duplicates(
    apple: list[PhotoRecord],
    google: list[PhotoRecord],
    threshold: int = DEFAULT_THRESHOLD,
    keeper_rule: str = "higher_resolution",
) -> list[dict]:
    """
    Return list of match dicts sorted by ascending hamming distance.

    Buckets apple records by phash prefix to avoid O(n*m) full comparison.
    Within each bucket, do exact Hamming distance check.
    """
    # Build bucket map for apple records
    buckets: dict[str, list[PhotoRecord]] = defaultdict(list)
    for r in apple:
        prefix = r.phash[:BUCKET_PREFIX_LEN]
        buckets[prefix].append(r)

    # Also add adjacent prefixes for boundary cases:
    # For each google record we'll query its own prefix plus neighbors.
    # Simple approach: also index apple by their full hash for fast lookup,
    # but keep bucket pruning as the first-pass filter.

    matches = []
    for g in google:
        g_hash = _phash_obj(g.phash)
        g_prefix = g.phash[:BUCKET_PREFIX_LEN]

        # Collect candidate apple records from the same bucket
        # and the two adjacent hex buckets (handles prefix boundary drift)
        candidates: list[PhotoRecord] = []
        prefix_val = int(g_prefix, 16)
        for delta in (-1, 0, 1):
            neighbor = format((prefix_val + delta) % (16 ** BUCKET_PREFIX_LEN), f"0{BUCKET_PREFIX_LEN}x")
            candidates.extend(buckets.get(neighbor, []))

        for a in candidates:
            a_hash = _phash_obj(a.phash)
            dist = int(g_hash - a_hash)
            if dist <= threshold:
                keeper_id = _keeper(a, g, rule=keeper_rule)
                matches.append({
                    "apple_source_id": a.source_id,
                    "apple_file_path": a.file_path,
                    "apple_timestamp": a.timestamp,
                    "apple_resolution": f"{a.width}x{a.height}",
                    "google_source_id": g.source_id,
                    "google_file_path": g.file_path,
                    "google_timestamp": g.timestamp,
                    "google_resolution": f"{g.width}x{g.height}",
                    "hamming_distance": dist,
                    "suggested_keeper_source_id": keeper_id,
                    "suggested_keeper_source": "apple" if keeper_id == a.source_id else "google",
                })

    matches.sort(key=lambda m: m["hamming_distance"])
    return matches


def write_report_json(matches: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"total_duplicates": len(matches), "matches": matches}, indent=2))


def write_report_csv(matches: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not matches:
        path.write_text("")
        return
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(matches[0].keys()))
        writer.writeheader()
        writer.writerows(matches)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cfg: dict = {}
    if CONFIG_PATH.exists():
        cfg = yaml.safe_load(CONFIG_PATH.read_text()) or {}

    parser = argparse.ArgumentParser(description="Cross-check Apple and Google photo indexes")
    parser.add_argument("--apple", default=str(APPLE_INDEX))
    parser.add_argument("--google", default=str(GOOGLE_INDEX))
    parser.add_argument("--out", default=str(REPORT_PATH))
    parser.add_argument(
        "--threshold",
        type=int,
        default=cfg.get("hash_distance_threshold", DEFAULT_THRESHOLD),
    )
    parser.add_argument(
        "--keeper-rule",
        choices=["higher_resolution", "earlier_timestamp"],
        default=cfg.get("keeper_rule", "higher_resolution"),
    )
    parser.add_argument("--format", choices=["json", "csv"], default="json")
    args = parser.parse_args()

    apple_path = Path(args.apple)
    google_path = Path(args.google)

    if not apple_path.exists():
        sys.exit(f"Apple index not found: {apple_path}\nRun apple_scanner/scan.py first.")
    if not google_path.exists():
        sys.exit(f"Google index not found: {google_path}\nRun google_scanner/scan.py first.")

    logger.info("Loading indexes...")
    apple = read_index(apple_path)
    google = read_index(google_path)
    logger.info("Apple: %d records, Google: %d records", len(apple), len(google))

    logger.info("Finding duplicates (threshold=%d, keeper_rule=%s)...", args.threshold, args.keeper_rule)
    matches = find_duplicates(apple, google, threshold=args.threshold, keeper_rule=args.keeper_rule)
    logger.info("Found %d duplicate pairs", len(matches))

    out = Path(args.out)
    if args.format == "csv":
        if out.suffix.lower() != ".csv":
            out = out.with_suffix(".csv")
        write_report_csv(matches, out)
    else:
        write_report_json(matches, out)

    logger.info("Report written to %s", out)


if __name__ == "__main__":
    main()
