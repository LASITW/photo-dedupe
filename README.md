# photo-dedupe

Find duplicate photos between your **Apple Photos library** and a **Google Photos Takeout export**, using perceptual hashing so near-identical images (different compression, minor edits) are caught too.

> **Dry-run only.** This tool never deletes or modifies anything. It produces an index and a report; what you do with that report is up to you.

---

## How it works

```mermaid
flowchart LR
    subgraph Sources
        A[Apple Photos library\nlocal originals +\ncached iCloud previews]
        B[Google Takeout export\nGoogle Photos]
    end

    subgraph "Stage 1-2 — Scan"
        A -->|"osxphotos + pHash\n(HEIC via pillow-heif)"| AI[data/apple_index.json]
        B -->|"pHash\n(HEIC via pillow-heif)"| GI[data/google_index.json]
    end

    subgraph "Stage 3 — Cross-check"
        AI --> CC[crosscheck.compare\nmulti-index hash bucketing\n+ exact Hamming distance]
        GI --> CC
        CC --> R[data/report.json\nmatched pairs + suggested keeper]
    end

    subgraph "Stage 4 — Prepare"
        R --> P[cloud_delete.prepare\nsplit candidates vs skipped]
        P --> DC[data/deletion_candidates.json]
    end

    subgraph "Stage 5 — Review"
        DC --> UI[review_ui\nlocal Flask app\napprove/reject each pair]
        UI --> DD[data/deletion_decisions.json]
    end

    DD -.->|manual, guided by you| M[(photos.google.com\nactual deletion)]
```

Each scanner walks its source, computes a perceptual hash (pHash) for every image, and writes a JSON index of `PhotoRecord` objects — including iCloud-optimized Apple photos, hashed from Photos.app's locally cached preview so nothing needs to be downloaded from iCloud first (the true resolution is still pulled from the Photos database, so the resolution-based keeper rule stays accurate). The crosscheck stage loads both indexes and finds pairs whose hashes are within a configurable Hamming distance. Nothing after Stage 3 modifies your libraries — Stage 5 only records your approve/reject decisions; actual deletion always happens manually, by you, in the real Google Photos UI.

---

## Why Hamming distance?

A perceptual hash (pHash) doesn't try to identify an image exactly — it summarizes what an image *looks like* as a fixed-length bit string (64 bits here), such that visually similar images produce similar bit strings. Two photos that are pixel-for-pixel identical will usually hash to the same 64 bits, but two photos that are the *same shot* saved through different pipelines — Apple's HEIC export vs. Google's re-encoded JPEG, one resized, one recompressed, one with slightly different EXIF-driven rotation — will not hash to exactly the same bits. They'll hash to *close* bits.

**Hamming distance** — the number of bit positions where two equal-length bit strings differ — is the natural way to measure "how close." Comparing hashes with `==` would only catch byte-for-byte identical files (the same problem a plain checksum already solves, badly, since two copies re-encoded differently never checksum-match even when they're visibly the same photo). Comparing with Hamming distance lets the tool say "these two hashes differ in only 3 of 64 bits — almost certainly the same photo, just re-encoded" instead of missing it entirely.

The `hash_distance_threshold` in `config.yaml` is the dial on that tolerance:
- **0** — exact hash match only (misses any compression/edit differences)
- **5** (default) — tolerates minor recompression/resizing artifacts, low false-positive risk
- **10+** — catches more aggressive edits/crops, but starts risking false positives (two *different* but visually similar photos, e.g. near-identical burst shots, matching by coincidence)

This is also why the crosscheck stage can't just do an exact-match dictionary lookup the way you would for file checksums — it has to search for hashes *within a bit-distance*, which is a fundamentally different (and more expensive) problem than exact lookup. That's what the multi-index hash bucketing in `crosscheck/compare.py` is for: it splits each hash into `threshold + 1` chunks and buckets by exact chunk value, so — by the pigeonhole principle — any pair within the Hamming distance threshold is guaranteed to share at least one exact chunk, letting the search stay fast without silently missing true matches.

---

## Setup

```bash
cd photo-dedupe
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**macOS only** — `osxphotos` talks directly to the Apple Photos SQLite database, so the Apple scanner only runs on macOS with Photos installed.

---

## Configuration

Edit `config.yaml` before running:

```yaml
takeout_path: ~/Downloads/Takeout/Google Photos   # path to your extracted Takeout
hash_distance_threshold: 5                         # 0 = exact match only, 10 = loose
keeper_rule: higher_resolution                     # or: earlier_timestamp
```

You'll also need a Google Takeout export before running Stage 2 — see [Stage 2](#stage-2--scan-google-takeout) below for how to create one.

---

## Quick start (run everything with one script)

`run_pipeline.py` runs Stages 1–4 in sequence: scan Apple Photos, scan the Google Takeout export, cross-check, and prepare deletion candidates.

```bash
source .venv/bin/activate

# first run — scans both sources from scratch
python run_pipeline.py --takeout ~/Downloads/Takeout/Google\ Photos

# re-run crosscheck/prepare only, reusing existing indexes (fast iteration on threshold/keeper-rule)
python run_pipeline.py --skip-apple --skip-google --threshold 8

# run the pipeline and launch the review UI immediately after
python run_pipeline.py --serve
```

Flags: `--db` (Apple library path), `--takeout`, `--threshold`, `--keeper-rule`, `--skip-apple`, `--skip-google`, `--serve`. All default to `config.yaml` values where applicable. Output lands in `data/apple_index.json`, `data/google_index.json`, `data/report.json`, `data/deletion_candidates.json` — same files each individual stage below produces.

Prefer running stages individually if you want to inspect intermediate output or use CSV format — the sections below cover each one.

---

## Stage 1 — Scan Apple Photos

```bash
python -m apple_scanner.scan
# or point at a specific library:
python -m apple_scanner.scan --db /Volumes/External/Photos.photoslibrary
```

Output: `data/apple_index.json`

---

## Stage 2 — Scan Google Takeout

First, export your library:
1. Go to [takeout.google.com](https://takeout.google.com/)
2. Select **Google Photos** only → create export
3. Download and extract the zip somewhere on disk
4. Set `takeout_path` in `config.yaml` (or pass `--takeout`)

```bash
python -m google_scanner.scan
# or override path:
python -m google_scanner.scan --takeout ~/Downloads/Takeout/Google\ Photos
```

Output: `data/google_index.json`

> **Limitation:** Google Photos has no public live-sync API for library access, so a manual Takeout export is the only reliable way to get a full local copy. The export can take minutes to hours depending on library size.

---

## Stage 3 — Cross-check

```bash
python -m crosscheck.compare
# CSV output:
python -m crosscheck.compare --format csv --out data/report.csv
# Custom threshold:
python -m crosscheck.compare --threshold 8
```

Output: `data/report.json` (or `.csv`) listing every matched pair sorted by Hamming distance, plus a `suggested_keeper_source_id` for each pair.

The `keeper_rule` in `config.yaml` (or `--keeper-rule`) controls which side wins: `higher_resolution` (default, ties broken by earlier timestamp) or `earlier_timestamp` (always keep the older file).

---

## Stage 4 — Prepare cloud deletion candidates (optional)

```bash
python -m cloud_delete.prepare
```

Reads `data/report.json` and splits matches into:
- **candidates** — Apple already keeps an equal-or-better copy, so the Google-side duplicate is safe to delete
- **skipped** — Google's copy is the suggested keeper (better resolution), left out so nothing better gets deleted

Output: `data/deletion_candidates.json`.

> **No API-based auto-delete.** Google removed the ability for third-party apps to list, search, or delete arbitrary existing Google Photos library items back in 2025 — the Library API is now restricted to content the app itself uploaded, and there was never a `mediaItems.delete` endpoint to begin with. Actual deletion has to go through the real photos.google.com UI, matching each candidate by filename/date and visually confirming before removing it. Items go to Google's trash (60-day recovery window), not permanent deletion.

---

## Stage 5 — Review UI (approve/reject before deleting anything)

```bash
python -m review_ui.app
# then open http://127.0.0.1:5000
```

A local, single-page review flow: shows the Apple copy (kept) next to the Google copy (candidate for deletion) with resolution/date/filename, one pair at a time. Click **Delete from Google Photos** or **Keep both, skip** for each. Nothing is deleted here — decisions are saved to `data/deletion_decisions.json`, and `/summary` shows the running tally plus a list of everything approved so far.

Only items marked `approved` here should ever be acted on in the (manual/guided) deletion step — rejected and pending items are never touched.

---

## Running tests

```bash
pytest tests/ -v
```

Tests use synthetic `PhotoRecord` data — no Apple Photos library or Takeout export required.

---

## Data directory

`data/` is gitignored. Nothing in it is ever sent anywhere.

---

## Project structure

```
photo-dedupe/
├── run_pipeline.py           # Quick start: runs stages 1-4 in sequence
├── shared/schema.py          # PhotoRecord dataclass + JSON helpers
├── apple_scanner/scan.py     # Stage 1: Apple Photos → index
├── google_scanner/scan.py    # Stage 2: Google Takeout → index
├── crosscheck/compare.py     # Stage 3: compare indexes → report
├── cloud_delete/prepare.py   # Stage 4: report → reviewable deletion candidates
├── review_ui/app.py          # Stage 5: local approve/reject UI (Flask)
├── data/                     # output files (gitignored)
├── tests/                    # pytest suite (no real data needed)
├── config.yaml
└── requirements.txt
```
