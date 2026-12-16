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
HASH_BITS = 64  # imagehash.phash default hash_size=8 -> 8x8 = 64-bit hash


def _phash_obj(hex_str: str) -> imagehash.ImageHash:
    return imagehash.hex_to_hash(hex_str)


def _chunk_values(hash_int: int, num_chunks: int) -> list[int]:
    """Split a HASH_BITS-bit int into num_chunks (near-)equal bit chunks, MSB first."""
    base = HASH_BITS // num_chunks
    extra = HASH_BITS % num_chunks
    values = []
    shift = HASH_BITS
    for i in range(num_chunks):
        width = base + (1 if i < extra else 0)
        shift -= width
        mask = (1 << width) - 1
        values.append((hash_int >> shift) & mask)
    return values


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

    Uses multi-index hashing to avoid full O(n*m) comparison: each 64-bit
    hash is split into (threshold + 1) chunks, bucketed by exact chunk value.
    By pigeonhole, any pair with total Hamming distance <= threshold must
    match exactly in at least one chunk, so scanning the union of a query's
    chunk-buckets is guaranteed not to miss a true match (unlike a numeric
    "prefix +/- 1" heuristic, which can miss single-bit-flip matches whose
    prefix jumps by more than 1, e.g. 0x00 vs 0x80).
    """
    num_chunks = max(1, min(threshold + 1, HASH_BITS))

    # Build per-chunk bucket maps for apple records: chunk_index -> {chunk_value: [records]}
    chunk_buckets: list[dict[int, list[PhotoRecord]]] = [defaultdict(list) for _ in range(num_chunks)]
    apple_hash_int: dict[str, int] = {}
    for r in apple:
        h = int(r.phash, 16)
        apple_hash_int[r.source_id] = h
        for i, v in enumerate(_chunk_values(h, num_chunks)):
            chunk_buckets[i][v].append(r)

    matches = []
    for g in google:
        g_hash_int = int(g.phash, 16)
        g_hash = _phash_obj(g.phash)

        candidates: dict[str, PhotoRecord] = {}
        for i, v in enumerate(_chunk_values(g_hash_int, num_chunks)):
            for a in chunk_buckets[i].get(v, []):
                candidates[a.source_id] = a

        for a in candidates.values():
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
                    "google_url": g.source_url,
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
