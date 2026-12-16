from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional, Tuple


@dataclass
class PhotoRecord:
    source: str          # "apple" | "google"
    source_id: str       # UUID (apple) or relative path (google)
    file_path: str       # absolute path on disk
    timestamp: Optional[str]             # ISO 8601 or None
    gps: Optional[Tuple[float, float]]   # (lat, lon) or None
    width: int
    height: int
    file_size: int       # bytes
    phash: str           # 16-char hex perceptual hash
    from_preview: bool = False   # True if phash/file_size came from a cached preview, not the full original
    source_url: Optional[str] = None   # direct web URL to the item (Google Takeout sidecars only)


def write_index(records: list[PhotoRecord], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = []
    for r in records:
        d = asdict(r)
        if d["gps"] is not None:
            d["gps"] = list(d["gps"])
        payload.append(d)
    path.write_text(json.dumps(payload, indent=2))


def read_index(path: Path) -> list[PhotoRecord]:
    raw = json.loads(path.read_text())
    records = []
    for d in raw:
        if d["gps"] is not None:
            d["gps"] = tuple(d["gps"])
        records.append(PhotoRecord(**d))
    return records
