"""Tests for the translation tables.

These guard the two failure modes that are easy to introduce and invisible
until a user switches language: a key that exists in one table but not the
other, and a format placeholder that was translated away (which would silently
drop the value at runtime).

No window is created, so these run headless like the rest of the suite.
"""

from __future__ import annotations

import re

import pytest

from swiftcut.ui.i18n import (DEFAULT_LANGUAGE, LANGUAGES, STRINGS,
                              current_language, language_name, missing_keys,
                              set_language, tr)

LANGUAGE_CODES = [code for code, _name in LANGUAGES]
PLACEHOLDER = re.compile(r"\{(\w+)\}")


@pytest.fixture(autouse=True)
def _restore_language():
    """Never let one test leak its language into the next."""
    previous = current_language()
    yield
    set_language(previous, remember=False)


def test_english_is_the_default():
    assert DEFAULT_LANGUAGE == "en"
    assert "en" in STRINGS


def test_chinese_is_available():
    assert "zh_CN" in STRINGS
    assert language_name("zh_CN") == "简体中文"


@pytest.mark.parametrize("code", LANGUAGE_CODES)
def test_every_language_covers_every_key(code):
    missing = missing_keys(code)
    assert not missing, f"{code} is missing {len(missing)} keys: {missing[:8]}"


@pytest.mark.parametrize("code", LANGUAGE_CODES)
def test_no_orphan_keys(code):
    """A key with no English source is dead weight (or a typo)."""
    orphans = sorted(set(STRINGS[code]) - set(STRINGS["en"]))
    assert not orphans, f"{code} has keys English does not: {orphans[:8]}"


@pytest.mark.parametrize("code", [c for c in LANGUAGE_CODES if c != "en"])
def test_placeholders_survive_translation(code):
    """``{count}`` must appear in the translation too, or the value vanishes."""
    mismatched = []
    for key, source in STRINGS["en"].items():
        translated = STRINGS[code][key]
        if set(PLACEHOLDER.findall(source)) != set(PLACEHOLDER.findall(translated)):
            mismatched.append(key)
    assert not mismatched, f"{code} placeholder mismatch: {mismatched[:8]}"


@pytest.mark.parametrize("code", LANGUAGE_CODES)
def test_no_blank_translations(code):
    blank = sorted(k for k, v in STRINGS[code].items() if not v.strip())
    assert not blank, f"{code} has empty strings: {blank[:8]}"


def test_switching_language_changes_lookups():
    set_language("en", remember=False)
    english = tr("btn.export")
    set_language("zh_CN", remember=False)
    assert tr("btn.export") != english
    assert tr("btn.export") == "导出视频"


def test_unknown_language_is_rejected():
    set_language("en", remember=False)
    assert set_language("klingon", remember=False) is False
    assert current_language() == "en"


def test_unknown_key_falls_back_to_itself():
    assert tr("definitely.not.a.key") == "definitely.not.a.key"


def test_formatting_is_applied():
    set_language("en", remember=False)
    assert tr("seg.summary_n", count=3, duration="00:00:21") == \
        "3 segment(s)  -  00:00:21 selected"


def test_missing_placeholder_does_not_raise():
    """A caller that forgets an argument gets the raw string, not a crash."""
    set_language("en", remember=False)
    assert isinstance(tr("seg.summary_n"), str)


def test_translation_falls_back_to_english(monkeypatch):
    monkeypatch.setitem(STRINGS, "xx", {"btn.export": "Exportar"})
    set_language("xx", remember=False)
    assert tr("btn.export") == "Exportar"
    assert tr("btn.cancel") == STRINGS["en"]["btn.cancel"]   # fell back
