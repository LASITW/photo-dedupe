"""
Tests for crosscheck/compare.py using synthetic PhotoRecord data.
No real Photos library or Takeout export is needed.
"""
import json
import tempfile
from pathlib import Path

import pytest

from shared.schema import PhotoRecord, write_index
from crosscheck.compare import find_duplicates, write_report_json, write_report_csv


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _record(source, source_id, phash, width=3000, height=4000, ts=None):
    return PhotoRecord(
        source=source,
        source_id=source_id,
        file_path=f"/fake/{source}/{source_id}.jpg",
        timestamp=ts,
        gps=None,
        width=width,
        height=height,
        file_size=1_000_000,
        phash=phash,
    )


# A valid 64-bit pHash is 16 hex chars (8 bytes).
# We craft hashes that differ by known Hamming distances.

# Base hash (all zeros)
HASH_A = "0000000000000000"
# Differs from A by 1 bit  (flip LSB of last byte)
HASH_A1 = "0000000000000001"
# Differs from A by 8 bits (flip last byte entirely)
HASH_A8 = "00000000000000ff"
# Differs from A by 16 bits (flip last 2 bytes)
HASH_A16 = "000000000000ffff"
# Completely different hash
HASH_B = "ffffffffffffffff"
# Differs from A by 1 bit, but the flipped bit is the MSB of the top byte:
# numeric prefix jumps from 0x00 to 0x80, which a naive "prefix +/- 1" bucket
# search would treat as unrelated even though the true Hamming distance is 1.
HASH_A_MSB_FLIP = "8000000000000000"


# ---------------------------------------------------------------------------
# find_duplicates tests
# ---------------------------------------------------------------------------

def test_exact_match():
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_A)]
    matches = find_duplicates(apple, google, threshold=5)
    assert len(matches) == 1
    assert matches[0]["hamming_distance"] == 0


def test_near_match_within_threshold():
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_A1)]
    matches = find_duplicates(apple, google, threshold=5)
    assert len(matches) == 1
    assert matches[0]["hamming_distance"] == 1


def test_near_match_at_threshold_boundary():
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_A8)]
    # distance == 8, threshold == 5 → no match
    matches = find_duplicates(apple, google, threshold=5)
    assert len(matches) == 0
    # distance == 8, threshold == 8 → match
    matches = find_duplicates(apple, google, threshold=8)
    assert len(matches) == 1


def test_no_match_different_hashes():
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_B)]
    matches = find_duplicates(apple, google, threshold=10)
    # HASH_A vs HASH_B differ in all 64 bits → distance == 64
    assert len(matches) == 0


def test_multiple_matches_sorted_by_distance():
    apple = [
        _record("apple", "a1", HASH_A),
        _record("apple", "a2", HASH_A),
    ]
    google = [
        _record("google", "g1", HASH_A8),   # distance 8 from a1 and a2
        _record("google", "g2", HASH_A1),   # distance 1 from a1 and a2
    ]
    matches = find_duplicates(apple, google, threshold=10)
    distances = [m["hamming_distance"] for m in matches]
    assert distances == sorted(distances), "matches must be sorted by ascending distance"


def test_near_match_with_top_bit_flip_not_missed():
    # Regression test: a single bit flip at the top of the hash must still be
    # found even though it makes the hex prefix jump from 0x00 to 0x80.
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_A_MSB_FLIP)]
    matches = find_duplicates(apple, google, threshold=5)
    assert len(matches) == 1
    assert matches[0]["hamming_distance"] == 1


def test_empty_inputs():
    assert find_duplicates([], [], threshold=5) == []
    assert find_duplicates([_record("apple", "a1", HASH_A)], [], threshold=5) == []
    assert find_duplicates([], [_record("google", "g1", HASH_A)], threshold=5) == []


# ---------------------------------------------------------------------------
# Keeper selection tests
# ---------------------------------------------------------------------------

def test_keeper_higher_resolution_wins():
    apple = [_record("apple", "a1", HASH_A, width=4000, height=3000)]
    google = [_record("google", "g1", HASH_A, width=2000, height=1500)]
    matches = find_duplicates(apple, google, threshold=0)
    assert matches[0]["suggested_keeper_source"] == "apple"


def test_keeper_google_wins_when_higher_res():
    apple = [_record("apple", "a1", HASH_A, width=1000, height=1000)]
    google = [_record("google", "g1", HASH_A, width=3000, height=3000)]
    matches = find_duplicates(apple, google, threshold=0)
    assert matches[0]["suggested_keeper_source"] == "google"


def test_keeper_tie_broken_by_earlier_timestamp():
    apple = [_record("apple", "a1", HASH_A, ts="2020-01-01T00:00:00")]
    google = [_record("google", "g1", HASH_A, ts="2021-06-15T10:00:00")]
    matches = find_duplicates(apple, google, threshold=0)
    assert matches[0]["suggested_keeper_source"] == "apple"


def test_keeper_tie_broken_google_earlier():
    apple = [_record("apple", "a1", HASH_A, ts="2022-03-10T00:00:00")]
    google = [_record("google", "g1", HASH_A, ts="2020-01-01T00:00:00")]
    matches = find_duplicates(apple, google, threshold=0)
    assert matches[0]["suggested_keeper_source"] == "google"


def test_keeper_rule_earlier_timestamp_ignores_resolution():
    # Apple has lower resolution but is older — earlier_timestamp rule
    # should keep apple despite higher_resolution rule normally picking google.
    apple = [_record("apple", "a1", HASH_A, width=1000, height=1000, ts="2020-01-01T00:00:00")]
    google = [_record("google", "g1", HASH_A, width=4000, height=4000, ts="2022-01-01T00:00:00")]
    matches = find_duplicates(apple, google, threshold=0, keeper_rule="earlier_timestamp")
    assert matches[0]["suggested_keeper_source"] == "apple"


def test_keeper_rule_defaults_to_higher_resolution():
    apple = [_record("apple", "a1", HASH_A, width=1000, height=1000, ts="2020-01-01T00:00:00")]
    google = [_record("google", "g1", HASH_A, width=4000, height=4000, ts="2022-01-01T00:00:00")]
    matches = find_duplicates(apple, google, threshold=0)
    assert matches[0]["suggested_keeper_source"] == "google"


# ---------------------------------------------------------------------------
# Report output tests
# ---------------------------------------------------------------------------

def test_write_report_json():
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_A)]
    matches = find_duplicates(apple, google, threshold=0)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.json"
        write_report_json(matches, out)
        data = json.loads(out.read_text())
    assert data["total_duplicates"] == 1
    assert len(data["matches"]) == 1


def test_write_report_csv():
    apple = [_record("apple", "a1", HASH_A)]
    google = [_record("google", "g1", HASH_A)]
    matches = find_duplicates(apple, google, threshold=0)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.csv"
        write_report_csv(matches, out)
        content = out.read_text()
    assert "apple_source_id" in content
    assert "a1" in content


def test_write_report_csv_empty():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.csv"
        write_report_csv([], out)
        assert out.read_text() == ""
