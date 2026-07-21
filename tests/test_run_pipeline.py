import json
import sys

import pytest

import run_pipeline
from shared.schema import PhotoRecord, write_index


def _record(source, source_id, phash="0000000000000000"):
    return PhotoRecord(
        source=source,
        source_id=source_id,
        file_path=f"/fake/{source}/{source_id}.jpg",
        timestamp="2023-06-01T12:00:00",
        gps=None,
        width=4000 if source == "apple" else 2000,
        height=3000 if source == "apple" else 1500,
        file_size=1_000_000,
        phash=phash,
    )


def test_skip_apple_without_index_exits(tmp_path, monkeypatch):
    monkeypatch.setattr(run_pipeline, "APPLE_INDEX", tmp_path / "apple_index.json")
    monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--skip-apple", "--skip-google"])
    with pytest.raises(SystemExit):
        run_pipeline.main()


def test_skip_google_without_index_exits(tmp_path, monkeypatch):
    apple_index = tmp_path / "apple_index.json"
    write_index([_record("apple", "a1")], apple_index)
    monkeypatch.setattr(run_pipeline, "APPLE_INDEX", apple_index)
    monkeypatch.setattr(run_pipeline, "GOOGLE_INDEX", tmp_path / "google_index.json")
    monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--skip-apple", "--skip-google"])
    with pytest.raises(SystemExit):
        run_pipeline.main()


def test_missing_takeout_path_exits(tmp_path, monkeypatch):
    apple_index = tmp_path / "apple_index.json"
    write_index([_record("apple", "a1")], apple_index)
    monkeypatch.setattr(run_pipeline, "APPLE_INDEX", apple_index)
    monkeypatch.setattr(run_pipeline, "CONFIG_PATH", tmp_path / "nonexistent.yaml")
    monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--skip-apple"])
    with pytest.raises(SystemExit):
        run_pipeline.main()


def test_skip_both_runs_crosscheck_and_prepare(tmp_path, monkeypatch):
    apple_index = tmp_path / "apple_index.json"
    google_index = tmp_path / "google_index.json"
    report_path = tmp_path / "report.json"
    candidates_path = tmp_path / "deletion_candidates.json"

    write_index([_record("apple", "a1", phash="0000000000000000")], apple_index)
    write_index([_record("google", "g1", phash="0000000000000000")], google_index)

    monkeypatch.setattr(run_pipeline, "APPLE_INDEX", apple_index)
    monkeypatch.setattr(run_pipeline, "GOOGLE_INDEX", google_index)
    monkeypatch.setattr(run_pipeline, "REPORT_PATH", report_path)
    monkeypatch.setattr(run_pipeline, "CANDIDATES_PATH", candidates_path)
    monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--skip-apple", "--skip-google"])

    run_pipeline.main()

    report = json.loads(report_path.read_text())
    assert report["total_duplicates"] == 1

    candidates = json.loads(candidates_path.read_text())
    # Apple has higher resolution -> is the keeper -> google copy is a deletion candidate
    assert candidates["total_candidates"] == 1
    assert candidates["candidates"][0]["google_source_id"] == "g1"
