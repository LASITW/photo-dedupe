"""
Turn a crosscheck report into a reviewable list of Google Photos duplicates
that are safe to delete from the cloud (i.e. Apple Photos already keeps an
equal-or-better copy).

Usage:
    python -m cloud_delete.prepare
    python -m cloud_delete.prepare --report data/report.json --out data/deletion_candidates.json
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

REPORT_PATH = Path(__file__).resolve().parents[1] / "data" / "report.json"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "deletion_candidates.json"


def build_candidates(matches: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    Split matches into (candidates, skipped).

    candidates: Google copy is redundant (Apple is the suggested keeper) —
                safe to delete from Google Photos.
    skipped:    Google copy is the suggested keeper — deleting it would lose
                the better version, so these are left for manual review.
    """
    candidates = []
    skipped = []

    for m in matches:
        filename = Path(m["google_source_id"]).name
        date = (m["google_timestamp"] or "")[:10] or None

        entry = {
            "google_source_id": m["google_source_id"],
            "google_file_path": m["google_file_path"],
            "google_filename": filename,
            "google_timestamp": m["google_timestamp"],
            "google_date": date,
            "google_resolution": m["google_resolution"],
            "google_url": m.get("google_url"),
            "apple_file_path": m["apple_file_path"],
            "apple_timestamp": m["apple_timestamp"],
            "apple_resolution": m["apple_resolution"],
            "hamming_distance": m["hamming_distance"],
        }

        if m["suggested_keeper_source"] == "apple":
            candidates.append(entry)
        else:
            entry["reason"] = "google copy is higher quality / suggested keeper"
            skipped.append(entry)

    return candidates, skipped


def write_candidates(candidates: list[dict], skipped: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "total_candidates": len(candidates),
        "total_skipped": len(skipped),
        "candidates": candidates,
        "skipped": skipped,
    }
    path.write_text(json.dumps(payload, indent=2))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(
        description="Build a reviewable list of Google Photos duplicates safe to delete"
    )
    parser.add_argument("--report", default=str(REPORT_PATH))
    parser.add_argument("--out", default=str(OUTPUT_PATH))
    args = parser.parse_args()

    report_path = Path(args.report)
    if not report_path.exists():
        raise SystemExit(f"Report not found: {report_path}\nRun crosscheck/compare.py first.")

    data = json.loads(report_path.read_text())
    matches = data.get("matches", [])

    candidates, skipped = build_candidates(matches)
    out = Path(args.out)
    write_candidates(candidates, skipped, out)

    logger.info(
        "%d candidates ready for deletion review, %d skipped (Google copy is the better version)",
        len(candidates),
        len(skipped),
    )
    logger.info("Wrote %s", out)
    logger.info("Review this file before approving any deletion.")


if __name__ == "__main__":
    main()
