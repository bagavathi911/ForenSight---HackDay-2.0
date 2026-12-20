import pytest

from services.comparison_service import (EXACT, NEAR, NO_MATCH, POTENTIAL, Thresholds, classify,
                                         compare_hashes, validate_thresholds)

T = Thresholds(high=5, potential=10)


def row(sha="a", p="0" * 16, d="0" * 16):
    return {"sha256": sha, "phash": p, "dhash": d}


def test_exact_when_sha_matches():
    assert classify(True, 0, 0, T) == EXACT


@pytest.mark.parametrize("p,d,expected", [
    (0, 0, NEAR), (5, 5, NEAR), (6, 6, POTENTIAL), (10, 10, POTENTIAL), (11, 11, NO_MATCH),
    (2, 9, NEAR),        # mean 5.5 -> potential
])
def test_distance_classification(p, d, expected):
    if (p, d) == (2, 9):
        expected = POTENTIAL
    assert classify(False, p, d, T) == expected


def test_thresholds_are_configurable():
    assert classify(False, 8, 8, Thresholds(10, 20)) == NEAR
    assert classify(False, 8, 8, Thresholds(2, 4)) == NO_MATCH


def test_invalid_thresholds_rejected():
    with pytest.raises(ValueError):
        validate_thresholds(Thresholds(10, 5))
    with pytest.raises(ValueError):
        validate_thresholds(Thresholds(5, 99))


def test_compare_hashes_result_shape():
    r = compare_hashes(row("a"), row("a"), T)
    assert r["sha256_match"] is True and r["classification"] == EXACT and r["similarity_score"] == 100.0
    r = compare_hashes(row("a", "0" * 16), row("b", "0" * 15 + "f"), T)
    assert r["sha256_match"] is False and r["phash_distance"] == 4


def test_comparison_is_symmetric():
    a, b = row("a", "0" * 16, "f" * 16), row("b", "f" * 16, "0" * 16)
    assert compare_hashes(a, b, T) == compare_hashes(b, a, T)
