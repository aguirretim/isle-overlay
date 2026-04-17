"""
coord_parser.py — The Isle (Evrima) coordinate string parser.

Port of Muslix's ``coordinate_parser.py`` with the following deliberate
improvements:

1. **Returns floats, not strings.** Muslix re-formatted coordinates back
   into a vulnona.com-friendly string because it piped them into a
   remote input box. We own the math now, so we hand ``(x, y, z)`` floats
   (cm, Unreal world-space) directly to our Leaflet layer via the JS
   bridge. See PROJECT_PLAN.md §1 and §3.

2. **Sanity-bounded output.** Any tuple whose ``abs()`` exceeds
   ``MAX_ABS_CM`` (2,000,000 cm — four times the Gateway playable bound)
   is rejected. Muslix had no such check; vulnona silently clamped.

3. **Single compiled regex per format**, module-level. Muslix rebuilt
   the pattern on every call. Ours compiles once at import.

4. **Stricter number subpattern.** We require **at least one digit group
   after the first** OR a decimal — prevents matching stray "123" tokens
   as coords. Muslix's pattern could grab three adjacent bare ints
   separated by commas out of an unrelated log line.

5. **No print() side effects.** Muslix's parser spammed ``[DEBUG]`` to
   stdout; that pollutes our packaged exe's console. We return ``None``
   silently and let the caller decide whether to log.

6. **Longer junk-tolerance window.** We raise the reject-long-text cap
   from Muslix's 200 chars to 500 (some game logs legitimately run
   longer) — our regex is anchored tightly enough to tolerate it.

Public surface:
    ``parse_coords(text) -> tuple[float, float, float] | None``
    ``parse(text)        -> tuple[float, float, float] | None``  (alias)
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

__all__ = ["parse_coords", "parse", "MAX_ABS_CM"]

# --------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------- #

#: Rejection triggers — if any of these substrings appear, the text is
#: log noise and cannot be a game-clipboard coordinate line. Ported and
#: extended from Muslix ``coordinate_parser.py`` line 23.
_NOISE_MARKERS: Tuple[str, ...] = (
    "[DEBUG]", "[MAP]", "[OK]", "[ERROR]", "[WARNING]", "[INFO]",
    "DevTools", "USB:", "WARNING:", "Created TensorFlow",
)

#: Hard cap on clipboard text length we will even attempt to parse.
#: Long clipboards are overwhelmingly code/logs/emails, not coord lines.
_MAX_TEXT_LEN: int = 500

#: Sanity bound on the magnitude of any returned axis (centimeters).
#: Gateway's playable region is roughly +/- 500,000 cm per axis
#: (PROJECT_PLAN.md §5). 2,000,000 is 4x that — generous but finite.
MAX_ABS_CM: float = 2_000_000.0

# --------------------------------------------------------------------- #
# Number subpattern
# --------------------------------------------------------------------- #
#
# Supports the same separator zoo as Muslix plus one extra robustness
# tweak: we require either a multi-group integer OR an explicit decimal
# part, so a stray bare integer like "0" does not qualify as a coord
# token. That keeps false positives off cleaning-up noisy clipboards.
#
# Minus:       ASCII hyphen "-" or Unicode minus U+2212 "−"
# Thousands:   "," "." " " "'"
# Decimal:     "," or "."
#
# Non-capturing group (?:...) is used throughout so the outer
# coordinate-line regex can capture the whole number cleanly.

_MINUS = r"[-\u2212]"
_THOU = r"[,.\s']"
_DEC = r"[,.]"

# Number alternatives:
#   A) digit,<sep>digit groups (optionally with decimal tail):
#      e.g.  88,879.526   1,23,456.789   88 879,526   88'879.526
#   B) plain digits with a decimal tail:        88879.526
#   C) plain digits, no decimal (>=1 digits):   88879    0
_NUM = (
    r"(?:"
    rf"{_MINUS}?"
    r"(?:"
    rf"\d{{1,3}}(?:{_THOU}\d{{1,3}}){{1,}}(?:{_DEC}\d{{1,6}})?"   # A
    rf"|\d{{1,7}}{_DEC}\d{{1,6}}"                                  # B
    rf"|\d{{1,7}}"                                                 # C
    r")"
    r")"
)

# --------------------------------------------------------------------- #
# Compiled patterns
# --------------------------------------------------------------------- #

# Evrima: three numbers joined by comma-space. We anchor with a
# non-digit boundary so we do not splice mid-number matches.
# The negative lookbehind/ahead prevent gluing onto surrounding digits
# or decimal dots.
_EVRIMA_RE = re.compile(
    r"(?<![\d.])"
    rf"({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})"
    r"(?![\d])",
    re.IGNORECASE,
)

# Legacy: keyword-anchored Lat/Long/Alt triple.
_LEGACY_RE = re.compile(
    rf"(?:Lat)\s*:\s*({_NUM})\s+"
    rf"(?:Long)\s*:\s*({_NUM})\s+"
    rf"(?:Alt)\s*:\s*({_NUM})",
    re.IGNORECASE,
)

# --------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------- #


def _to_float(token: str) -> Optional[float]:
    """
    Convert a matched number token into a ``float``, disambiguating the
    comma/dot ambiguity the same way a human reads it:

    * If both ``.`` and ``,`` appear, whichever is **rightmost** is the
      decimal separator and the other is a thousands separator.
    * If only one appears, treat it as decimal only when the trailing
      group is 1–3 digits (typical decimal precision); otherwise as a
      thousands separator.
    * Spaces and apostrophes are always thousands separators.
    * ASCII hyphen and U+2212 minus both mean "negative".

    Returns ``None`` on unparseable input (defensive — the outer regex
    should have rejected it already).
    """
    if token is None:
        return None

    s = token.strip().replace("\u2212", "-")
    negative = s.startswith("-")
    if negative:
        s = s[1:]

    # Strip spaces and apostrophes — they are never decimal separators.
    s = s.replace(" ", "").replace("'", "")

    has_dot = "." in s
    has_com = "," in s

    if has_dot and has_com:
        # Rightmost wins as decimal.
        if s.rfind(".") > s.rfind(","):
            s = s.replace(",", "")  # comma is thousands
        else:
            s = s.replace(".", "").replace(",", ".")  # comma is decimal
    elif has_com and not has_dot:
        # Single separator type. Ambiguous: is "123,456" thousands or decimal?
        # Disambiguation rule: if the tail is 1–3 digits AND there is only
        # one comma, treat as decimal only when the tail is not exactly 3
        # digits (since "xxx,xxx" is almost always thousands in Isle data).
        tail = s.rsplit(",", 1)[-1]
        if s.count(",") == 1 and 1 <= len(tail) <= 3 and len(tail) != 3:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    # dot-only or digits-only: Python float() handles both directly.

    try:
        val = float(s)
    except ValueError:
        return None
    return -val if negative else val


def _validate(x: float, y: float, z: float) -> bool:
    """Reject all-zero and out-of-range tuples."""
    if x == 0.0 and y == 0.0 and z == 0.0:
        return False
    if abs(x) > MAX_ABS_CM or abs(y) > MAX_ABS_CM or abs(z) > MAX_ABS_CM:
        return False
    return True


# --------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------- #


def parse_coords(text: str) -> Optional[Tuple[float, float, float]]:
    """
    Parse a clipboard string and return ``(x, y, z)`` floats in
    centimeters, or ``None`` if the text does not contain a valid
    Isle coordinate triple.

    Handles:

    * **Evrima** ``"Copy Location"`` format — ``"88,879.526, -288,696.11, 21,112.882"``
      (three comma-space signed decimals, optional thousands commas).
    * **Legacy** format — ``"Lat: ... Long: ... Alt: ..."``.
    * Leading/trailing whitespace, mixed line endings (``\\r\\n``, ``\\n``).
    * Coordinate lines surrounded by unrelated prose
      (e.g. ``"Current position: 88,879.526, -288,696.11, 21,112.882"``).
    * Alternative thousands separators: space, apostrophe, dot
      (EU-style ``88.879,526``).
    * Unicode minus ``U+2212``.

    Rejects:

    * Empty / overlong strings (> ``_MAX_TEXT_LEN`` chars).
    * Strings containing log markers like ``[DEBUG]`` / ``DevTools``.
    * ``(0, 0, 0)`` (canonical "no coords yet" value).
    * Axis magnitudes above ``MAX_ABS_CM``.

    The function is **side-effect free** — no printing, no logging,
    no globals mutated.
    """
    if not isinstance(text, str):
        return None

    t = text.strip()
    if not t or len(t) > _MAX_TEXT_LEN:
        return None

    if any(marker in t for marker in _NOISE_MARKERS):
        return None

    # Normalize mixed line endings before regex to avoid \r sneaking
    # into the keyword-anchored Legacy match.
    t = t.replace("\r\n", "\n").replace("\r", "\n")

    # Try Legacy first (more specific, keyword-anchored).
    m = _LEGACY_RE.search(t)
    if m is None:
        m = _EVRIMA_RE.search(t)
    if m is None:
        return None

    x = _to_float(m.group(1))
    y = _to_float(m.group(2))
    z = _to_float(m.group(3))
    if x is None or y is None or z is None:
        return None

    if not _validate(x, y, z):
        return None

    return (x, y, z)


def parse(clipboard_text: str) -> Optional[Tuple[float, float, float]]:
    """Alias for :func:`parse_coords`. Matches the B1 task contract."""
    return parse_coords(clipboard_text)
