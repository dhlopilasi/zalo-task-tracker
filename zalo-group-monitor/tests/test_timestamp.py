from src.processing.normalizer import normalize_timestamp


def test_timestamp_normalizes_to_vietnam():
    result = normalize_timestamp("2026-12-04T12:00:00+07:00")
    assert "+07:00" in result
