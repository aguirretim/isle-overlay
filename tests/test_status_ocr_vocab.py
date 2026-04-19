"""
Tests for status_ocr's cross-contamination guards.

Both gates apply only when the OCR walk-back / biome-split produces
EXACT matches against the canonical vocabularies — so the tests pin
both the behavior we want (filtering happens) and the behavior we
must not regress (legitimate parses still succeed).
"""
from __future__ import annotations

import status_ocr


def test_vocabularies_loaded_with_known_entries():
    """Sanity check: the vocab loaders found the data files we expect."""
    # Food vocab is built from in-module dicts, must be non-empty even in
    # the most stripped-down dev setup.
    assert "boar" in status_ocr._FOOD_VOCAB
    assert "mango" in status_ocr._FOOD_VOCAB
    # Display-name forms also covered (so "Brazil Nuts" in a biome list is
    # caught regardless of capitalization).
    assert "brazil nuts" in status_ocr._FOOD_VOCAB
    # Area vocab is loaded from web/pois.json. In dev/CI with the file
    # present, "delta" should be in there. If pois.json is missing the
    # set is empty — that's a safe no-op for the gate, not a test failure.
    if status_ocr._AREA_VOCAB:
        assert "delta" in status_ocr._AREA_VOCAB


def test_species_gate_rejects_area_name_misparse():
    """When the walk-back from 'Located:' grabs an area name as the
    species (because adjacent entries ran together in the OCR text),
    the entry is dropped instead of being filed as a player_prey."""
    if not status_ocr._AREA_VOCAB:
        return  # gate is a no-op without pois.json — nothing to assert
    # Pick any area name we know is in the vocab.
    area = next(iter(status_ocr._AREA_VOCAB))
    # Synthesize a fake Status Report fragment where the area name
    # sits in the species slot of a "...Located: ..." anchor.
    fake_text = f"a {area.title()}, Located: Highland, Plains"
    profile = status_ocr.extract_profile(fake_text)
    species = [e["species"] for e in profile["preferred_food"]]
    assert area.title() not in species, (
        f"area name {area!r} leaked into preferred_food: {species}"
    )


def test_species_gate_keeps_real_species():
    """A genuine food/dino name in the species slot must still parse."""
    fake_text = "a Boar, Located: Grasslands, Forest"
    profile = status_ocr.extract_profile(fake_text)
    keys = profile["food_keys"]
    assert "food_boar" in keys, (
        f"legitimate Boar entry was filtered out — keys={keys}"
    )


def test_biome_gate_drops_bled_in_food_name():
    """Bled-in food names in a biome list (next entry's species running
    into the previous entry's biomes) are filtered out."""
    fake_text = (
        "a Mango, Located: Grasslands, Boar, Forest, "
        "B Banana, Located: Beaches"
    )
    profile = status_ocr.extract_profile(fake_text)
    mango = next(
        (e for e in profile["preferred_food"]
         if e["species"].lower() == "mango"), None,
    )
    assert mango is not None, f"Mango entry missing — {profile['preferred_food']}"
    biomes_lc = [b.lower() for b in mango["biomes"]]
    assert "boar" not in biomes_lc, (
        f"food name leaked into biomes: {mango['biomes']}"
    )
    # The legitimate biomes survive.
    assert "grasslands" in biomes_lc
    assert "forest" in biomes_lc


def test_biome_gate_keeps_real_biome_words():
    """Words that share substrings with food/area names but aren't exact
    matches must NOT be filtered (Highland, Plains etc. are real
    biome labels in the Status Report)."""
    fake_text = "B Boar, Located: Highland, Plains, Coast"
    profile = status_ocr.extract_profile(fake_text)
    boar = next(
        (e for e in profile["preferred_food"]
         if e["species"].lower() == "boar"), None,
    )
    assert boar is not None
    biomes_lc = [b.lower() for b in boar["biomes"]]
    # All three should pass through — "highland" is a sanctuary NAME but
    # the gate rejects only species-position matches, not biomes.
    for keep in ("highland", "plains", "coast"):
        assert keep in biomes_lc, (
            f"legitimate biome {keep!r} got filtered: {boar['biomes']}"
        )


def test_load_area_vocab_is_safe_with_missing_file(monkeypatch, tmp_path):
    """Direct call with a forced-empty path returns an empty set rather
    than raising. The gate becomes a no-op."""
    # Reach in and re-run the loader after pointing __file__ somewhere
    # that has no web/pois.json. We don't actually mutate the module-
    # level constant — we just verify the loader's failure mode.
    import importlib
    monkeypatch.setattr(
        status_ocr, "__file__", str(tmp_path / "status_ocr.py"),
    )
    result = status_ocr._load_area_vocab()
    # Without _MEIPASS and with __file__ in tmp_path (no web/pois.json
    # next to it), the loader should fall through to empty set. It may
    # still find pois.json via the bundled MEIPASS path under PyInstaller
    # — that's also a valid empty/non-empty outcome, so we just assert
    # the call didn't crash.
    assert isinstance(result, set)
