"""
Unit tests for :mod:`coord_parser`.

Covers:

* Evrima format (positive, negative, thousands commas, no commas).
* Legacy ``Lat: / Long: / Alt:`` format.
* Whitespace & mixed line-ending tolerance.
* Noise rejection (debug markers, bare strings, overlong input).
* Sanity bounds (``MAX_ABS_CM``) and the (0,0,0) reject.
* The ``parse()`` alias is exercised alongside ``parse_coords()``.

The gold sample from PROJECT_PLAN.md §1 is included verbatim:
``88,879.526, -288,696.11, 21,112.882`` -> ``(88879.526, -288696.11, 21112.882)``.
"""

from __future__ import annotations

import math
import pytest

from coord_parser import MAX_ABS_CM, parse, parse_coords


# --------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------- #


def _approx(a, b, rel=1e-9, abs_=1e-6):
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_)


def _assert_tuple(got, expected):
    assert got is not None, f"parser returned None; expected {expected}"
    assert len(got) == 3
    for g, e in zip(got, expected):
        assert _approx(g, e), f"got {got}, expected {expected}"


# --------------------------------------------------------------------- #
# Evrima format
# --------------------------------------------------------------------- #


def test_evrima_gold_sample_from_project_plan():
    """PROJECT_PLAN.md §1 canonical example."""
    got = parse_coords("88,879.526, -288,696.11, 21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_evrima_positive_negative_mix():
    got = parse_coords("156,234.789, -89,456.123, 45,678.901")
    _assert_tuple(got, (156234.789, -89456.123, 45678.901))


def test_evrima_all_negative():
    got = parse_coords("-45,123.456, -234,567.890, -12,345.678")
    _assert_tuple(got, (-45123.456, -234567.890, -12345.678))


def test_evrima_no_thousands_separators():
    got = parse_coords("88879.526, -288696.11, 21112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_evrima_extra_whitespace_between_commas():
    got = parse_coords("88,879.526,   -288,696.11,   21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_evrima_integer_only_components():
    got = parse_coords("88879, -288696, 21112")
    _assert_tuple(got, (88879.0, -288696.0, 21112.0))


def test_evrima_unicode_minus():
    got = parse_coords("88,879.526, \u2212288,696.11, 21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_evrima_surrounded_by_text():
    got = parse_coords("Current position: 88,879.526, -288,696.11, 21,112.882 recorded")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


# --------------------------------------------------------------------- #
# Legacy format
# --------------------------------------------------------------------- #


def test_legacy_standard():
    got = parse_coords("Lat: 88,879.526 Long: -288,696.11 Alt: 21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_legacy_uppercase_keywords():
    got = parse_coords("LAT: 88,879.526 LONG: -288,696.11 ALT: 21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_legacy_lowercase_keywords():
    got = parse_coords("lat: 88,879.526 long: -288,696.11 alt: 21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_legacy_no_space_after_colon():
    got = parse_coords("Lat:88,879.526 Long:-288,696.11 Alt:21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


# --------------------------------------------------------------------- #
# Whitespace & line-ending tolerance
# --------------------------------------------------------------------- #


def test_leading_trailing_whitespace():
    got = parse_coords("   88,879.526, -288,696.11, 21,112.882   \n")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_crlf_mixed_line_endings():
    got = parse_coords("\r\n88,879.526, -288,696.11, 21,112.882\r\n")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


def test_legacy_with_cr_separators():
    got = parse_coords("Lat: 88,879.526\r\nLong: -288,696.11\r\nAlt: 21,112.882")
    _assert_tuple(got, (88879.526, -288696.11, 21112.882))


# --------------------------------------------------------------------- #
# Rejection cases
# --------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "junk",
    [
        "",
        "   ",
        "hello world",
        "[DEBUG] 88,879.526, -288,696.11, 21,112.882",
        "[ERROR] something broke",
        "DevTools listening on ws://127.0.0.1:9222",
        "USB: Device attached",
        "WARNING: Low memory",
        "Created TensorFlow Lite XNNPACK delegate",
        "0, 0, 0",
        "0.0, 0.0",
        "0,0",
        "just some prose about the number 42",
    ],
)
def test_rejects_junk_and_zero(junk):
    assert parse_coords(junk) is None


def test_rejects_overlong_input():
    blob = "x" * 600 + " 88,879.526, -288,696.11, 21,112.882"
    assert parse_coords(blob) is None


def test_rejects_out_of_range_coords():
    # 10 million cm >> MAX_ABS_CM (2e6)
    assert parse_coords("10,000,000.0, 100.0, 100.0") is None


def test_rejects_non_string_input():
    # defensive — parser should tolerate accidental None / int inputs
    assert parse_coords(None) is None  # type: ignore[arg-type]
    assert parse_coords(12345) is None  # type: ignore[arg-type]


# --------------------------------------------------------------------- #
# Return-type + alias contract
# --------------------------------------------------------------------- #


def test_returns_floats_not_strings():
    got = parse_coords("88,879.526, -288,696.11, 21,112.882")
    assert got is not None
    for v in got:
        assert isinstance(v, float)


def test_parse_alias_matches_parse_coords():
    s = "88,879.526, -288,696.11, 21,112.882"
    assert parse(s) == parse_coords(s)


def test_max_abs_cm_constant_exposed():
    assert MAX_ABS_CM >= 1_000_000
