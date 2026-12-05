"""Phase 9 tests: Go-Live Gate enforcement, 10% 2-week capital ramp cap, and re-gating on model/config changes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from trading_system.golive.gate import REQUIRED_CONFIRMATION_PHRASE, GoLiveGate


def _passing_evidence() -> dict:
    return {
        "testnet_days": 14.5,
        "testnet_trades": 225,
        "testnet_sharpe": 1.45,
        "testnet_profit_factor": 1.55,
        "testnet_max_drawdown_pct": 8.2,
        "shadow_days": 5.5,
        "shadow_sharpe": 1.35,  # within +/-25% of 1.45
        "shadow_profit_factor": 1.48,  # within +/-25% of 1.55
        "backtest_days": 90,
        "backtest_purged_cv": True,
        "backtest_realistic_costs": True,
        "backtest_sharpe": 1.38,
        "monte_carlo_p5_ratio": 0.91,
        "stress_flash_crash_passed": True,
        "stress_funding_spike_passed": True,
        "stress_exchange_gap_passed": True,
        "reconciler_kill9_restarts_passed": 3,
        "kill_switch_tested": True,
        "emergency_panel_tested": True,
        "deadman_switch_tested": True,
        "api_key_check_passed": True,
        "daily_loss_limit_pct": 2.0,
        "confirmation_phrase": REQUIRED_CONFIRMATION_PHRASE,
    }


def test_golive_gate_locked_by_default_and_rejects_partial_evidence() -> None:
    gate = GoLiveGate()
    st0 = gate.status(intended_capital_usdt=1000.0)
    assert not st0.unlocked
    assert len(st0.failed_checks) > 10

    # Everything passes EXCEPT exact confirmation phrase
    ev = _passing_evidence()
    ev["confirmation_phrase"] = "I accept risk"
    gate.update_evidence(ev)
    st1 = gate.attempt_unlock(daily_loss_limit_pct=2.0)
    assert not st1.unlocked
    assert st1.failed_checks == ["confirmation_phrase_exact"]

    # Everything passes EXCEPT shadow drifted > 25% from testnet
    ev2 = _passing_evidence()
    ev2["shadow_sharpe"] = 0.80
    gate.update_evidence(ev2)
    st2 = gate.attempt_unlock(daily_loss_limit_pct=2.0)
    assert not st2.unlocked
    assert "shadow_within_25pct_testnet" in st2.failed_checks

    # Everything passes EXCEPT daily loss limit > 2%
    gate.update_evidence(_passing_evidence())
    st3 = gate.attempt_unlock(daily_loss_limit_pct=2.5)
    assert not st3.unlocked
    assert "daily_loss_limit_le_2pct" in st3.failed_checks


def test_golive_unlock_2week_10pct_ramp_cap_and_invalidation() -> None:
    gate = GoLiveGate()
    gate.update_evidence(_passing_evidence())
    t0 = datetime(2026, 12, 4, 0, 0, 0, tzinfo=timezone.utc)

    st = gate.attempt_unlock(daily_loss_limit_pct=2.0, now=t0)
    assert st.unlocked is True
    assert st.failed_checks == []

    # Day 1 -> 10% cap strictly enforced (1000 USDT -> 100 USDT cap)
    day1 = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=1))
    assert day1.ramp_cap_active is True
    assert day1.ramp_cap_ratio == 0.10
    assert day1.effective_live_capital_cap_usdt == 100.0

    # Day 13 -> still capped at 10%
    day13 = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=13))
    assert day13.ramp_cap_active is True
    assert day13.effective_live_capital_cap_usdt == 100.0

    # Day 15 -> full intended capital unlocked
    day15 = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=15))
    assert day15.ramp_cap_active is False
    assert day15.ramp_cap_ratio == 1.0
    assert day15.effective_live_capital_cap_usdt == 1000.0

    # Major config/model change immediately invalidates and re-locks LIVE
    gate.invalidate("Promoted challenger model v2.0")
    after_inv = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=16))
    assert after_inv.unlocked is False
    assert "v2.0" in (after_inv.invalidation_reason or "")


def test_end_to_end_paper_testnet_and_real_live_mode_switching(tmp_path) -> None:
    import httpx
    import pyotp
    from fastapi.testclient import TestClient

    from trading_system.api.main import create_app
    from trading_system.config import Settings
    from trading_system.security.auth import generate_totp_secret, hash_password
    from trading_system.security.crypto import generate_master_key

    # Mock Binance API Restrictions response (toggle withdrawal permission to test rejection & acceptance)
    allow_safe_key = {"safe": False}

    def binance_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sapi/v1/account/apiRestrictions":
            if allow_safe_key["safe"]:
                return httpx.Response(
                    200,
                    json={"enableWithdrawals": False, "ipRestrict": True, "enableFutures": True},
                )
            return httpx.Response(
                200,
                json={"enableWithdrawals": True, "ipRestrict": False, "enableFutures": True},
            )
        return httpx.Response(200, json={})

    totp_secret = generate_totp_secret()
    settings = Settings(
        admin_username="operator",
        admin_password_hash=hash_password("Pass!2026Strong"),
        admin_totp_secret=totp_secret,
        jwt_secret_key="mode-switch-test-secret-key-min-32-chars!!",
        master_encryption_key=generate_master_key(),
        intended_capital_usdt=500.0,
        apk_storage_dir=str(tmp_path / "apks"),
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'phase9.db'}",
    )

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(binance_handler))
    app = create_app(settings=settings, http_client=mock_http)

    with TestClient(app) as client:
        totp = pyotp.TOTP(totp_secret).now()
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "Pass!2026Strong", "totp_code": totp},
        ).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}

        # 1. Starts in PAPER mode with SimulatedExecutor
        dash0 = client.get("/api/v1/dashboard", headers=headers).json()
        assert dash0["account"]["mode"] == "PAPER"

        # 2. Rotate encrypted testnet & trading keys
        for role in ("testnet", "trading"):
            r_k = client.post(
                "/api/v1/keys/rotate",
                headers=headers,
                json={
                    "role": role,
                    "api_key": f"BINANCE_{role.upper()}_KEY_1234567890",
                    "api_secret": f"BINANCE_{role.upper()}_SEC_1234567890",
                    "totp_code": totp,
                },
            )
            assert r_k.status_code == 200

        # 3. Switch PAPER -> TESTNET (swaps to BinanceExecutor)
        r_tn = client.post("/api/v1/mode", headers=headers, json={"trading_mode": "TESTNET"})
        assert r_tn.status_code == 200
        assert r_tn.json()["trading_mode"] == "TESTNET"
        assert r_tn.json()["executor"] == "BinanceExecutor"

        # 4. Submit all Go-Live Gate evidence and unlock with 2FA + exact phrase
        r_ev = client.post("/api/v1/golive/evidence", headers=headers, json={"updates": _passing_evidence()})
        assert r_ev.status_code == 200
        r_ul = client.post(
            "/api/v1/golive/unlock",
            headers=headers,
            json={"confirmation_phrase": REQUIRED_CONFIRMATION_PHRASE, "totp_code": totp},
        )
        assert r_ul.status_code == 200
        assert r_ul.json()["unlocked"] is True

        # 5. Unsafe LIVE API key (withdrawals ON, no IP restriction) MUST be rejected with 403!
        r_live_bad = client.post(
            "/api/v1/mode",
            headers=headers,
            json={"trading_mode": "LIVE", "totp_code": totp},
        )
        assert r_live_bad.status_code == 403

        # 6. Safe LIVE API key -> switches cleanly to LIVE (Real) with 10% ramp cap (500 -> 50 USDT)
        allow_safe_key["safe"] = True
        r_live_ok = client.post(
            "/api/v1/mode",
            headers=headers,
            json={"trading_mode": "LIVE", "totp_code": totp},
        )
        assert r_live_ok.status_code == 200
        assert r_live_ok.json()["trading_mode"] == "LIVE"
        assert r_live_ok.json()["executor"] == "BinanceExecutor"
        assert r_live_ok.json()["ramp_cap_active"] is True
        assert r_live_ok.json()["effective_live_capital_cap_usdt"] == 50.0

        # 7. Switch back LIVE -> PAPER (swaps cleanly back to SimulatedExecutor)
        r_paper = client.post("/api/v1/mode", headers=headers, json={"trading_mode": "PAPER"})
        assert r_paper.status_code == 200
        assert r_paper.json()["trading_mode"] == "PAPER"
        assert r_paper.json()["executor"] == "SimulatedExecutor"
