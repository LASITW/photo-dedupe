"""
Find Google Photos that have no matching photo in the Apple/iCloud library
(per the crosscheck report) and import them into Photos.app, so iCloud Photos
picks them up like the rest of the library.

Imports go through AppleScript automation (Photos.app itself does the disk
access), not `osxphotos import` — that avoids needing Full Disk Access for
whatever process runs this script. The first run will prompt once for
permission to let this process control Photos.app.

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
IMPORT_LOG_PATH = ROOT / "data" / "icloud_import_report.json"

DEFAULT_ALBUM = "Unique from Google Photos"
DEFAULT_BATCH_SIZE = 150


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


def _quote_posix_path(path: str) -> str:
    escaped = path.replace("\\", "\\\\").replace('"', '\\"')
    return f'POSIX file "{escaped}"'


def _run_applescript(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(["osascript", "-"], input=script, text=True, capture_output=True)


def import_to_photos(
    file_paths: list[str],
    album: str = DEFAULT_ALBUM,
    dry_run: bool = True,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> tuple[int, int]:
    """
    Import files into Photos.app via AppleScript automation. Photos.app does
    its own disk access, so this only needs a one-time "allow this process
    to control Photos" permission prompt — no Full Disk Access required.
    Files are imported in batches to keep each AppleEvent a reasonable size.
    Returns (imported_count, failed_count).
    """
    if dry_run:
        logger.info("Dry run: would import %d file(s) into album %r via AppleScript", len(file_paths), album)
        return len(file_paths), 0

    ensure_album_script = f'''
    tell application "Photos"
        activate
        if not (exists container "{album}") then
            make new album named "{album}"
        end if
    end tell
    '''
    result = _run_applescript(ensure_album_script)
    if result.returncode != 0:
        raise RuntimeError(f"Failed to create/find album {album!r}: {result.stderr.strip()}")

    imported = 0
    failed = 0
    for i in range(0, len(file_paths), batch_size):
        batch = file_paths[i : i + batch_size]
        file_list = ", ".join(_quote_posix_path(p) for p in batch)
        script = f'''
        tell application "Photos"
            import {{{file_list}}} into container "{album}" skip check duplicates true
        end tell
        '''
        result = _run_applescript(script)
        if result.returncode == 0:
            imported += len(batch)
            logger.info("Imported %d/%d", min(i + batch_size, len(file_paths)), len(file_paths))
        else:
            failed += len(batch)
            logger.error("Batch %d-%d failed: %s", i + 1, i + len(batch), result.stderr.strip())

    return imported, failed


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
            "Dry run only — no changes made to Photos.app. "
            "Re-run with --execute to actually import %d file(s) into album %r.",
            len(file_paths), args.album,
        )

    imported, failed = import_to_photos(file_paths, album=args.album, dry_run=not args.execute)
    IMPORT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    IMPORT_LOG_PATH.write_text(json.dumps(
        {"album": args.album, "imported": imported, "failed": failed, "dry_run": not args.execute}, indent=2
    ))

    if args.execute:
        logger.info("Imported %d file(s), %d failed. Wrote %s", imported, failed, IMPORT_LOG_PATH)
        logger.info("If iCloud Photos sync is enabled on this Mac, imported items will upload automatically.")


if __name__ == "__main__":
    main()
