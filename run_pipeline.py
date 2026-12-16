"""
Run the full photo-dedupe pipeline end to end:
scan Apple Photos -> scan Google Takeout -> crosscheck -> prepare deletion candidates.

Usage:
    python run_pipeline.py
    python run_pipeline.py --takeout ~/Downloads/Takeout/Google\\ Photos
    python run_pipeline.py --skip-apple --skip-google   # re-run crosscheck + prepare on existing indexes
    python run_pipeline.py --serve                       # also launch the review UI when done
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import yaml

from apple_scanner import scan as apple_scan
from google_scanner import scan as google_scan
from crosscheck import compare
from cloud_delete import prepare
from shared.schema import write_index, read_index

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yaml"
DATA_DIR = ROOT / "data"

APPLE_INDEX = DATA_DIR / "apple_index.json"
GOOGLE_INDEX = DATA_DIR / "google_index.json"
REPORT_PATH = DATA_DIR / "report.json"
CANDIDATES_PATH = DATA_DIR / "deletion_candidates.json"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cfg: dict = {}
    if CONFIG_PATH.exists():
        cfg = yaml.safe_load(CONFIG_PATH.read_text()) or {}

    parser = argparse.ArgumentParser(description="Run the full photo-dedupe pipeline")
    parser.add_argument("--db", metavar="PATH", help="Apple Photos library path (default: system library)")
    parser.add_argument("--takeout", metavar="PATH", help="Google Takeout directory (default: config.yaml)")
    parser.add_argument("--threshold", type=int, default=cfg.get("hash_distance_threshold", 5))
    parser.add_argument(
        "--keeper-rule",
        choices=["higher_resolution", "earlier_timestamp"],
        default=cfg.get("keeper_rule", "higher_resolution"),
    )
    parser.add_argument("--skip-apple", action="store_true", help="Reuse existing data/apple_index.json")
    parser.add_argument(
        "--skip-cloud", action="store_true",
        help="Skip iCloud-optimized Apple photos with no local original entirely (don't hash cached previews)",
    )
    parser.add_argument("--skip-google", action="store_true", help="Reuse existing data/google_index.json")
    parser.add_argument("--serve", action="store_true", help="Launch the review UI when the pipeline finishes")
    args = parser.parse_args()

    # Stage 1 — Apple
    if args.skip_apple:
        if not APPLE_INDEX.exists():
            sys.exit(f"--skip-apple set but {APPLE_INDEX} does not exist")
        logger.info("Skipping Apple scan, reusing %s", APPLE_INDEX)
    else:
        logger.info("[1/4] Scanning Apple Photos library...")
        apple_records = apple_scan.scan(db_path=args.db, skip_cloud=args.skip_cloud)
        write_index(apple_records, APPLE_INDEX)
        logger.info("Wrote %d Apple records to %s", len(apple_records), APPLE_INDEX)

    # Stage 2 — Google
    if args.skip_google:
        if not GOOGLE_INDEX.exists():
            sys.exit(f"--skip-google set but {GOOGLE_INDEX} does not exist")
        logger.info("Skipping Google scan, reusing %s", GOOGLE_INDEX)
    else:
        takeout_path = args.takeout or cfg.get("takeout_path")
        if not takeout_path:
            sys.exit("Provide --takeout or set takeout_path in config.yaml")
        logger.info("[2/4] Scanning Google Takeout export at %s...", takeout_path)
        google_records = google_scan.scan(takeout_path)
        write_index(google_records, GOOGLE_INDEX)
        logger.info("Wrote %d Google records to %s", len(google_records), GOOGLE_INDEX)

    # Stage 3 — Crosscheck
    logger.info("[3/4] Cross-checking (threshold=%d, keeper_rule=%s)...", args.threshold, args.keeper_rule)
    apple_records = read_index(APPLE_INDEX)
    google_records = read_index(GOOGLE_INDEX)
    matches = compare.find_duplicates(
        apple_records, google_records, threshold=args.threshold, keeper_rule=args.keeper_rule
    )
    compare.write_report_json(matches, REPORT_PATH)
    logger.info("Found %d duplicate pairs, wrote %s", len(matches), REPORT_PATH)

    # Stage 4 — Prepare deletion candidates
    logger.info("[4/4] Preparing deletion candidates...")
    candidates, skipped = prepare.build_candidates(matches)
    prepare.write_candidates(candidates, skipped, CANDIDATES_PATH)
    logger.info(
        "%d candidates ready for review, %d skipped (Google copy is the better version). Wrote %s",
        len(candidates),
        len(skipped),
        CANDIDATES_PATH,
    )

    if candidates:
        logger.info("Next: python -m review_ui.app  (then open http://127.0.0.1:5000)")
    else:
        logger.info("No deletion candidates found — nothing to review.")

    if args.serve:
        from review_ui.app import main as serve_main
        sys.argv = ["review_ui.app"]
        serve_main()


if __name__ == "__main__":
    main()
