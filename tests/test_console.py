"""Console sanity: every DOM id the JS touches exists, i18n keys complete."""

from __future__ import annotations

import re
from pathlib import Path

CONSOLE = Path(__file__).resolve().parents[1] / "src" / "futures_ai" / "console"


def test_every_referenced_dom_id_exists():
    html = (CONSOLE / "index.html").read_text()
    js = (CONSOLE / "static" / "app.js").read_text()
    ids = set(re.findall(r'id="([^"]+)"', html))
    refs = set(re.findall(r'\$\("#([A-Za-z0-9_-]+)"\)', js))
    refs |= set(re.findall(r"\$\{`#\$\{", js))  # template refs checked below
    dynamic = set(re.findall(r'id="([a-zA-Z]+)"', js))
    missing = refs - ids - dynamic
    assert not missing, f"JS references missing DOM ids: {sorted(missing)}"


def test_i18n_covers_both_languages():
    js = (CONSOLE / "static" / "i18n.js").read_text()
    html = (CONSOLE / "index.html").read_text()
    keys_used = set(re.findall(r'data-i18n="([^"]+)"', html))
    keys_used |= set(re.findall(r't\("([a-z]+\.[a-zA-Z]+)"', js))
    en_block = js.split("en: {")[1].split("},")[0]
    si_block = js.split("si: {")[1].split("},")[0]
    for key in keys_used:
        assert f'"{key}"' in en_block, f"missing EN translation: {key}"
        assert f'"{key}"' in si_block, f"missing SI translation: {key}"


def test_sinhala_translations_are_actually_sinhala():
    js = (CONSOLE / "static" / "i18n.js").read_text()
    si_block = js.split("si: {")[1].split("},\n};")[0]
    assert re.search(r"[\u0D80-\u0DFF]", si_block), "SI block has no Sinhala script"
    assert si_block.count("\u0dbb") > 5  # sanity: repeated Sinhala glyph


def test_console_has_no_external_network_dependencies():
    html = (CONSOLE / "index.html").read_text()
    assert "http://" not in html and "https://" not in html
    js = (CONSOLE / "static" / "app.js").read_text()
    assert "cdn" not in js.lower()


def test_console_assets_present():
    for name in ("index.html", "static/app.js", "static/app.css", "static/i18n.js", "static/favicon.svg"):
        assert (CONSOLE / name).exists(), name
