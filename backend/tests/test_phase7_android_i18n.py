"""Phase 7 tests: Android APK i18n parity (EN <-> Sinhala), security invariants, and zero Binance keys/direct calls."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ANDROID_ROOT = Path(__file__).resolve().parents[2] / "android"


def _parse_strings_xml(path: Path) -> dict[str, str]:
    tree = ET.parse(path)
    root = tree.getroot()
    return {elem.attrib["name"]: (elem.text or "") for elem in root.findall("string")}


def test_android_en_and_sinhala_strings_have_100pct_parity() -> None:
    en = _parse_strings_xml(ANDROID_ROOT / "app/src/main/res/values/strings.xml")
    si = _parse_strings_xml(ANDROID_ROOT / "app/src/main/res/values-si/strings.xml")

    assert len(en) >= 70
    assert set(en.keys()) == set(si.keys()), f"Key mismatch: {set(en.keys()) ^ set(si.keys())}"

    sinhala_re = re.compile(r"[\u0D80-\u0DFF]")
    sinhala_entries = [k for k, v in si.items() if sinhala_re.search(v)]
    assert len(sinhala_entries) >= 60, "Expected rich Sinhala localization across all screens"


def test_android_security_invariants_and_no_binance_direct_access() -> None:
    manifest = (ANDROID_ROOT / "app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    assert 'android:usesCleartextTraffic="false"' in manifest
    assert 'android:allowBackup="false"' in manifest

    main_act = (ANDROID_ROOT / "app/src/main/java/com/aitrader/app/MainActivity.kt").read_text(encoding="utf-8")
    assert "FLAG_SECURE" in main_act
    assert "15 * 60 * 1000L" in main_act

    sec_guard = (ANDROID_ROOT / "app/src/main/java/com/aitrader/app/security/SecurityGuard.kt").read_text(encoding="utf-8")
    assert "isDeviceRooted" in sec_guard
    assert "isEmulator" in sec_guard
    assert "EncryptedSharedPreferences" in sec_guard
    assert "BiometricPrompt" in sec_guard

    emerg = (ANDROID_ROOT / "app/src/main/java/com/aitrader/app/ui/screens/EmergencyScreen.kt").read_text(encoding="utf-8")
    assert "5000L" in emerg

    updater = (ANDROID_ROOT / "app/src/main/java/com/aitrader/app/update/ApkUpdater.kt").read_text(encoding="utf-8")
    assert "SHA-256" in updater
    assert "extractApkSigningCertSha256" in updater

    # CRITICAL: Android APK must NEVER reference Binance endpoints or hold Binance API secrets
    for kt_file in (ANDROID_ROOT / "app/src").rglob("*.kt"):
        text = kt_file.read_text(encoding="utf-8").lower()
        assert "fapi.binance.com" not in text
        assert "testnet.binancefuture.com" not in text
        assert "x-mbx-apikey" not in text
