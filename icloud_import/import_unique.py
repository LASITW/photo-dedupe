"""
Find Google Photos that have no matching photo in the Apple/iCloud library
(per the crosscheck report) and import them into Photos.app, so iCloud Photos
picks them up like the rest of the library.

Usage:
    # see what's unique, write a report, no changes to Photos.app
    python -m icloud_import.import_unique

    # actually import into Photos.app (requires Photos.app to be open)
    python -m icloud_import.import_unique --execute
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "data" / "report.json"
GOOGLE_INDEX_PATH = ROOT / "data" / "google_index.json"
OUTPUT_PATH = ROOT / "data" / "unique_google_photos.json"
IMPORT_LOG_PATH = ROOT / "data" / "icloud_import_report.csv"

DEFAULT_ALBUM = "Unique from Google Photos"


def find_unique(google_records: list[dict], matches: list[dict]) -> list[dict]:
    """Google records with no counterpart in the crosscheck report."""
    matched_ids = {m["google_source_id"] for m in matches}
    return [r for r in google_records if r["source_id"] not in matched_ids]


def write_unique_report(unique: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    total_bytes = sum(r["file_size"] for r in unique)
    payload = {
        "total_unique": len(unique),
        "total_bytes": total_bytes,
        "photos": unique,
    }
    path.write_text(json.dumps(payload, indent=2))


def import_to_photos(
    file_paths: list[str],
    album: str = DEFAULT_ALBUM,
    report_path: Path = IMPORT_LOG_PATH,
    dry_run: bool = True,
) -> subprocess.CompletedProcess:
    """
    Shell out to `osxphotos import`, which imports files into the most
    recently opened Photos library (syncs to iCloud Photos if enabled on
    this Mac). --skip-dups uses Photos' fingerprint check so re-running
    this command is safe if some files were already imported.
    """
    cmd = [
        "osxphotos", "import", *file_paths,
        "--album", album,
        "--skip-dups",
        "--report", str(report_path),
        "--verbose",
    ]
    if dry_run:
        cmd.append("--dry-run")

    logger.info("Running osxphotos import on %d file(s) (dry_run=%s)", len(file_paths), dry_run)
    return subprocess.run(cmd, check=False)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(
        description="Find Google-only photos (no Apple/iCloud match) and import them into Photos.app"
    )
    parser.add_argument("--report", default=str(REPORT_PATH))
    parser.add_argument("--google-index", default=str(GOOGLE_INDEX_PATH))
    parser.add_argument("--out", default=str(OUTPUT_PATH))
    parser.add_argument("--album", default=DEFAULT_ALBUM, help="Photos.app album to import into")
    parser.add_argument(
        "--execute", action="store_true",
        help="Actually import into Photos.app (default: dry run only, no changes made)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Only import the first N unique photos (for testing)")
    args = parser.parse_args()

    report_path = Path(args.report)
    google_index_path = Path(args.google_index)
    if not report_path.exists():
        raise SystemExit(f"Report not found: {report_path}\nRun crosscheck/compare.py first.")
    if not google_index_path.exists():
        raise SystemExit(f"Google index not found: {google_index_path}\nRun google_scanner/scan.py first.")

    report = json.loads(report_path.read_text())
    google_records = json.loads(google_index_path.read_text())

    unique = find_unique(google_records, report.get("matches", []))
    out = Path(args.out)
    write_unique_report(unique, out)

    total_gb = sum(r["file_size"] for r in unique) / 1e9
    logger.info(
        "%d of %d Google photos have no Apple/iCloud match (%.2f GB). Wrote %s",
        len(unique), len(google_records), total_gb, out,
    )

    if not unique:
        return

    file_paths = [r["file_path"] for r in unique]
    if args.limit:
        file_paths = file_paths[: args.limit]

    if not args.execute:
        logger.info(
            "Dry run only (osxphotos --dry-run) — no changes made to Photos.app. "
            "Re-run with --execute to actually import %d file(s) into album %r.",
            len(file_paths), args.album,
        )
    import_to_photos(file_paths, album=args.album, dry_run=not args.execute)

    if args.execute:
        logger.info("Import finished. Check %s for per-file results.", IMPORT_LOG_PATH)
        logger.info("If iCloud Photos sync is enabled on this Mac, imported items will upload automatically.")


if __name__ == "__main__":
    main()
