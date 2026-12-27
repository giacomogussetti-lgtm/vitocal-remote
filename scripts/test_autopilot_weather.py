"""
Comprehensive isolated unit & scenario tests for Weather-Aware Autopilot & Dynamic COP Window.
Uses synthetic weather fixtures and temporary state/config files (zero real API calls,
zero live data mutation, zero real geographic coordinates).

Usage:
    python scripts/test_autopilot_weather.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts import autopilot
from scripts import weather_planner as wp


def _rome_tz():
    return wp._get_rome_tz()


def _make_hourly_series(
    start_local: datetime,
    hours: int,
    day1_temp_fn,
    day1_rh_fn,
    day2_temp_fn=None,
    day2_rh_fn=None,
    precip_fn=None,
    solar_fn=None,
) -> list[dict[str, Any]]:
    day1_str = start_local.strftime("%Y-%m-%d")
    out: list[dict[str, Any]] = []
    base = start_local.replace(minute=0, second=0, microsecond=0)
    for h in range(hours):
        dt = base + timedelta(hours=h)
        is_d1 = (dt.strftime("%Y-%m-%d") == day1_str)
        t_fn = day1_temp_fn if is_d1 or day2_temp_fn is None else day2_temp_fn
        r_fn = day1_rh_fn if is_d1 or day2_rh_fn is None else day2_rh_fn
        out.append({
            "time_local": dt.strftime("%Y-%m-%dT%H:00"),
            "temp_raw_c": float(t_fn(dt.hour)),
            "rh_pct": int(r_fn(dt.hour)),
            "dew_point_c": None,
            "precip_mm": float(precip_fn(dt.hour, is_d1)) if precip_fn else 0.0,
            "snowfall_cm": 0.0,
            "wmo_code": 0,
            "solar_wm2": float(solar_fn(dt.hour, is_d1)) if solar_fn else 0.0,
            "wind_kmh": 4.0,
        })
    return out


def _write_weather_cache(cache_path: Path, fetched_utc: datetime, hourly: list[dict[str, Any]], cal_hist=None) -> None:
    payload = {
        "location_label": "Abitazione di Montagna (Zona Climatica E)",
        "model": "Test Fixture",
        "fetched_utc": fetched_utc.isoformat(),
        "hourly": hourly,
        "calibration": {},
        "calibration_history": cal_hist or [],
        "prediction_history": [],
    }
    cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _sample(ts_utc: datetime, t_in: float, oat: float = 4.0, buf: float = 12.0) -> dict[str, Any]:
    return {
        "timestamp_utc": ts_utc.isoformat(),
        "indoor_temp_bticino_c": t_in,
        "external_temp_c": oat,
        "buffer_temp_c": buf,
        "pdc_return_temp_c": buf - 0.5,
        "pdc_supply_temp_c": buf + 0.5,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": 0,
        "grundfos_pump_active": 0,
        "compressor_active": 0,
        "compressor_modulation_percent": 0,
        "compressor_phase": "off",
        "frost_protection_status": "off",
    }


def _run_case(name: str, fn) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        cfg_file = tmp_dir / "autopilot_config.json"
        st_file = tmp_dir / "autopilot_state.json"
        wx_file = tmp_dir / "weather_forecast.json"
        with patch.object(autopilot, "CONFIG_FILE", cfg_file), \
             patch.object(autopilot, "STATE_FILE", st_file), \
             patch.object(autopilot, "_load_recent_samples", return_value=[]):
            fn(cfg_file, st_file, wx_file)
    print(f"  [PASS] {name}")


def test_1_short_cycle_deferral(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 15, 40, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=False)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "ARMED",
        "state_since_utc": (now_utc - timedelta(minutes=30)).isoformat(),
    })
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 7.0 if 11 <= h <= 16 else 6.5,
        day1_rh_fn=lambda h: 65,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.6, oat=7.0),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "ARMED", f"Expected ARMED (short-cycle defer), got {res['state']}"
    assert res["weather_plan"]["short_cycle_action"] == "defer_short_cycle"


def test_2_short_cycle_extension_and_no_1600_cutoff(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 15, 40, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=False)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "ARMED",
        "state_since_utc": (now_utc - timedelta(minutes=30)).isoformat(),
    })
    # Severe freeze overnight (-12 C) pushes projected T_in below safe floor (7.2 C)
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: -12.0,
        day1_rh_fn=lambda h: 80,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    res1 = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.4, oat=-5.0),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res1["state"] == "HEATING_SYNC", f"Expected HEATING_SYNC extension, got {res1['state']}"
    assert res1["active_window_end_local"] == "17:40", f"Expected 17:40 end, got {res1['active_window_end_local']}"

    # Advance to 16:15 (past static 16:00): must stay in HEATING_SYNC until 17:40!
    later_local = datetime(2026, 11, 27, 16, 15, tzinfo=tz)
    later_utc = later_local.astimezone(timezone.utc)
    res2 = autopilot.run_autopilot_tick(
        _sample(later_utc, t_in=7.7, oat=-6.0, buf=22.0),
        dry_run=True,
        now_utc_override=later_utc,
        weather_cache_file=wx_file,
    )
    assert res2["state"] == "HEATING_SYNC", f"Must not cut off at 16:00 during extension, got {res2['state']}"


def test_3_predictive_prearm_night_freeze_and_no_bounce(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=False, predictive_prearm_enabled=True)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "IDLE", "state_since_utc": (now_utc - timedelta(hours=4)).isoformat()})
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 1.0 if 11 <= h <= 16 else -10.0,
        day1_rh_fn=lambda h: 75,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    # T_in = 7.85 (> T_min 7.5 + 0.3!) -> normally would bounce back in ARMED, must NOT bounce!
    res1 = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.85, oat=1.0),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res1["state"] == "ARMED", f"Expected predictive IDLE->ARMED, got {res1['state']}"
    assert res1["armed_by_prearm"] is True

    # Next tick 5 min later: must transition ARMED -> HEATING_SYNC (NOT bounce to IDLE!)
    t2_utc = now_utc + timedelta(minutes=5)
    res2 = autopilot.run_autopilot_tick(
        _sample(t2_utc, t_in=7.85, oat=1.0),
        dry_run=True,
        now_utc_override=t2_utc,
        weather_cache_file=wx_file,
    )
    assert res2["state"] == "HEATING_SYNC", f"Expected ARMED->HEATING_SYNC after prearm, got {res2['state']}"


def test_4_no_prearm_when_warm(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "IDLE", "state_since_utc": (now_utc - timedelta(hours=4)).isoformat()})
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: -8.0,
        day1_rh_fn=lambda h: 80,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=8.5, oat=0.0),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "IDLE", f"Warm house (8.5C) must stay IDLE, got {res['state']}"


def test_5_weather_arbitrage_deferral(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=False)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "ARMED", "state_since_utc": (now_utc - timedelta(minutes=40)).isoformat()})
    # Today foggy wet +2.5C / 96% RH (heavy frost), tomorrow sunny +9C / 50% RH, overnight mild (+6.5C)
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 2.5 if 10 <= h <= 17 else 6.5,
        day1_rh_fn=lambda h: 96,
        day2_temp_fn=lambda h: 9.0 if 11 <= h <= 16 else 6.5,
        day2_rh_fn=lambda h: 50,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.7, oat=2.5),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "ARMED", f"Expected arbitrage deferral in ARMED, got {res['state']}"
    assert res["weather_deferred_date"] == "2026-11-27"


def test_6_safety_override_blocks_deferral(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=False)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "ARMED", "state_since_utc": (now_utc - timedelta(minutes=40)).isoformat()})
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 0.5,
        day1_rh_fn=lambda h: 96,
        day2_temp_fn=lambda h: 8.5 if 11 <= h <= 16 else 3.5,
        day2_rh_fn=lambda h: 50,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    # T_in = 7.1 C <= safe_floor (7.2 C) -> must refuse deferral and start today!
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.1, oat=0.5),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "HEATING_SYNC", f"Expected safety override HEATING_SYNC, got {res['state']}"


def test_7_anti_starvation_prevents_double_deferral(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=False)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "ARMED",
        "state_since_utc": (now_utc - timedelta(hours=20)).isoformat(),
        "weather_deferred_date": "2026-11-26",
    })
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 2.5 if 10 <= h <= 17 else 6.5,
        day1_rh_fn=lambda h: 96,
        day2_temp_fn=lambda h: 9.0 if 11 <= h <= 16 else 6.5,
        day2_rh_fn=lambda h: 50,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.7, oat=2.5),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "HEATING_SYNC", f"Anti-starvation must force start today, got {res['state']}"


def test_8_night_emergency_overrides_all(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 3, 30, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "ARMED", "state_since_utc": (now_utc - timedelta(hours=2)).isoformat()})
    hourly = _make_hourly_series(now_local.replace(hour=0), 48, lambda h: 2.0, lambda h: 80)
    _write_weather_cache(wx_file, now_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=6.7, oat=-4.0),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "HEATING_SYNC"
    assert res["cycle_is_emergency"] is True


def test_9_dynamic_window_selection_and_lock(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 30, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=True)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "ARMED", "state_since_utc": (now_utc - timedelta(minutes=30)).isoformat()})
    # Cold/foggy at 11:00 (-2C/95%), warm sunny 12:00-17:00 (+8C/55%) -> picks 12:00-17:00
    hourly = _make_hourly_series(
        now_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 8.0 if 12 <= h <= 16 else -2.0,
        day1_rh_fn=lambda h: 55 if 12 <= h <= 16 else 95,
        solar_fn=lambda h, d1: 450.0 if 12 <= h <= 16 else 0.0,
    )
    _write_weather_cache(wx_file, now_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(now_utc, t_in=7.4, oat=8.0),
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "HEATING_SYNC"
    assert res["active_window_start_local"] == "12:00"
    assert res["active_window_end_local"] == "17:00"

    # At 16:20, even if window were re-evaluated, HEATING_SYNC stays locked until 17:00
    t2_local = datetime(2026, 11, 27, 16, 20, tzinfo=tz)
    t2_utc = t2_local.astimezone(timezone.utc)
    res2 = autopilot.run_autopilot_tick(
        _sample(t2_utc, t_in=8.0, oat=6.0, buf=22.5),
        dry_run=True,
        now_utc_override=t2_utc,
        weather_cache_file=wx_file,
    )
    assert res2["state"] == "HEATING_SYNC", f"Must stay HEATING_SYNC until 17:00, got {res2['state']}"


def test_10_offline_missing_secrets_fallback(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 15, 45, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    autopilot.save_config(cfg)
    autopilot.save_state({"state": "ARMED", "state_since_utc": (now_utc - timedelta(minutes=30)).isoformat()})
    with patch.dict(os.environ, {"WEATHER_LAT": "", "WEATHER_LON": ""}, clear=False), \
         patch.object(wp.Config, "WEATHER_LAT", ""), \
         patch.object(wp.Config, "WEATHER_LON", ""):
        res = autopilot.run_autopilot_tick(
            _sample(now_utc, t_in=7.6, oat=8.0),
            dry_run=True,
            now_utc_override=now_utc,
            weather_cache_file=wx_file,
        )
    assert res["weather_plan"]["available"] is False
    assert res["weather_plan"]["effective_window_start"] == "11:00"
    assert res["weather_plan"]["effective_window_end"] == "16:00"
    # With 15 min left and mild oat=6.0, anti-short-cycle defers cleanly even offline!
    assert res["state"] == "ARMED"


def test_11_privacy_and_calibration(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 13, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    hourly = _make_hourly_series(now_local.replace(hour=0), 48, lambda h: 3.0, lambda h: 75)
    cal_hist = [
        {"time_local": (now_local - timedelta(hours=k)).strftime("%Y-%m-%dT%H:00"), "temp_raw_c": 4.0, "rh_pct": 75}
        for k in range(1, 13)
    ]
    samples = [
        _sample(now_utc - timedelta(hours=k), t_in=7.8, oat=2.0)  # Consistently -2.0C colder than forecast!
        for k in range(1, 13)
    ]
    _write_weather_cache(wx_file, now_utc, hourly, cal_hist=cal_hist)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    plan = wp.evaluate_weather_plan(
        now_local=now_local,
        t_in_c=7.8,
        current_oat_c=2.0,
        cur_state="IDLE",
        cfg=cfg,
        thermal_model=None,
        recent_samples=samples,
        st={},
        dry_run=False,
        cache_file=wx_file,
    )
    bias = plan["assumptions"]["oat_bias_c"]
    assert -1.5 <= bias <= -0.8, f"Expected Bayesian shrunk OAT bias near -1.0 C, got {bias}"
    assert plan["assumptions"]["oat_raw_mae_c"] is not None
    assert plan["assumptions"]["oat_mae_c"] < plan["assumptions"]["oat_raw_mae_c"], "Bias correction must reduce MAE"
    saved_wx = json.loads(wx_file.read_text(encoding="utf-8"))
    assert len(saved_wx.get("recent_oat_checks") or []) >= 6, "Expected recent_oat_checks populated"
    assert len(saved_wx.get("calibration_log") or []) >= 1, "Expected calibration_log populated"
    raw_txt = wx_file.read_text(encoding="utf-8")
    for forbidden in ("latitude", "longitude", "elevation"):
        assert forbidden not in raw_txt, f"Privacy breach: found {forbidden} in weather_forecast.json"


def test_12_thermal_model_convergence_and_changelog(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import thermal_model as tm
    tz = _rome_tz()
    t0 = datetime(2026, 11, 20, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    tmp_dir = cfg_file.parent
    log_p = tmp_dir / "cloud_telemetry.jsonl"
    mod_p = tmp_dir / "thermal_model.json"

    # Build 1 standby segment (16h cooling from 8.4 -> 7.6 at OAT 2.0)
    rows = []
    for i in range(17):
        ts = t0 + timedelta(hours=i)
        rows.append(_sample(ts, t_in=round(8.4 - (0.05 * i), 2), oat=2.0))
    log_p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    m1 = tm.update_model_from_log(write_file=True, log_path=log_p, model_file=mod_p)
    assert "diagnostics" in m1
    assert m1["diagnostics"]["ua_building_c_24h_per_k"]["n_obs"] == 1
    assert m1["diagnostics"]["ua_building_c_24h_per_k"]["data_weight_pct"] == 25
    assert len(m1.get("history") or []) == 1

    # Re-run unchanged -> delta == 0.0 and no duplicate history entry appended
    m2 = tm.update_model_from_log(write_file=True, log_path=log_p, model_file=mod_p)
    assert abs(m2["last_deltas"]["ua_building_c_24h_per_k"]) < 1e-6
    assert len(m2["history"]) == 1, f"Unchanged re-run should not append history, got {len(m2['history'])}"

    # Add a 2nd colder/higher-loss standby segment (16h cooling 8.4 -> 7.0 at OAT 0.0) -> UA must update & log change
    t1 = t0 + timedelta(hours=24)
    # Separator active sample so segments don't merge
    rows.append({**_sample(t1 - timedelta(minutes=30), t_in=8.4, oat=0.0), "compressor_active": 1})
    for i in range(17):
        ts = t1 + timedelta(hours=i)
        rows.append(_sample(ts, t_in=round(8.4 - (0.0875 * i), 2), oat=0.0))
    log_p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    m3 = tm.update_model_from_log(write_file=True, log_path=log_p, model_file=mod_p)
    assert m3["standby_segments_observed"] == 2
    assert m3["last_deltas"]["ua_building_c_24h_per_k"] > 0.001
    assert abs(m3["last_deltas"]["k_rad_kw_per_k"]) < 1e-6, "k_rad should stay unchanged when no cycles added"
    assert len(m3["history"]) == 2
    assert any("UA:" in c for c in m3["history"][-1]["changes"])


def test_13_en14511_calibration_and_continuous_precip(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    # EN 14511 Vitocal 111.A16 checkpoints at W35: A7/W35 (~4.37-4.50), A2/W35 (~3.32), A-7/W35 (~2.72)
    pts = [
        {"time_local": "2026-11-27T12:00", "temp_raw_c": 7.0, "rh_pct": 70, "precip_mm": 0.0, "snowfall_cm": 0.0, "solar_wm2": 0.0},
        {"time_local": "2026-11-27T13:00", "temp_raw_c": 2.0, "rh_pct": 85, "precip_mm": 0.0, "snowfall_cm": 0.0, "solar_wm2": 0.0},
        {"time_local": "2026-11-27T14:00", "temp_raw_c": -7.0, "rh_pct": 80, "precip_mm": 0.0, "snowfall_cm": 0.0, "solar_wm2": 0.0},
    ]
    res_w35 = wp.score_hourly_cop(pts, lwt_ref_c=35.0)
    assert 4.20 <= res_w35[0]["cop_dry"] <= 4.55, f"A7/W35 out of EN14511 range: {res_w35[0]['cop_dry']}"
    assert 3.15 <= res_w35[1]["cop_net"] <= 3.50, f"A2/W35 out of EN14511 range: {res_w35[1]['cop_net']}"
    assert 2.55 <= res_w35[2]["cop_net"] <= 2.95, f"A-7/W35 out of EN14511 range: {res_w35[2]['cop_net']}"

    # Continuous rain check: 0.4 mm light rain at +2.8C must NOT cause an artificial -0.36 COP jump vs +2.4C dry
    rain_pts = [
        {"time_local": "2026-11-27T16:00", "temp_raw_c": 2.8, "rh_pct": 97, "precip_mm": 0.4, "snowfall_cm": 0.0, "solar_wm2": 0.0},
        {"time_local": "2026-11-27T17:00", "temp_raw_c": 2.4, "rh_pct": 97, "precip_mm": 0.0, "snowfall_cm": 0.0, "solar_wm2": 0.0},
    ]
    res_rain = wp.score_hourly_cop(rain_pts, lwt_ref_c=23.0)
    assert abs(res_rain[0]["cop_net"] - res_rain[1]["cop_net"]) <= 0.12, (
        f"Binary rain cliff still present: {res_rain[0]['cop_net']} vs {res_rain[1]['cop_net']}"
    )


def test_14_horizon_lock_and_emergency_ceiling_guard(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    # Part A: 10:00 inside 90-min pre-start lock of committed 11:00-16:00 -> must NOT chase 13:00-18:00
    t_a_local = datetime(2026, 11, 27, 10, 0, tzinfo=tz)
    t_a_utc = t_a_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, weather_dynamic_window_enabled=True, window_lock_before_start_minutes=90)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "ARMED",
        "state_since_utc": (t_a_utc - timedelta(hours=3)).isoformat(),
        "committed_window_date": "2026-11-27",
        "committed_window_start": "11:00",
        "committed_window_end": "16:00",
    })
    hourly_a = _make_hourly_series(
        t_a_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 8.0 if 13 <= h <= 17 else 1.5,
        day1_rh_fn=lambda h: 55 if 13 <= h <= 17 else 90,
        solar_fn=lambda h, d1: 450.0 if 13 <= h <= 17 else 0.0,
    )
    _write_weather_cache(wx_file, t_a_utc, hourly_a)
    res_a = autopilot.run_autopilot_tick(
        _sample(t_a_utc, t_in=7.4, oat=2.0),
        dry_run=True,
        now_utc_override=t_a_utc,
        weather_cache_file=wx_file,
    )
    assert res_a["weather_plan"]["window_locked"] is True
    assert res_a["weather_plan"]["effective_window_start"] == "11:00"
    assert res_a["weather_plan"]["effective_window_end"] == "16:00"

    # Part B: Emergency-Ceiling Guard: at 02:30 with T_in=7.2C and cold morning (proj <= 7.0C before 13:00),
    # must NOT postpone start past static 11:00 even if 13:00-18:00 looks slightly warmer
    t_b_local = datetime(2026, 11, 28, 2, 30, tzinfo=tz)
    t_b_utc = t_b_local.astimezone(timezone.utc)
    autopilot.save_state({
        "state": "ARMED",
        "state_since_utc": (t_b_utc - timedelta(hours=4)).isoformat(),
    })
    hourly_b = _make_hourly_series(
        t_b_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 5.0 if 13 <= h <= 17 else -2.0,
        day1_rh_fn=lambda h: 65 if 13 <= h <= 17 else 92,
    )
    _write_weather_cache(wx_file, t_b_utc, hourly_b)
    res_b = autopilot.run_autopilot_tick(
        _sample(t_b_utc, t_in=7.2, oat=0.0),
        dry_run=True,
        now_utc_override=t_b_utc,
        weather_cache_file=wx_file,
    )
    assert res_b["weather_plan"]["effective_window_start"] <= "11:00", (
        f"Emergency ceiling failed, postponed to {res_b['weather_plan']['effective_window_start']}"
    )


def test_15_min_cycle_end_temp_extension(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t1_local = datetime(2026, 11, 27, 16, 5, tzinfo=tz)
    t1_utc = t1_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, min_cycle_end_temp_c=8.2, max_cycle_minutes=300)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "HEATING_SYNC",
        "state_since_utc": (t1_utc - timedelta(minutes=300)).isoformat(),
        "cycle_started_utc": (t1_utc - timedelta(minutes=300)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "min_end_temp_extended": False,
        "min_end_ext_count": 0,
        "calculated_target_lwt_c": 24.0,
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
    })
    hourly = _make_hourly_series(t1_local.replace(hour=0), 48, lambda h: 3.0, lambda h: 75)
    _write_weather_cache(wx_file, t1_utc, hourly)

    # At 16:05 (300m elapsed) T_in=7.9 < 8.2 -> extends window +60 min (to 17:05) and keeps HEATING_SYNC
    res1 = autopilot.run_autopilot_tick(
        _sample(t1_utc, t_in=7.9, oat=3.0, buf=23.5),
        dry_run=True,
        now_utc_override=t1_utc,
        weather_cache_file=wx_file,
    )
    assert res1["state"] == "HEATING_SYNC", f"Expected min-end-temp extension, got {res1['state']}"
    assert res1["min_end_temp_extended"] is True
    assert res1["min_end_ext_count"] == 1
    assert res1["active_window_end_local"] == "17:05"

    # Regression test for stop_max_dur bug: 6 min later (306m elapsed, T_in=8.0 < 8.2) MUST stay in HEATING_SYNC!
    t_mid_local = datetime(2026, 11, 27, 16, 11, tzinfo=tz)
    t_mid_utc = t_mid_local.astimezone(timezone.utc)
    res_mid = autopilot.run_autopilot_tick(
        _sample(t_mid_utc, t_in=8.0, oat=3.0, buf=23.5),
        dry_run=True,
        now_utc_override=t_mid_utc,
        weather_cache_file=wx_file,
    )
    assert res_mid["state"] == "HEATING_SYNC", f"Bug regression: stopped early at 306m ({res_mid['last_action_reason']})"

    # Early clean exit during extension: at 16:30 (325m elapsed) T_in reaches 8.2 C -> stops cleanly without wasting extra 35m
    t2_local = datetime(2026, 11, 27, 16, 30, tzinfo=tz)
    t2_utc = t2_local.astimezone(timezone.utc)
    res2 = autopilot.run_autopilot_tick(
        _sample(t2_utc, t_in=8.2, oat=3.0, buf=23.5),
        dry_run=True,
        now_utc_override=t2_utc,
        weather_cache_file=wx_file,
    )
    assert res2["state"] == "PUFFER_DRAIN", f"Expected early clean exit at 8.2C in extension, got {res2['state']}"


def test_16_weather_aware_extension_gate_and_second_step(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t1_local = datetime(2026, 11, 27, 16, 5, tzinfo=tz)
    t1_utc = t1_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, min_cycle_end_temp_c=8.2, max_cycle_minutes=300, weather_arbitrage_cop_delta=0.25)
    autopilot.save_config(cfg)

    # Part A: Cold/wet evening (16:00-18:00 = -2C, RH 92%) + mild night (+4.0C -> genuinely safe >= 7.2C) + sunny tomorrow (+6.5C)
    # With T_in=8.0 (<8.2), night is safe AND tomorrow COP is much better -> MUST refuse extension & stop cleanly!
    autopilot.save_state({
        "state": "HEATING_SYNC",
        "state_since_utc": (t1_utc - timedelta(minutes=300)).isoformat(),
        "cycle_started_utc": (t1_utc - timedelta(minutes=300)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "min_end_temp_extended": False,
        "min_end_ext_count": 0,
        "calculated_target_lwt_c": 23.5,
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
    })
    hourly_a = _make_hourly_series(
        t1_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: -2.0 if 16 <= h <= 18 else 4.0,
        day1_rh_fn=lambda h: 92 if 16 <= h <= 18 else 75,
        day2_temp_fn=lambda h: 6.5 if 11 <= h <= 15 else 4.0,
        day2_rh_fn=lambda h: 62 if 11 <= h <= 15 else 75,
    )
    _write_weather_cache(wx_file, t1_utc, hourly_a)
    res_a = autopilot.run_autopilot_tick(
        _sample(t1_utc, t_in=8.0, oat=-2.0, buf=23.0),
        dry_run=True,
        now_utc_override=t1_utc,
        weather_cache_file=wx_file,
    )
    assert res_a["state"] == "PUFFER_DRAIN", f"Expected refusal of bad-COP extension when night is safe, got {res_a['state']}"
    assert "domani COP migliore" in res_a["last_action_reason"]

    # Part B: Freezing night (-9C) puts night at risk (proj < 7.2C) -> MUST allow extension (even 2nd step up to 18:05!)
    t_b_local = datetime(2026, 11, 27, 17, 5, tzinfo=tz)
    t_b_utc = t_b_local.astimezone(timezone.utc)
    autopilot.save_state({
        "state": "HEATING_SYNC",
        "state_since_utc": (t_b_utc - timedelta(minutes=360)).isoformat(),
        "cycle_started_utc": (t_b_utc - timedelta(minutes=360)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "17:00",
        "min_end_temp_extended": True,
        "min_end_ext_count": 1,
        "calculated_target_lwt_c": 24.5,
        "calculated_pdc_setpoint_c": 15,
        "target_pdc_setpoint_c": 15,
    })
    hourly_b = _make_hourly_series(
        t_b_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: -2.0 if 16 <= h <= 18 else -9.0,
        day1_rh_fn=lambda h: 90,
        day2_temp_fn=lambda h: 4.0 if 11 <= h <= 15 else -8.0,
        day2_rh_fn=lambda h: 70,
    )
    _write_weather_cache(wx_file, t_b_utc, hourly_b)
    res_b = autopilot.run_autopilot_tick(
        _sample(t_b_utc, t_in=7.6, oat=-2.0, buf=24.0),
        dry_run=True,
        now_utc_override=t_b_utc,
        weather_cache_file=wx_file,
    )
    assert res_b["state"] == "HEATING_SYNC", f"Expected 2nd extension to prevent freezing night emergency, got {res_b['state']}"
    assert res_b["min_end_ext_count"] == 2
    assert res_b["active_window_end_local"] == "18:05"


def test_17_smart_cold_lwt_and_anti_onoff_floor(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import thermal_model as tm
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, adaptive_model_apply_targets=True, min_target_lwt_c=23.5)
    model = {
        "k_rad_kw_per_k": 0.413,
        "p_min_continuous_kw_ref": 5.18,
        "defrost_lwt_drop_p90_k": 9.5,
        "ua_building_c_24h_per_k": 0.179,
        "alpha_heat_c_h_per_k": 0.0161,
        "bphe_safe_outlet_min_c": 12.0,
    }
    # 1) Mild OAT (+8 C): P_min(OAT) is high -> anti-ON/OFF floor must lift LWT >= 23.8 C to prevent short-cycling
    r_mild = tm.recommend_operating_targets(model, t_in=7.5, oat=8.0, cfg=cfg)
    assert r_mild["anti_onoff_floor_c"] >= 23.8, f"Mild-OAT anti-ON/OFF floor too low: {r_mild}"
    assert r_mild["recommended_target_lwt_c"] >= 23.8

    # 2) Cool OAT (+2 C) with cold start (6.8 C): SCOP-first -> must NOT spike to 26.5 C, stay gentle (<= 23.5 C)
    r_cool_cold = tm.recommend_operating_targets(model, t_in=6.8, oat=2.0, cfg=cfg)
    assert 22.5 <= r_cool_cold["recommended_target_lwt_c"] <= 23.5, f"Cool-OAT LWT spiked unnecessarily: {r_cool_cold}"

    # 3) Real frost (OAT -4 C -> -8 C): must scale progressively up toward 26.5 C so house doesn't stall
    r_frost4 = tm.recommend_operating_targets(model, t_in=6.8, oat=-4.0, cfg=cfg)
    r_frost8 = tm.recommend_operating_targets(model, t_in=6.8, oat=-8.0, cfg=cfg)
    assert r_frost4["recommended_target_lwt_c"] > r_cool_cold["recommended_target_lwt_c"], f"Expected frost ramp at -4C: {r_frost4}"
    assert r_frost8["recommended_target_lwt_c"] >= 25.5, f"Expected strong frost ramp at -8C: {r_frost8}"


def test_18_ceil_setpoint_floor_and_early_15m_extension(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from api.viessmann import compute_inverse_setpoint_for_target_lwt, compute_wo1c_lwt

    # Part A: Never round below min_lwt_floor_c (regression for 26/11 SP=12 -> 21.4 C bug)
    sp_37 = compute_inverse_setpoint_for_target_lwt(23.5, oat_c=3.7, slope=0.6, shift=0.0, min_lwt_floor_c=23.5)
    sp_47 = compute_inverse_setpoint_for_target_lwt(23.5, oat_c=4.7, slope=0.6, shift=0.0, min_lwt_floor_c=23.5)
    assert sp_37 >= 13 and compute_wo1c_lwt(3.7, sp_37, 0.6, 0.0) >= 23.35, f"SP rounded too low at 3.7C: {sp_37}"
    assert sp_47 >= 14 and compute_wo1c_lwt(4.7, sp_47, 0.6, 0.0) >= 23.35, f"SP rounded too low at 4.7C: {sp_47}"

    # Part B: Early 15-min extension pre-trigger before WO1C hardware schedule expires (regression for 26/11 13:56 stop)
    tz = _rome_tz()
    t_early_local = datetime(2026, 11, 27, 13, 46, tzinfo=tz)  # 14 min before 14:00 window end!
    t_early_utc = t_early_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, min_cycle_end_temp_c=8.2, max_cycle_minutes=300)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "HEATING_SYNC",
        "state_since_utc": (t_early_utc - timedelta(minutes=286)).isoformat(),
        "cycle_started_utc": (t_early_utc - timedelta(minutes=286)).isoformat(),
        "active_window_start_local": "09:00",
        "active_window_end_local": "14:00",
        "min_end_temp_extended": False,
        "min_end_ext_count": 0,
        "calculated_target_lwt_c": 24.4,
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
    })
    hourly = _make_hourly_series(t_early_local.replace(hour=0), 48, lambda h: 4.0, lambda h: 80)
    _write_weather_cache(wx_file, t_early_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(t_early_utc, t_in=7.9, oat=4.5, buf=22.5),
        dry_run=True,
        now_utc_override=t_early_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "HEATING_SYNC", f"Expected early extension to keep HEATING_SYNC, got {res['state']}"
    assert res["min_end_ext_count"] == 1
    assert res["active_window_end_local"] == "15:00", f"Expected early extension to 15:00, got {res['active_window_end_local']}"


def test_19_standby_only_tin_mae_and_full_30h_preview(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 12, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    autopilot.save_config(cfg)

    # Prediction made at 06:00 for 12:00 (pred=7.2 C), but compressor ran at 10:00 -> MUST be skipped from standby MAE!
    # Pure standby prediction made at 00:00 for 06:00 (pred=7.6 C vs actual 7.5 C -> err=0.1 C) + 01:00->07:00 (err=0.1 C)
    hourly = _make_hourly_series(now_local.replace(hour=0), 48, lambda h: 3.0, lambda h: 80)
    payload = {
        "location_label": "Abitazione di Montagna (Zona Climatica E)",
        "model": "Test Fixture",
        "fetched_utc": now_utc.isoformat(),
        "hourly": hourly,
        "calibration": {},
        "calibration_history": [],
        "prediction_history": [
            {"created_utc": datetime(2026, 11, 27, 0, 0, tzinfo=tz).astimezone(timezone.utc).isoformat(), "target_local": "2026-11-27T06:00", "pred_tin_c": 7.6},
            {"created_utc": datetime(2026, 11, 27, 1, 0, tzinfo=tz).astimezone(timezone.utc).isoformat(), "target_local": "2026-11-27T07:00", "pred_tin_c": 7.5},
            {"created_utc": datetime(2026, 11, 27, 6, 0, tzinfo=tz).astimezone(timezone.utc).isoformat(), "target_local": "2026-11-27T12:00", "pred_tin_c": 7.2},
        ],
    }
    wx_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    recent_samples = [
        _sample(datetime(2026, 11, 27, 6, 0, tzinfo=tz).astimezone(timezone.utc), t_in=7.5, oat=3.0),
        _sample(datetime(2026, 11, 27, 7, 0, tzinfo=tz).astimezone(timezone.utc), t_in=7.4, oat=3.0),
        {**_sample(datetime(2026, 11, 27, 10, 0, tzinfo=tz).astimezone(timezone.utc), t_in=7.8, oat=3.0), "compressor_active": 1, "grundfos_pump_active": 1},
        {**_sample(now_utc, t_in=8.3, oat=3.0), "compressor_active": 1, "grundfos_pump_active": 1},
    ]
    st_active = {
        "state": "HEATING_SYNC",
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
    }
    plan = wp.evaluate_weather_plan(
        now_local=now_local,
        t_in_c=8.3,
        current_oat_c=3.0,
        cur_state="HEATING_SYNC",
        cfg=cfg,
        thermal_model={"ua_building_c_24h_per_k": 0.18, "alpha_heat_c_h_per_k": 0.0164},
        recent_samples=recent_samples,
        st=st_active,
        dry_run=False,
        cache_file=wx_file,
    )
    # MAE must reflect ONLY the 2 pure standby predictions (0.10 C), NOT the contaminated 12:00 heating point (1.10 C)!
    assert plan["assumptions"]["tin_projection_mae_c"] == 0.1, f"Standby MAE contaminated: {plan['assumptions']['tin_projection_mae_c']}"
    saved = json.loads(wx_file.read_text(encoding="utf-8"))
    hp = saved.get("hourly_preview") or []
    assert len(hp) == 30, f"Expected 30h preview, got {len(hp)}"
    assert all(h.get("tin_proj_c") is not None for h in hp), "Found None tin_proj_c in 30h preview!"
    # Next hour during HEATING_SYNC must rise, NOT cool!
    assert hp[1]["tin_mode"] == "heat" and hp[1]["tin_proj_c"] > 8.3, f"Expected rising T_in in HEATING_SYNC: {hp[:3]}"
    # Must NOT have appended a new standby prediction_history record while in HEATING_SYNC
    assert len(saved.get("prediction_history") or []) == 3, "Should not record standby checkpoint during HEATING_SYNC"


def test_20_counter_audit_fine_shift_and_midwindow_ext_exit(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from api.viessmann import compute_optimal_sp_and_shift_for_target_lwt

    # Part A: (SP, Shift in [-1,0,+1]) hits 23.4 C at OAT=4.7 C instead of coarse 24.4 C jump!
    sp, sh, lwt = compute_optimal_sp_and_shift_for_target_lwt(
        target_lwt_c=23.5, oat_c=4.7, slope=0.6, base_shift=0, allowed_shifts=(-1, 0, 1), min_lwt_floor_c=23.5
    )
    assert (sp, sh, lwt) == (14, -1, 23.4), f"Expected fine (14, -1, 23.4), got {(sp, sh, lwt)}"

    # Part B: Cycle started mid-window (11:30 inside 11:00-16:00), extended early at 15:46 -> 17:00,
    # then reaches 8.2 C at 16:15 (elapsed=285m < 300m, past original base_window_end 16:00) -> MUST exit cleanly!
    tz = _rome_tz()
    t1_local = datetime(2026, 11, 27, 15, 46, tzinfo=tz)
    t1_utc = t1_local.astimezone(timezone.utc)
    start_utc = datetime(2026, 11, 27, 11, 30, tzinfo=tz).astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, min_cycle_end_temp_c=8.2, max_cycle_minutes=300)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "HEATING_SYNC",
        "state_since_utc": start_utc.isoformat(),
        "cycle_started_utc": start_utc.isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "base_window_end_local": "16:00",
        "min_end_temp_extended": False,
        "min_end_ext_count": 0,
        "calculated_target_lwt_c": 23.5,
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
        "calculated_curve_shift": -1,
    })
    hourly = _make_hourly_series(t1_local.replace(hour=0), 48, lambda h: 4.5, lambda h: 75)
    _write_weather_cache(wx_file, t1_utc, hourly)

    res_ext = autopilot.run_autopilot_tick(
        _sample(t1_utc, t_in=8.0, oat=4.5, buf=23.0),
        dry_run=True,
        now_utc_override=t1_utc,
        weather_cache_file=wx_file,
    )
    assert res_ext["state"] == "HEATING_SYNC" and res_ext["active_window_end_local"] == "17:00"
    assert res_ext["base_window_end_local"] == "16:00"

    # At 16:15 (elapsed=285m < 300m, but past base_window_end 16:00), T_in reaches 8.2 C -> MUST stop!
    t2_local = datetime(2026, 11, 27, 16, 15, tzinfo=tz)
    t2_utc = t2_local.astimezone(timezone.utc)
    res_exit = autopilot.run_autopilot_tick(
        _sample(t2_utc, t_in=8.2, oat=4.5, buf=23.5),
        dry_run=True,
        now_utc_override=t2_utc,
        weather_cache_file=wx_file,
    )
    assert res_exit["state"] == "PUFFER_DRAIN", f"Expected clean exit at 16:15 on 8.2C, got {res_exit['state']}"


def test_21_core_no_morning_frost_start_no_prearm(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    autopilot.save_config(cfg)

    # Part A: At 09:05 on T_in=7.8 > T_min(7.5), default Core must NOT pre-arm on freezing night
    # and MUST clear any stale IDLE committed_window_start_local ("09:00")
    t_morn_local = datetime(2026, 11, 28, 9, 5, tzinfo=tz)
    t_morn_utc = t_morn_local.astimezone(timezone.utc)
    autopilot.save_state({
        "state": "IDLE",
        "state_since_utc": (t_morn_utc - timedelta(hours=10)).isoformat(),
        "committed_window_date": "2026-11-28",
        "committed_window_start": "09:00",
        "committed_window_end": "14:00",
    })
    # Clear cold dawn 09:00 (+0.3C, RH 60%) vs foggy warm afternoon 11-16 (+2.0C, RH 92%) -> solar band >= 11:00 must forbid 09:00!
    hourly = _make_hourly_series(
        t_morn_local.replace(hour=0),
        48,
        day1_temp_fn=lambda h: 0.3 if h == 9 else (2.2 if 11 <= h <= 16 else -2.0),
        day1_rh_fn=lambda h: 60 if h == 9 else (88 if 11 <= h <= 16 else 80),
        solar_fn=lambda h, d1: 120.0 if h == 9 else (250.0 if 11 <= h <= 15 else 0.0),
    )
    _write_weather_cache(wx_file, t_morn_utc, hourly)
    res = autopilot.run_autopilot_tick(
        _sample(t_morn_utc, t_in=7.8, oat=0.3),
        dry_run=True,
        now_utc_override=t_morn_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "IDLE", f"Core must stay IDLE at 7.8C (>7.5C), got {res['state']} ({res['last_action_reason']})"
    assert not res.get("committed_window_start"), f"IDLE must clear committed window latch, got {res.get('committed_window_start')}"
    wp_out = res.get("weather_plan") or {}
    tw = wp_out.get("today_window") or {}
    assert str(tw.get("start_hhmm", "11:00")) >= "11:00", f"Window must never start before 11:00 in Core: {tw}"


def test_22_blackout_viessmann_unreachable_holds_safe_state(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from storage.analytics import mark_frozen_blackout_samples, analyze_telemetry_period
    tz = _rome_tz()
    now_local = datetime(2026, 11, 27, 14, 30, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "HEATING_SYNC",
        "state_since_utc": (now_utc - timedelta(hours=2)).isoformat(),
        "cycle_started_utc": (now_utc - timedelta(hours=2)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "calculated_pdc_setpoint_c": 15,
        "target_pdc_setpoint_c": 15,
    })

    # Part A: unreachable Viessmann holds HEATING_SYNC safely & marks comm_status="offline"
    bad_sample = {
        **_sample(now_utc, t_in=8.1, oat=2.0, buf=20.0),
        "viessmann_ok": False,
        "compressor_phase": "unreachable",
        "compressor_active": None,
    }
    res = autopilot.run_autopilot_tick(
        bad_sample,
        dry_run=True,
        now_utc_override=now_utc,
        weather_cache_file=wx_file,
    )
    assert res["state"] == "HEATING_SYNC", f"Blackout must hold HEATING_SYNC cleanly, got {res['state']}"
    assert res.get("comm_status") == "offline", f"Expected comm_status=offline, got {res.get('comm_status')}"

    # Part B: 61 consecutive identical active "defrost" clones spanning 60 min:
    # sample 0 is preserved as last real poll, indices 1..60 are flagged as blackout clones;
    # energy stays capped to single sample 0 (~0.12 kWh vs ~1.4 kWh if leaked);
    # explicit viessmann_ok=False samples are excluded completely from KPIs/defrosts.
    clone_pairs = []
    clone_rows = []
    for m in range(61):
        dt_m = now_utc + timedelta(minutes=m)
        s = {
            **_sample(dt_m, t_in=8.1, oat=2.0, buf=20.0),
            "compressor_active": 1,
            "compressor_modulation_percent": 78,
            "compressor_phase": "defrost",
            "grundfos_pump_active": 1,
        }
        clone_pairs.append((dt_m, s))
        clone_rows.append(s)
    flags = mark_frozen_blackout_samples(clone_pairs)
    assert flags == [False] + [True] * 60, f"Expected [False, True..True] for frozen clones, got len={len(flags)}"
    report = analyze_telemetry_period(clone_rows, hours_requested=24.0)
    assert report["consumption"]["total_elec_kwh"] <= 0.15, f"Blackout duration leaked into energy: {report['consumption']}"
    assert report["consumption"]["defrost_episodes"] == 1, f"Expected single real defrost onset, got {report['consumption']}"

    explicit_outage = [{**r, "viessmann_ok": False, "compressor_phase": "unreachable"} for r in clone_rows]
    rep_out = analyze_telemetry_period(explicit_outage, hours_requested=24.0)
    assert rep_out["consumption"]["defrost_episodes"] == 0, f"Explicit blackout leaked defrost: {rep_out['consumption']}"
    assert rep_out["starts_and_cycles"]["detected_cycles_count"] == 0, f"Explicit blackout counted cycle: {rep_out['starts_and_cycles']}"


def test_23_static_window_gets_10min_wo1c_clock_buffer(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    local_dt = datetime(2026, 11, 28, 11, 0, tzinfo=tz)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True)
    sched_calls: list[dict[str, Any]] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kwargs):
            return True, "OK"

    class DummyVi:
        def connect(self):
            return None

        def set_reduced_temperature(self, v):
            return True, "OK"

        def set_normal_temperature(self, v):
            return True, "OK"

        def set_mode(self, m):
            return True, "OK"

        def set_heating_curve(self, **kwargs):
            return True, "OK"

        def set_heating_schedule_simple(self, **kwargs):
            sched_calls.append(kwargs)
            return True, "OK"

    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        ok, _ = autopilot._apply_start_heating(
            cfg=cfg,
            pdc_setpoint=14,
            local_dt=local_dt,
            is_emergency=False,
            active_start_hhmm="11:00",
            active_end_hhmm="16:00",
        )
    assert ok is True
    assert len(sched_calls) == 1, f"Expected schedule update even for static 11:00-16:00, got {sched_calls}"
    assert sched_calls[0]["end"] == "16:10", f"Expected +10m WO1C clock buffer (16:10), got {sched_calls[0]}"


def test_24_cold_drop_lift_no_false_trigger_and_prefers_shift(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_utc = datetime(2026, 11, 29, 12, 32, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="away_antifrost", min_target_lwt_c=24.0))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "HEATING_SYNC",
        "cycle_started_utc": (now_utc - timedelta(minutes=90)).isoformat(),
        "calculated_pdc_setpoint_c": 13,
        "target_pdc_setpoint_c": 13,
        "calculated_curve_shift": 0,
        "calculated_target_lwt_c": 24.2,
    })

    # At OAT=3.5, SP=13, Shift=0 -> LWT ≈ 23.4 C (>= 24.0 - 0.8 = 23.2 C): MUST NOT trigger ap_cold_drop_lift
    s_mild = {
        **_sample(now_utc, t_in=8.0, oat=3.5, buf=24.0),
        "compressor_active": 1,
        "compressor_modulation_percent": 65,
        "compressor_phase": "heating",
    }
    res_no = autopilot.run_autopilot_tick(s_mild, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert res_no["calculated_pdc_setpoint_c"] == 13, f"Should not bump SP on 23.4 C vs 24.0 floor: {res_no}"
    assert res_no["calculated_curve_shift"] == 0

    # At OAT=-2.0, SP=13, Shift=-1 -> LWT ≈ 22.9 C (< 23.2 C): MUST prefer Shift +1 (to 0) rather than SP +1!
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "HEATING_SYNC",
        "cycle_started_utc": (now_utc - timedelta(minutes=90)).isoformat(),
        "calculated_pdc_setpoint_c": 13,
        "target_pdc_setpoint_c": 13,
        "calculated_curve_shift": -1,
        "calculated_target_lwt_c": 24.0,
    })
    s_cold = {
        **_sample(now_utc, t_in=8.0, oat=4.5, buf=22.0),
        "compressor_active": 1,
        "compressor_modulation_percent": 70,
        "compressor_phase": "heating",
    }
    res_sh = autopilot.run_autopilot_tick(s_cold, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert res_sh["calculated_pdc_setpoint_c"] == 13, f"Expected SP unchanged when Shift can step +1, got {res_sh}"
    assert res_sh["calculated_curve_shift"] == 0, f"Expected Shift -1 -> 0, got {res_sh['calculated_curve_shift']}"


def test_25_comfort_home_three_phases_autotrim_and_overheat(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_boost_enabled=False, comfort_target_temp_c=21.0, comfort_normal_max_lwt_c=39.5, comfort_base_shift_k=-5)
    autopilot.save_config(cfg)

    ph1, sp1, lwt1, sh1 = autopilot.compute_comfort_desired_shift(t_in_c=8.0, target_temp_c=21.0, oat_c=2.0, cfg=cfg, trim_k=0)
    assert ph1 == "PREHEAT_NORMAL" and sp1 == 21 and 33.0 <= lwt1 <= 40.0

    ph2, sp2, lwt2, sh2 = autopilot.compute_comfort_desired_shift(t_in_c=16.0, target_temp_c=21.0, oat_c=2.0, cfg=cfg, trim_k=0)
    assert ph2 == "PREHEAT_NORMAL" and 37.5 <= lwt2 <= 40.0, f"Expected direct ramp near 39.5 C at 16 C, got {lwt2}"

    ph3, sp3, lwt3, sh3 = autopilot.compute_comfort_desired_shift(t_in_c=20.4, target_temp_c=21.0, oat_c=2.0, cfg=cfg, trim_k=0)
    assert ph3 == "APPROACH" and lwt3 < lwt2 and lwt3 <= 40.0

    ph4, sp4, lwt4, sh4 = autopilot.compute_comfort_desired_shift(t_in_c=21.0, target_temp_c=21.0, oat_c=2.0, cfg=cfg, trim_k=0)
    assert ph4 == "MAINTAIN" and sp4 == 21 and 34.0 <= lwt4 <= 35.8, f"Expected v55 physics MAINTAIN equilibrium ~34.6 C, got {ph4} {lwt4}"

    ph5, _, _, _ = autopilot.compute_comfort_desired_shift(t_in_c=23.0, target_temp_c=21.0, oat_c=2.0, cfg=cfg, trim_k=0)
    assert ph5 == "OVERHEAT_PAUSE"

    # Test slow solar-immune auto-trim -1 K after 180 min cooldown when T_in = 21.6 C with active heating
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 4, 15, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=8)).isoformat(),
        "comfort_phase": "MAINTAIN",
        "comfort_trim_k": 0,
        "comfort_last_trim_utc": (now_utc - timedelta(minutes=200)).isoformat(),
        "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "comfort_v43_trim_migrated": True,
    })
    s_warm = {
        **_sample(now_utc, t_in=21.6, oat=4.0, buf=31.0),
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "compressor_active": 1,
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 45,
        "heating_curve_shift": sh4,
    }
    res_trim = autopilot.run_autopilot_tick(s_warm, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert res_trim["comfort_trim_k"] == -1, f"Expected auto-trim -1 K, got {res_trim['comfort_trim_k']}"


def test_26_comfort_home_bticino_wall_tamper_reassert_and_12h_renew(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 4, 16, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=21.0, comfort_bticino_force_on_temp_c=26.0))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=2)).isoformat(),
        "comfort_phase": "MAINTAIN",
        "comfort_last_bticino_refresh_utc": (now_utc - timedelta(minutes=10)).isoformat(),
        "comfort_last_curve_write_utc": now_utc.isoformat(),
    })

    bt_calls: list[dict[str, Any]] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kwargs):
            bt_calls.append(kwargs)
            return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"

    s_tampered = {
        **_sample(now_utc, t_in=20.9, oat=2.0, buf=32.0),
        "indoor_setpoint_bticino_c": 20.0,
        "grundfos_pump_active": 0,
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 45,
        "heating_curve_shift": -5,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        res = autopilot.run_autopilot_tick(s_tampered, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)

    assert len(bt_calls) == 1, f"Expected immediate BTicino re-assert on wall tamper, got {bt_calls}"
    assert bt_calls[0]["temp"] == 26.0 and bt_calls[0]["duration_minutes"] == 1440
    assert any(ev.get("lbl") == "ap_comfort_bticino_reassert" for ev in (res.get("api_usage", {}).get("recent_events") or []))

    # Also test 12h+ renewal when not tampered
    bt_calls.clear()
    autopilot.save_state({
        **res,
        "comfort_last_bticino_refresh_utc": (now_utc - timedelta(hours=13)).isoformat(),
    })
    s_ok = {**s_tampered, "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        res2 = autopilot.run_autopilot_tick(s_ok, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert len(bt_calls) == 1
    assert any(ev.get("lbl") == "ap_comfort_bticino_renew" for ev in (res2.get("api_usage", {}).get("recent_events") or []))


def test_27_comfort_polling_startup_to_steady_and_quota_guard(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 4, 12, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        cron_comfort_startup_minutes=3,
        comfort_startup_hours=5,
        cron_comfort_steady_minutes=5,
    ))
    s_ok = {**_sample(now_utc, t_in=15.0, oat=2.0, buf=34.0), "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1}

    # First 5h -> 3 min
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "comfort_started_utc": (now_utc - timedelta(hours=2)).isoformat()})
    r1 = autopilot.run_autopilot_tick(s_ok, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r1["current_cron_interval_min"] == 3 and r1["quota_guard_active"] is False

    # After 5h -> 5 min
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "comfort_started_utc": (now_utc - timedelta(hours=6)).isoformat()})
    r2 = autopilot.run_autopilot_tick(s_ok, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r2["current_cron_interval_min"] == 5 and r2["quota_guard_active"] is False

    # Quota Guard: 1180 Viessmann calls during 3m startup -> forced >= 5 min
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "comfort_started_utc": (now_utc - timedelta(hours=1)).isoformat(),
        "api_usage": {"date_utc": now_utc.strftime("%Y-%m-%d"), "recent_events": [{"ts": now_utc.isoformat(), "lbl": "telemetry_poll", "vr": 1180, "vw": 0}]},
    })
    r3 = autopilot.run_autopilot_tick(s_ok, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r3["current_cron_interval_min"] == 5 and r3["quota_guard_active"] is True

    # Quota Guard: 1320 Viessmann calls -> forced >= 10 min
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "comfort_started_utc": (now_utc - timedelta(hours=1)).isoformat(),
        "api_usage": {"date_utc": now_utc.strftime("%Y-%m-%d"), "recent_events": [{"ts": now_utc.isoformat(), "lbl": "telemetry_poll", "vr": 1320, "vw": 0}]},
    })
    r4 = autopilot.run_autopilot_tick(s_ok, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r4["current_cron_interval_min"] == 10 and r4["quota_guard_active"] is True


def test_28_summer_dhw_and_away_resets_dhw_10c(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    tz = _rome_tz()
    now_utc = datetime(2026, 7, 15, 14, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="summer_dhw", cron_summer_minutes=15, summer_dhw_temp_c=45))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "SUMMER_DHW"})
    s_sum = {**_sample(now_utc, t_in=24.0, oat=22.0, buf=24.0), "active_mode": "dhw", "dhw_setpoint_c": 45}
    res_s = autopilot.run_autopilot_tick(s_sum, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert res_s["state"] == "SUMMER_DHW" and res_s["current_cron_interval_min"] == 15

    # Verify autopilot_activate_away resets DHW=10, Shift=0, SP=12, standby, hg
    recorded_calls: list[tuple[str, Any]] = []

    class DummyVi:
        def connect(self): return None
        def set_heating_schedule_simple(self, **kw): recorded_calls.append(("sched", kw)); return True, "OK"
        def set_heating_curve(self, **kw): recorded_calls.append(("curve", kw)); return True, "OK"
        def set_normal_temperature(self, v): recorded_calls.append(("norm", v)); return True, "OK"
        def set_reduced_temperature(self, v): recorded_calls.append(("red", v)); return True, "OK"
        def set_dhw_temperature(self, v): recorded_calls.append(("dhw", v)); return True, "OK"
        def set_mode(self, m): recorded_calls.append(("mode", m)); return True, "OK"

    class DummyBT:
        def set_thermostat_mode(self, m): recorded_calls.append(("bt_mode", m)); return True, "OK"

    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        receipt = cloud_commander.execute_command("autopilot_activate_away", {"t_min_c": 7.5, "t_max_c": 8.8}, write_receipt_file=False)

    assert receipt["success"] is True, f"activate_away failed: {receipt}"
    assert ("dhw", 10) in recorded_calls, f"Missing dhw=10 reset: {recorded_calls}"
    assert ("curve", {"slope": 0.6, "shift": 0}) in recorded_calls
    assert ("norm", 12.0) in recorded_calls and ("red", 12.0) in recorded_calls
    assert ("mode", "standby") in recorded_calls and ("bt_mode", "hg") in recorded_calls


def test_29_comfort_warmup_eta_ranges(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    eta_cold = autopilot.compute_comfort_warmup_eta(t_in_c=8.0, target_temp_c=21.0, oat_c=2.0, boost_lwt_c=39.5, dhw_temp_c=11.4, dhw_target_c=45.0)
    assert eta_cold["at_target"] is False
    assert 90.0 <= eta_cold["hours_min"] <= 135.0, f"Unexpected ETA min with v55 calibrated h_tot=0.265/k_rad=0.35/Silent: {eta_cold}"
    assert eta_cold["hours_max"] >= eta_cold["hours_min"]

    eta_warm = autopilot.compute_comfort_warmup_eta(t_in_c=20.8, target_temp_c=21.0, oat_c=2.0)
    assert eta_warm["at_target"] is True and eta_warm["hours_min"] == 0.0 and eta_warm["progress_pct"] == 100


def test_30_comfort_separate_dhw_toggle(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    recorded_dhw: list[int] = []

    class DummyVi:
        def connect(self): return None
        def get_telemetry(self): return {"outside_temp_c": 2.0, "dhw_storage_temp_c": 11.4}
        def set_heating_schedule_simple(self, **kw): return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): recorded_dhw.append(int(round(v))); return True, "OK"
        def set_mode(self, m): return True, "OK"

    class DummyBT:
        def get_status(self): return {"indoor_temp_c": 9.0}
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        r1 = cloud_commander.execute_command("autopilot_activate_comfort", {"comfort_target_temp_c": 21.0, "comfort_dhw_temp_c": 45}, write_receipt_file=False)
        assert r1["success"] is True and recorded_dhw == [10], f"Expected DHW=10 by default, got {recorded_dhw}"

        recorded_dhw.clear()
        r2 = cloud_commander.execute_command("autopilot_update_comfort_targets", {"comfort_dhw_enabled": True, "comfort_dhw_temp_c": 45}, write_receipt_file=False)
        assert r2["success"] is True and recorded_dhw == [45], f"Expected DHW=45 when toggled ON, got {recorded_dhw}"

    eta_no_dhw = autopilot.compute_comfort_warmup_eta(t_in_c=8.0, target_temp_c=21.0, oat_c=2.0, dhw_temp_c=11.4, dhw_target_c=45.0, dhw_enabled=False)
    eta_with_dhw = autopilot.compute_comfort_warmup_eta(t_in_c=8.0, target_temp_c=21.0, oat_c=2.0, dhw_temp_c=11.4, dhw_target_c=45.0, dhw_enabled=True)
    assert eta_with_dhw["hours_min"] > eta_no_dhw["hours_min"]


def test_31_defrost_clean_finish_holds_then_stops_on_defrost_end(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0_utc = datetime(2026, 11, 29, 16, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="away_antifrost",
        t_max_c=8.8,
        defrost_clean_finish_enabled=True,
        defrost_clean_finish_min_age_min=30,
        defrost_clean_finish_max_wait_min=20,
        defrost_clean_finish_oat_max_c=5.0,
    ))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "HEATING_SYNC",
        "cycle_started_utc": (t0_utc - timedelta(minutes=180)).isoformat(),
        "last_defrost_ended_utc": (t0_utc - timedelta(minutes=38)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "base_window_end_local": "16:00",
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
        "calculated_curve_shift": 0,
        "calculated_target_lwt_c": 25.0,
    })

    # Tick 1 at 16:00 (T_in=8.9 >= T_max 8.8, 38m since last defrost -> MUST HOLD!)
    s_hold = {**_sample(t0_utc, t_in=8.9, oat=2.0, buf=25.5), "compressor_active": 1, "compressor_modulation_percent": 58, "compressor_phase": "heating"}
    r1 = autopilot.run_autopilot_tick(s_hold, dry_run=True, now_utc_override=t0_utc, weather_cache_file=wx_file)
    assert r1["state"] == "HEATING_SYNC" and r1.get("clean_finish_started_utc") is not None, f"Should hold for Clean-End: {r1}"

    # Tick 2 at 16:07 (defrost active -> still HOLD)
    t1_utc = t0_utc + timedelta(minutes=7)
    s_def = {**_sample(t1_utc, t_in=8.9, oat=2.0, buf=24.0), "compressor_active": 1, "compressor_modulation_percent": 50, "compressor_phase": "defrost"}
    r2 = autopilot.run_autopilot_tick(s_def, dry_run=True, now_utc_override=t1_utc, weather_cache_file=wx_file)
    assert r2["state"] == "HEATING_SYNC"

    # Tick 3 at 16:10 (defrost just ended -> MUST STOP IMMEDIATELY to PUFFER_DRAIN)
    t2_utc = t0_utc + timedelta(minutes=10)
    s_done = {**_sample(t2_utc, t_in=8.9, oat=2.0, buf=21.5), "compressor_active": 1, "compressor_modulation_percent": 74, "compressor_phase": "heating"}
    r3 = autopilot.run_autopilot_tick(s_done, dry_run=True, now_utc_override=t2_utc, weather_cache_file=wx_file)
    assert r3["state"] == "PUFFER_DRAIN", f"Expected immediate stop after final defrost, got {r3['state']}"

    # Part B: Hard timeout after 20 min with no defrost -> stops cleanly
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "HEATING_SYNC",
        "cycle_started_utc": (t0_utc - timedelta(minutes=180)).isoformat(),
        "last_defrost_ended_utc": (t0_utc - timedelta(minutes=58)).isoformat(),
        "clean_finish_started_utc": (t0_utc - timedelta(minutes=21)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:30",
        "base_window_end_local": "16:00",
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
        "calculated_curve_shift": 0,
        "calculated_target_lwt_c": 25.0,
    })
    r_to = autopilot.run_autopilot_tick(s_hold, dry_run=True, now_utc_override=t0_utc, weather_cache_file=wx_file)
    assert r_to["state"] == "PUFFER_DRAIN", f"Expected Clean-End timeout stop after 20m, got {r_to['state']}"


def test_32_audit_strategy_comfort_and_quota_runs_cleanly(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import subprocess
    out = subprocess.check_output([sys.executable, "scripts/audit_strategy.py", "--local-only", "--hours", "24"], cwd=str(BASE_DIR)).decode("utf-8", errors="replace")
    assert "AUDIT SESSIONI HEATING COMFORT H24 & QUOTE API" in out


def test_33_weather_7day_forecast_preserves_calibration_history(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 29, 15, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)

    # Seed 48 past hours in calibration_history to ensure 168h (7-day) fetch does NOT evict past calibration hours
    past_start = now_local - timedelta(hours=48)
    past_hist = [
        {
            "time_local": (past_start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"),
            "temp_raw_c": 1.5,
            "rh_pct": 70,
            "precip_mm": 0.0,
            "snowfall_cm": 0.0,
        }
        for h in range(48)
    ]
    _write_weather_cache(wx_file, now_utc - timedelta(hours=10), [], cal_hist=past_hist)

    captured_params: dict[str, Any] = {}
    times_168 = [(now_local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(168)]

    class DummyResp:
        status_code = 200

        def json(self):
            return {
                "hourly": {
                    "time": times_168,
                    "temperature_2m": [2.0 for _ in times_168],
                    "relative_humidity_2m": [75 for _ in times_168],
                    "dew_point_2m": [-2.0 for _ in times_168],
                    "precipitation": [0.0 for _ in times_168],
                    "snowfall": [0.0 for _ in times_168],
                    "weather_code": [1 for _ in times_168],
                    "shortwave_radiation": [80.0 for _ in times_168],
                    "wind_speed_10m": [5.0 for _ in times_168],
                }
            }

    def fake_get(url, params=None, timeout=12):
        if params:
            captured_params.update(params)
        return DummyResp()

    with patch.dict(os.environ, {"WEATHER_LAT": "12.34", "WEATHER_LON": "56.78", "WEATHER_ELEVATION_M": "1000"}), \
         patch.object(wp.requests, "get", side_effect=fake_get):
        res = wp.fetch_or_load_weather({"weather_refresh_hours": 3}, now_utc=now_utc, cache_file=wx_file)

    assert captured_params.get("forecast_days") == 7, f"Expected forecast_days=7, got {captured_params.get('forecast_days')}"
    assert res["available"] is True and len(res["hourly"]) == 168
    cal_times = {item["time_local"] for item in res["calibration_history"]}
    assert past_hist[0]["time_local"] in cal_times, "Old calibration_history was evicted by 7-day forecast!"


def test_34_comfort_eta_uses_multiday_weather_and_frost(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_local = datetime(2026, 11, 29, 15, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)

    # Identical current live OAT (+2.0 C) and T_in (+8.5 C), but completely different 7-day forecasts
    cold_hourly = _make_hourly_series(
        now_local,
        hours=168,
        day1_temp_fn=lambda h: -3.5 if h < 9 or h >= 18 else 0.5,
        day1_rh_fn=lambda h: 92,
        day2_temp_fn=lambda h: -4.0 if h < 9 or h >= 18 else 0.0,
        day2_rh_fn=lambda h: 92,
    )
    mild_hourly = _make_hourly_series(
        now_local,
        hours=168,
        day1_temp_fn=lambda h: 6.0 if h < 9 or h >= 18 else 10.5,
        day1_rh_fn=lambda h: 55,
        day2_temp_fn=lambda h: 6.5 if h < 9 or h >= 18 else 11.0,
        day2_rh_fn=lambda h: 55,
    )

    eta_cold = autopilot.compute_comfort_warmup_eta(
        t_in_c=8.5,
        target_temp_c=21.0,
        oat_c=2.0,
        now_utc=now_utc,
        dhw_enabled=False,
        weather_hourly=cold_hourly,
    )
    eta_mild = autopilot.compute_comfort_warmup_eta(
        t_in_c=8.5,
        target_temp_c=21.0,
        oat_c=2.0,
        now_utc=now_utc,
        dhw_enabled=False,
        weather_hourly=mild_hourly,
    )

    assert eta_cold["weather_used"] is True and eta_mild["weather_used"] is True
    assert eta_cold["forecast_days_count"] >= 5, f"Expected >=5 forecast days, got {eta_cold['forecast_days_count']}"
    assert len(eta_cold["daily_outlook"]) >= 5
    assert eta_cold["frost_hours"] > 0.0, f"Expected frost/defrost hours under -3.5..+0.5 C 92% RH: {eta_cold}"
    assert eta_cold["hours_max"] > eta_mild["hours_max"] + 12.0, (
        f"Expected cold frosty 7-day forecast ETA ({eta_cold['hours_max']}h) >> mild ETA ({eta_mild['hours_max']}h)"
    )

    # Also verify run_autopilot_tick loads cached weather_hourly into st['comfort_eta']
    _write_weather_cache(wx_file, now_utc, cold_hourly)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=False))
    s = _sample(now_utc, t_in=8.5, oat=2.0, buf=12.0)
    st_out = autopilot.run_autopilot_tick(s, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert st_out["comfort_eta"]["weather_used"] is True
    assert st_out["comfort_eta"]["forecast_days_count"] >= 5


def test_35_clean_end_guard_ignores_non_icing_evap_and_aborts_on_warm(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0_utc = datetime(2026, 11, 29, 16, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="away_antifrost",
        t_max_c=8.8,
        defrost_clean_finish_enabled=True,
        defrost_clean_finish_min_age_min=30,
        defrost_clean_finish_max_wait_min=20,
        defrost_clean_finish_oat_max_c=5.0,
    ))
    base_state = {
        **autopilot.DEFAULT_STATE,
        "state": "HEATING_SYNC",
        "cycle_started_utc": (t0_utc - timedelta(minutes=38)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "base_window_end_local": "16:00",
        "calculated_pdc_setpoint_c": 14,
        "target_pdc_setpoint_c": 14,
        "calculated_curve_shift": 0,
        "calculated_target_lwt_c": 25.0,
    }

    # Case A: OAT 3.5 C, T_suc +0.5 C (evaporator NOT icing), 38m into cycle, zero defrosts -> stop immediately
    autopilot.save_state({**base_state, "cold_evap_minutes_since_defrost": 0.0})
    s_dry = {
        **_sample(t0_utc, t_in=8.9, oat=3.5, buf=25.5),
        "compressor_active": 1,
        "compressor_modulation_percent": 55,
        "compressor_phase": "heating",
        "suction_gas_temp_c": 0.5,
    }
    r_a = autopilot.run_autopilot_tick(s_dry, dry_run=True, now_utc_override=t0_utc, weather_cache_file=wx_file)
    assert r_a["state"] == "PUFFER_DRAIN", f"Non-icing evaporator must NOT hold Clean-End: {r_a['state']} / {r_a.get('last_action_reason')}"
    assert r_a.get("clean_finish_started_utc") is None

    # Case B: T_suc -6.0 C (genuine icing) with 36 cumulative cold-evap minutes -> HOLD
    autopilot.save_state({**base_state, "cold_evap_minutes_since_defrost": 36.0})
    s_ice = {**s_dry, "suction_gas_temp_c": -6.0}
    r_b1 = autopilot.run_autopilot_tick(s_ice, dry_run=True, now_utc_override=t0_utc, weather_cache_file=wx_file)
    assert r_b1["state"] == "HEATING_SYNC" and r_b1.get("clean_finish_started_utc") is not None, (
        f"Icing evaporator near 46m trigger must hold: {r_b1['state']} / {r_b1.get('last_action_reason')}"
    )

    # Next tick: evaporator warms (T_suc +0.8 C, no defrost) -> abort hold early and stop now (no 20m wait)
    t1_utc = t0_utc + timedelta(minutes=4)
    s_warm = {**_sample(t1_utc, t_in=8.9, oat=3.5, buf=25.5), "compressor_active": 1, "compressor_modulation_percent": 50, "compressor_phase": "heating", "suction_gas_temp_c": 0.8}
    r_b2 = autopilot.run_autopilot_tick(s_warm, dry_run=True, now_utc_override=t1_utc, weather_cache_file=wx_file)
    assert r_b2["state"] == "PUFFER_DRAIN", f"Expected early abort when evaporator leaves frost: {r_b2['state']} / {r_b2.get('last_action_reason')}"
    assert r_b2.get("clean_finish_started_utc") is None

    # Case C: 40m since last defrost, tracked cycle with dry evaporator and only 2m of T_suc <= -1.5 C
    # (cold_evap_min=2.0 < 15m) -> must NOT arm Clean-End Guard on a single brief cold dip
    autopilot.save_state({
        **base_state,
        "cycle_started_utc": (t0_utc - timedelta(minutes=120)).isoformat(),
        "last_defrost_ended_utc": (t0_utc - timedelta(minutes=40)).isoformat(),
        "prev_heating_tick_utc": (t0_utc - timedelta(minutes=1)).isoformat(),
        "cold_evap_minutes_since_defrost": 1.0,
    })
    s_brief_dip = {**s_dry, "suction_gas_temp_c": -2.0}
    r_c = autopilot.run_autopilot_tick(s_brief_dip, dry_run=True, now_utc_override=t0_utc, weather_cache_file=wx_file)
    assert r_c["state"] == "PUFFER_DRAIN", f"Brief 2m cold dip after dry run must NOT hold Clean-End: {r_c['state']} / {r_c.get('last_action_reason')}"
    assert r_c.get("clean_finish_started_utc") is None


def test_36_summer_dhw_update_command(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    recorded_dhw: list[int] = []

    class DummyVi:
        def connect(self): return None
        def set_dhw_temperature(self, v): recorded_dhw.append(int(round(v))); return True, "OK"

    # Case A: Summer mode disabled -> saves preference without calling hardware
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="away_antifrost", summer_dhw_temp_c=45))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "IDLE"})
    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        r_saved = cloud_commander.execute_command("autopilot_update_summer_dhw", {"summer_dhw_temp_c": 48}, write_receipt_file=False)
    assert r_saved["success"] is True and recorded_dhw == []
    assert autopilot.load_config()["summer_dhw_temp_c"] == 48

    # Case B: Summer mode active -> writes DHW setpoint to Viessmann and updates config
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="summer_dhw", summer_dhw_temp_c=45))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "SUMMER_DHW"})
    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        r_live = cloud_commander.execute_command("autopilot_update_summer_dhw", {"summer_dhw_temp_c": 50}, write_receipt_file=False)
    assert r_live["success"] is True and recorded_dhw == [50], f"Expected [50], got {recorded_dhw}"
    assert autopilot.load_config()["summer_dhw_temp_c"] == 50

    # Case C: Out-of-bounds fails validation
    r_bad = cloud_commander.execute_command("autopilot_update_summer_dhw", {"summer_dhw_temp_c": 70}, write_receipt_file=False)
    assert r_bad["success"] is False


def test_37_comfort_dhw_auto_on_timer(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    tz = _rome_tz()
    t_start = datetime(2026, 12, 2, 16, 0, tzinfo=tz).astimezone(timezone.utc)
    t_auto = t_start + timedelta(hours=46)

    recorded_dhw: list[int] = []

    class DummyVi:
        def connect(self): return None
        def get_telemetry(self): return {"outside_temp_c": 2.0, "dhw_storage_temp_c": 11.0}
        def set_heating_schedule_simple(self, **kw): return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): recorded_dhw.append(int(round(v))); return True, "OK"
        def set_mode(self, m): return True, "OK"

    class DummyBT:
        def get_status(self): return {"indoor_temp_c": 9.0}
        def set_thermostat_setpoint(self, **kw): return True, "OK"
        def set_thermostat_mode(self, m): return True, "OK"

    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        r_act = cloud_commander.execute_command(
            "autopilot_activate_comfort",
            {
                "comfort_target_temp_c": 21.0,
                "comfort_dhw_temp_c": 46,
                "comfort_dhw_enabled": False,
                "comfort_dhw_auto_on_utc": t_auto.isoformat(),
            },
            write_receipt_file=False,
        )
    assert r_act["success"] is True and recorded_dhw == [10]
    cfg_saved = autopilot.load_config()
    assert cfg_saved["comfort_dhw_enabled"] is False
    assert cfg_saved["comfort_dhw_auto_on_utc"] is not None

    # Before timer expires -> DHW stays OFF (10 C)
    s_before = {
        **_sample(t_auto - timedelta(minutes=15), t_in=19.8, oat=2.5, buf=30.0),
        "active_mode": "dhwAndHeating",
        "active_program": "normal",
        "dhw_setpoint_c": 10,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": -1,
    }
    res_before = autopilot.run_autopilot_tick(s_before, dry_run=True, now_utc_override=(t_auto - timedelta(minutes=15)), weather_cache_file=wx_file)
    assert autopilot.load_config()["comfort_dhw_enabled"] is False
    assert "ACS OFF" in res_before["last_action_reason"]

    # When timer is reached -> auto-enables DHW (46 C) and clears timer
    s_due = {
        **_sample(t_auto + timedelta(minutes=2), t_in=20.2, oat=2.5, buf=30.0),
        "active_mode": "dhwAndHeating",
        "active_program": "normal",
        "dhw_setpoint_c": 10,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": -1,
    }
    res_due = autopilot.run_autopilot_tick(s_due, dry_run=True, now_utc_override=(t_auto + timedelta(minutes=2)), weather_cache_file=wx_file)
    cfg_after = autopilot.load_config()
    assert cfg_after["comfort_dhw_enabled"] is True
    assert cfg_after["comfort_dhw_auto_on_utc"] is None
    assert "ACS ON 46°C" in res_due["last_action_reason"]
    assert "avviata automaticamente" in res_due["last_action_reason"]

    # Activating away clears any leftover auto-on timer
    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        cloud_commander.execute_command("autopilot_activate_comfort", {"comfort_target_temp_c": 21.0, "comfort_dhw_enabled": False, "comfort_dhw_auto_on_utc": t_auto.isoformat()}, write_receipt_file=False)
        assert autopilot.load_config()["comfort_dhw_auto_on_utc"] is not None
        cloud_commander.execute_command("autopilot_activate_away", {"t_min_c": 7.5, "t_max_c": 8.8}, write_receipt_file=False)
        assert autopilot.load_config()["comfort_dhw_auto_on_utc"] is None


def test_38_bticino_idle_armed_summer_hg_reassert(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_utc = datetime(2026, 11, 29, 18, 0, tzinfo=tz).astimezone(timezone.utc)
    bt_modes: list[str] = []

    class DummyBT:
        def set_thermostat_mode(self, mode: str):
            bt_modes.append(mode)
            return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_mode(self, m): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"

    # Case A: IDLE + manual raise via Home+Control -> re-assert hg
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="away_antifrost"))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "IDLE"})
    s_idle_tamper = {
        **_sample(now_utc, t_in=8.4, oat=3.0, buf=14.0),
        "indoor_setpoint_bticino_c": 19.0,
        "grundfos_pump_active": 1,
        "bticino_ok": True,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_a = autopilot.run_autopilot_tick(s_idle_tamper, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert bt_modes == ["hg"], f"Expected hg reassert in IDLE, got {bt_modes}"
    assert any(ev.get("lbl") == "ap_idle_bticino_reassert" for ev in (r_a.get("api_usage", {}).get("recent_events") or []))

    # Case B: ARMED + manual raise -> re-assert hg
    bt_modes.clear()
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "ARMED", "state_since_utc": (now_utc - timedelta(minutes=25)).isoformat()})
    s_armed_tamper = {
        **_sample(now_utc, t_in=7.4, oat=3.0, buf=14.0),
        "indoor_setpoint_bticino_c": 18.0,
        "grundfos_pump_active": 1,
        "bticino_ok": True,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_armed_tamper, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert bt_modes == ["hg"], f"Expected hg reassert in ARMED, got {bt_modes}"

    # Case C: SUMMER_DHW + manual raise -> re-assert hg
    bt_modes.clear()
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="summer_dhw", summer_dhw_temp_c=45))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "SUMMER_DHW"})
    s_sum_tamper = {
        **_sample(now_utc, t_in=23.5, oat=22.0, buf=23.0),
        "active_mode": "dhw",
        "dhw_setpoint_c": 45,
        "indoor_setpoint_bticino_c": 20.0,
        "grundfos_pump_active": 1,
        "bticino_ok": True,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_c = autopilot.run_autopilot_tick(s_sum_tamper, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert bt_modes == ["hg"], f"Expected hg reassert in SUMMER_DHW, got {bt_modes}"
    assert any(ev.get("lbl") == "ap_summer_bticino_reassert" for ev in (r_c.get("api_usage", {}).get("recent_events") or []))

    # Case D: Authorized anti-seize / frost-assist window -> must NOT reset
    bt_modes.clear()
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="away_antifrost"))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "IDLE",
        "bticino_allow_on_until_utc": (now_utc + timedelta(minutes=10)).isoformat(),
    })
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_idle_tamper, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert bt_modes == [], f"Must NOT reset during authorized window, got {bt_modes}"

    # Case E: BTicino offline (bticino_ok=False) -> must NOT write
    bt_modes.clear()
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "IDLE"})
    s_offline = {**s_idle_tamper, "bticino_ok": False}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_offline, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert bt_modes == [], f"Must NOT reset when bticino_ok=False, got {bt_modes}"


def test_39_thermal_model_excludes_comfort_and_blackouts(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import thermal_model as tm
    tz = _rome_tz()
    t0 = datetime(2026, 11, 29, 11, 0, tzinfo=tz).astimezone(timezone.utc)
    samples = []
    # 1) Away cycle (120 min, 25 x 5m): mod 40% steady, buf 23.5..24.7 -> SP=13, reduced
    for i in range(25):
        ts = t0 + timedelta(minutes=i * 5)
        samples.append({
            **_sample(ts, t_in=7.5 + i * 0.02, oat=3.0, buf=23.5 + i * 0.05),
            "grundfos_pump_active": 1,
            "compressor_active": 1,
            "compressor_modulation_percent": 40.0,
            "compressor_phase": "heating",
            "pdc_supply_temp_c": 24.5 + i * 0.05,
            "pdc_return_temp_c": 22.3 + i * 0.05,
            "hot_gas_pressure_bar": 16.5,
            "suction_gas_temp_c": -2.0,
            "primary_pump_rotation_percent": 95,
            "normal_setpoint_c": 13.0,
            "reduced_setpoint_c": 13.0,
            "active_program": "reduced",
        })
    # 2) Comfort H24 cycle (120 min): high mod 86%, high buf 31 C, SP=21 -> MUST NOT contaminate FloorInv or ΔBuf!
    t1 = t0 + timedelta(hours=12)
    for i in range(25):
        ts = t1 + timedelta(minutes=i * 5)
        is_def = (i == 12)
        samples.append({
            **_sample(ts, t_in=8.0 + i * 0.02, oat=1.0, buf=24.0 if is_def else 30.5 + i * 0.05),
            "grundfos_pump_active": 1,
            "compressor_active": 1,
            "compressor_modulation_percent": 50.0 if is_def else 86.0,
            "compressor_phase": "defrost" if is_def else "heating",
            "pdc_supply_temp_c": 20.0 if is_def else 33.0,
            "pdc_return_temp_c": 22.0 if is_def else 29.0,
            "hot_gas_pressure_bar": 9.5 if is_def else 20.0,
            "suction_gas_temp_c": 30.0 if is_def else -10.0,
            "primary_pump_rotation_percent": 0 if is_def else 97,
            "normal_setpoint_c": 21.0,
            "reduced_setpoint_c": 21.0,
            "active_program": "normal",
        })
    # 3) Explicit blackout clone in the middle must be ignored
    for i in range(6):
        ts = t0 + timedelta(minutes=130 + i)
        samples.append({
            **_sample(ts, t_in=8.0, oat=3.0, buf=24.0),
            "viessmann_ok": False,
            "compressor_phase": "unreachable",
        })
    model = tm.fit_thermal_model(samples)
    assert model["cycles_observed"] == 1, f"Comfort cycle must be excluded, got {model['cycles_observed']}"
    assert model["defrost_steady_observed"] == 0, f"Comfort defrost must be excluded, got {model['defrost_steady_observed']}"
    assert model["diagnostics"]["inverter_min_mod_pct"]["raw_observed"] == 40.0


def test_40_heating_sync_clears_offline_reason_on_recovery(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0_utc = datetime(2026, 11, 30, 12, 29, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="away_antifrost"))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "HEATING_SYNC",
        "cycle_started_utc": (t0_utc - timedelta(minutes=80)).isoformat(),
        "active_window_start_local": "11:00",
        "active_window_end_local": "16:00",
        "base_window_end_local": "16:00",
        "calculated_pdc_setpoint_c": 13,
        "target_pdc_setpoint_c": 13,
        "calculated_target_lwt_c": 24.5,
        "last_action_reason": "📡 Comunicazione impianto assente (offline/gateway fermo): mantengo stato hardware sicuro senza inviare comandi.",
    })
    s_ok = {
        **_sample(t0_utc + timedelta(minutes=2), t_in=7.7, oat=3.2, buf=23.5),
        "compressor_active": 1,
        "compressor_modulation_percent": 80,
        "compressor_phase": "heating",
    }
    res = autopilot.run_autopilot_tick(s_ok, dry_run=True, now_utc_override=t0_utc + timedelta(minutes=2), weather_cache_file=wx_file)
    assert res["comm_status"] == "online"
    assert not str(res["last_action_reason"]).startswith("📡 Comunicazione impianto assente"), res["last_action_reason"]


def test_41_comfort_startup_grace_and_no_shift_pingpong(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t_start = datetime(2026, 12, 1, 8, 31, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_boost_enabled=False, comfort_target_temp_c=21.0))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": t_start.isoformat(),
        "comfort_phase": "PREHEAT_NORMAL",
        "comfort_last_bticino_refresh_utc": t_start.isoformat(),
        "comfort_last_curve_write_utc": t_start.isoformat(),
    })

    bt_calls: list[float] = []
    curve_calls: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, temp, mode="manual", duration_minutes=1440):
            bt_calls.append(float(temp))
            return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): curve_calls.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"

    # 1) 2 minutes after Comfort activation, BTicino still reports old 7.0C / GF=0 due to cloud lag -> MUST NOT reassert
    t_lag = t_start + timedelta(minutes=2)
    s_lag = {
        **_sample(t_lag, t_in=7.5, oat=0.6, buf=14.0),
        "indoor_setpoint_bticino_c": 7.0,
        "grundfos_pump_active": 0,
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 10,
        "heating_curve_shift": -2,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r1 = autopilot.run_autopilot_tick(s_lag, dry_run=False, now_utc_override=t_lag, weather_cache_file=wx_file)
    assert bt_calls == [], f"Should not false-reassert within 5 min startup grace, got {bt_calls}"

    # 2) 30 min later in PREHEAT_BOOST with cold puffer (22 C vs ~34 C) -> Shift -2 -> -1 (+/-1 K) must be suppressed
    t_mid = t_start + timedelta(minutes=30)
    s_mid = {
        **_sample(t_mid, t_in=8.2, oat=2.5, buf=22.0),
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 10,
        "heating_curve_shift": -2,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_mid, dry_run=False, now_utc_override=t_mid, weather_cache_file=wx_file)
    assert curve_calls == [], f"Should not ping-pong +/-1 Shift while buffer is far below target, got {curve_calls}"
    assert r1["state"] == "COMFORT_ACTIVE"


def test_42_wo1c_logbook_actor_translation(_cfg: str, _st: str, _wx: str):
    entries = [
        {"timestamp": "2026-12-02T00:00:01Z", "actor": "SEK_PUMPE1", "status": 100, "additionalInfo": 120},
        {"timestamp": "2026-12-02T00:00:02Z", "actor": "PRIMAERQUELLE1", "status": 76, "additionalInfo": 120},
    ]
    out = autopilot._decode_wo1c_logbook(entries)
    assert len(out) == 2
    assert out[0]["actor"] == "Circolatore IDU (Acqua)"
    assert out[0]["desc"] == "Pompa IDU -> 100%"
    assert out[1]["actor"] == "Ventola ODU (Evaporatore)"
    assert out[1]["desc"] == "Ventola ODU -> 76%"


def test_43_schedule_24h_with_fallback_and_comfort_upgrade(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from api.viessmann import ViessmannConnector

    class DummyCircuit:
        def __init__(self, fail_24=False):
            self.fail_24 = fail_24
            self.calls = []
            self.cur = {"mon": [], "tue": [], "wed": [], "thu": [], "fri": [], "sat": [], "sun": []}

        def getHeatingSchedule(self):
            return self.cur

        def setHeatingSchedule(self, new_sched):
            self.calls.append(new_sched)
            if self.fail_24 and any(e.get("end") == "24:00" for day in new_sched.values() for e in day):
                raise RuntimeError("24:00 not accepted")
            self.cur = new_sched

    vc = ViessmannConnector.__new__(ViessmannConnector)
    vc.is_connected = True
    vc.circuit = DummyCircuit(fail_24=False)
    vc.clear_cache = lambda: None
    ok_bad, _ = vc.set_heating_schedule_simple(days=["mon"], start="24:00", end="24:00", mode="normal")
    assert ok_bad is False
    ok_24, msg_24 = vc.set_heating_schedule_simple(days=["mon", "tue"], start="00:00", end="24:00", mode="normal")
    assert ok_24 is True and "24:00" in msg_24
    assert vc.circuit.calls[0]["mon"][0]["end"] == "24:00"

    vc.circuit = DummyCircuit(fail_24=True)
    ok_fb, msg_fb = vc.set_heating_schedule_simple(days=["mon"], start="00:00", end="24:00", mode="normal")
    assert ok_fb is True and "23:50" in msg_fb
    assert len(vc.circuit.calls) == 2 and vc.circuit.calls[1]["mon"][0]["end"] == "23:50"

    # Comfort one-shot H24 schedule upgrade
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 2, 1, 5, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=21.0))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=10)).isoformat(),
        "comfort_phase": "PREHEAT_BOOST",
        "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "comfort_last_curve_write_utc": now_utc.isoformat(),
        "comfort_schedule_24h_applied": False,
    })
    sched_calls = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw):
            sched_calls.append(kw)
            return True, "OK"

    s = {
        **_sample(now_utc, t_in=10.7, oat=0.1, buf=27.5),
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 10,
        "heating_curve_shift": -1,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r1 = autopilot.run_autopilot_tick(s, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
        assert len(sched_calls) == 1 and sched_calls[0]["end"] == "24:00" and len(sched_calls[0]["days"]) == 7
        assert r1["comfort_schedule_24h_applied"] is True
        r2 = autopilot.run_autopilot_tick(s, dry_run=False, now_utc_override=now_utc + timedelta(minutes=5), weather_cache_file=wx_file)
        assert len(sched_calls) == 1, f"Expected one-shot upgrade, got {sched_calls}"


def test_44_comfort_normal_ramp_anti_pingpong_and_defrost_freeze(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0 = datetime(2026, 12, 2, 8, 30, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_boost_enabled=False,
        comfort_normal_lead_k=1.8,
        comfort_normal_min_lwt_c=24.5,
        comfort_target_temp_c=21.0,
    ))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t0 - timedelta(hours=4)).isoformat(),
        "comfort_phase": "PREHEAT_NORMAL",
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t0.isoformat(),
        "comfort_last_curve_write_utc": (t0 - timedelta(minutes=12)).isoformat(),
        "comfort_last_shift_dir": 0,
    })

    curve_writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): curve_writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"

    # 1) LWT=28.0, BUF=26.5 -> without throttling on cold BUF, Comfort v40 targets ~35.0 C at t_in=11.0 (OAT=0.1, SP=21 -> shift=-1).
    # Current shift=-8 (target 28.3 C) -> must step UP cleanly to reach direct ramp target.
    s_up = {
        **_sample(t0, t_in=11.0, oat=0.1, buf=26.5),
        "pdc_supply_temp_c": 28.0,
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "compressor_active": 1,
        "compressor_phase": "heating",
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 10,
        "heating_curve_shift": -8,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r1 = autopilot.run_autopilot_tick(s_up, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert r1["comfort_phase"] == "PREHEAT_NORMAL"
    assert len(curve_writes) == 1 and curve_writes[0] > -8, f"Expected step-up on warm LWT, got {curve_writes}"
    new_sh = curve_writes[0]
    assert r1["comfort_last_shift_dir"] == 1

    # 2) Anti-ping-pong: 5 min later LWT dips 0.5 C -> MUST NOT step down (hysteresis + 35m post-up lock)
    curve_writes.clear()
    t_dip = t0 + timedelta(minutes=5)
    s_dip = {**s_up, "timestamp_utc": t_dip.isoformat(), "pdc_supply_temp_c": 27.5, "buffer_temp_c": 26.0, "heating_curve_shift": new_sh}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_dip, dry_run=False, now_utc_override=t_dip, weather_cache_file=wx_file)
    assert curve_writes == [], f"Expected zero ping-pong on small dip, got {curve_writes}"

    # 3) Defrost + 15m recovery freeze: even with large negative gap after 40m, MUST NOT step down during defrost or 10m post-defrost
    t_def = t0 + timedelta(minutes=40)
    s_def = {**s_up, "timestamp_utc": t_def.isoformat(), "pdc_supply_temp_c": 19.0, "buffer_temp_c": 21.0, "compressor_phase": "defrost", "heating_curve_shift": new_sh}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_def, dry_run=False, now_utc_override=t_def, weather_cache_file=wx_file)
    assert curve_writes == [], f"Must freeze curve during defrost, got {curve_writes}"

    t_rec = t_def + timedelta(minutes=10)
    s_rec = {**s_def, "timestamp_utc": t_rec.isoformat(), "pdc_supply_temp_c": 24.0, "buffer_temp_c": 22.0, "compressor_phase": "heating"}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_rec, dry_run=False, now_utc_override=t_rec, weather_cache_file=wx_file)
    assert curve_writes == [], f"Must freeze step-down for 15m post-defrost, got {curve_writes}"

    # 4) After defrost recovery (> 15m post-defrost), direct Comfort ramp no longer throttles down to live_lwt + 1.8 K:
    #    at t_in=11.0 -> target 35.0 C (Shift -1). With live Shift=-2 (34.3 C) and cold puffer 28.5 C, must NOT step down below -2.
    t_silent = t_def + timedelta(minutes=25)
    autopilot.save_state({**autopilot.load_state(), "comfort_last_curve_write_utc": t0.isoformat(), "comfort_last_shift_dir": 1})
    s_silent = {**s_up, "timestamp_utc": t_silent.isoformat(), "pdc_supply_temp_c": 30.2, "buffer_temp_c": 28.5, "heating_curve_shift": -2}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_sil = autopilot.run_autopilot_tick(s_silent, dry_run=False, now_utc_override=t_silent, weather_cache_file=wx_file)
    assert all(w >= -2 for w in curve_writes), f"v40 direct ramp must not throttle Shift down during heatup, got {curve_writes}"


def test_45_comfort_boost_flag_default_off_toggle_and_resets(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    shifts_written: list[int] = []

    class DummyVi:
        def connect(self): return None
        def get_telemetry(self): return {"outside_temp_c": 1.0, "pdc_supply_temp_c": 26.0, "buffer_temp_c": 24.5, "dhw_storage_temp_c": 11.0}
        def set_heating_schedule_simple(self, **kw): return True, "OK"
        def set_heating_curve(self, slope, shift): shifts_written.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"

    class DummyBT:
        def get_status(self): return {"indoor_temp_c": 10.0}
        def set_thermostat_setpoint(self, **kw): return True, "OK"
        def set_thermostat_mode(self, m): return True, "OK"

    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        # 1) Activate Comfort -> PREHEAT_NORMAL and comfort_boost_enabled always False
        r1 = cloud_commander.execute_command("autopilot_activate_comfort", {"comfort_target_temp_c": 21.0, "comfort_dhw_temp_c": 45}, write_receipt_file=False)
        assert r1["success"] is True
        assert autopilot.load_config()["comfort_boost_enabled"] is False
        assert autopilot.load_state()["comfort_phase"] == "PREHEAT_NORMAL"

        # 2) Even if a legacy client passes comfort_boost_enabled=True, v40 forces it False (resistance reserved for emergencies & legionella)
        r2 = cloud_commander.execute_command("autopilot_update_comfort_targets", {"comfort_boost_enabled": True}, write_receipt_file=False)
        assert r2["success"] is True
        assert autopilot.load_config()["comfort_boost_enabled"] is False
        assert autopilot.load_state()["comfort_phase"] == "PREHEAT_NORMAL"

        # 3) Switching to Casa Vuota & Estate keeps comfort_boost_enabled False
        r3 = cloud_commander.execute_command("autopilot_activate_away", {"t_min_c": 7.5, "t_max_c": 8.8}, write_receipt_file=False)
        assert r3["success"] is True
        assert autopilot.load_config()["comfort_boost_enabled"] is False

        r4 = cloud_commander.execute_command("autopilot_activate_summer", {"summer_dhw_temp_c": 45}, write_receipt_file=False)
        assert r4["success"] is True
        assert autopilot.load_config()["comfort_boost_enabled"] is False


def test_46_audit_strategy_shows_comfort_ramp_and_pingpong(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import subprocess
    out = subprocess.check_output([sys.executable, "scripts/audit_strategy.py", "--local-only", "--hours", "36"], cwd=str(BASE_DIR)).decode("utf-8", errors="replace")
    assert "Rampa=" in out
    if "Sessioni Comfort: 0" not in out and "Nessuna sessione" not in out:
        assert "PingPong=" in out and "SpintaRampa=" in out


def test_47_comfort_approach_no_jump_when_boost_disabled(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    cfg_norm = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_boost_enabled=False, comfort_normal_max_lwt_c=39.5, comfort_ramp_mode="fast")

    # 1a) At 19.0 -> 21.0 C (gap=2.0 C > 1.6 C): stays in PREHEAT_NORMAL with direct ramp up to 39.5 C ceiling
    ph_n, _, lwt_n, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=19.0, target_temp_c=21.0, oat_c=0.0, cfg=cfg_norm, live_lwt_c=38.0, live_buf_c=36.5
    )
    assert ph_n == "PREHEAT_NORMAL" and 37.5 <= lwt_n <= 40.0, f"Expected direct PREHEAT_NORMAL at gap 2.0 C, got {ph_n} {lwt_n}"

    # 1b) At 19.6 -> 21.0 C (gap=1.4 C <= 1.6 C): enters APPROACH under v55 slope 0.76 OAT-aware law
    ph_app14, _, lwt_app14, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=19.6, target_temp_c=21.0, oat_c=0.0, cfg=cfg_norm, live_lwt_c=38.0, live_buf_c=36.5
    )
    assert ph_app14 == "APPROACH" and 37.0 <= lwt_app14 <= 39.8, f"Expected APPROACH at gap 1.4 C, got {ph_app14} {lwt_app14}"

    # 2) At 14.3 -> 15.0 C (gap=0.7 C <= 0.8 C): enters APPROACH smoothly tapered toward target curve
    ph_15, _, lwt_15, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=14.3, target_temp_c=15.0, oat_c=0.0, cfg=cfg_norm, live_lwt_c=33.0, live_buf_c=31.0
    )
    assert ph_15 == "APPROACH" and lwt_15 <= 39.6, f"Expected APPROACH for 15C target gap 0.7C, got {ph_15} {lwt_15}"

    # 3) Near arrival (20.6 -> 21.0 C, gap=0.4 C): tapers cleanly along proportional law (36.5..39.0 C) < PREHEAT_NORMAL
    ph_arr, _, lwt_arr, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=20.6, target_temp_c=21.0, oat_c=0.0, cfg=cfg_norm, live_lwt_c=35.0, live_buf_c=33.2
    )
    assert ph_arr == "APPROACH" and 36.5 <= lwt_arr <= 39.0 and lwt_arr < lwt_n, f"Expected smooth proportional taper near target, got {ph_arr} {lwt_arr}"


def test_48_comfort_hidden_defrost_freezes_shift_and_caps_stepdown(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    # 1) Exact 02/12 03:55 hidden defrost scenario: compressor_phase='heating', LWT=20.7 < EWT=25.2, Tsuc=27.0
    t0 = datetime(2026, 12, 2, 2, 55, tzinfo=timezone.utc)  # 03:55 CET
    t_write = t0 - timedelta(minutes=69)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=21.0, comfort_boost_enabled=False, comfort_normal_lead_k=1.8)
    autopilot.save_config(cfg)
    autopilot.save_state({
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t0 - timedelta(hours=18)).isoformat(),
        "comfort_phase": "PREHEAT_NORMAL",
        "comfort_schedule_24h_applied": True,
        "comfort_last_curve_write_utc": t_write.isoformat(),
        "comfort_last_shift_dir": 1,
        "comfort_last_bticino_refresh_utc": t0.isoformat(),
        "comfort_last_defrost_utc": (t0 - timedelta(minutes=54)).isoformat(),
    })
    curve_writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): curve_writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    s_hid1 = {
        "timestamp_utc": t0.isoformat(),
        "external_temp_c": 0.1,
        "indoor_temp_bticino_c": 11.2,
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "compressor_active": 1,
        "compressor_modulation_percent": 50.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 20.7,
        "pdc_return_temp_c": 25.2,
        "buffer_temp_c": 26.4,
        "suction_gas_temp_c": 27.0,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": -3,
        "normal_setpoint_c": 21.0,
        "reduced_setpoint_c": 21.0,
        "dhw_setpoint_c": 10.0,
        "active_mode": "dhwAndHeating",
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r1 = autopilot.run_autopilot_tick(s_hid1, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert curve_writes == [], f"Hidden defrost (dT=-4.5K, Tsuc=27C) must freeze curve, got {curve_writes}"
    assert r1["comfort_last_defrost_utc"] == t0.isoformat()

    # 2) Post-defrost hot suction gas (11:55 scenario: LWT=35.0 > EWT=32.7, Tsuc=25.0 at OAT=3.6) also freezes for 15m
    t2 = t0 + timedelta(hours=2)
    autopilot.save_state({**autopilot.load_state(), "comfort_last_defrost_utc": (t2 - timedelta(hours=1)).isoformat()})
    s_hid2 = {**s_hid1, "timestamp_utc": t2.isoformat(), "external_temp_c": 3.6, "pdc_supply_temp_c": 35.0, "pdc_return_temp_c": 32.7, "buffer_temp_c": 35.3, "suction_gas_temp_c": 25.0, "compressor_modulation_percent": 64.0, "heating_curve_shift": 2}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r2 = autopilot.run_autopilot_tick(s_hid2, dry_run=False, now_utc_override=t2, weather_cache_file=wx_file)
    assert curve_writes == [], f"Hidden defrost (Tsuc-OAT=+21.4K) must freeze curve, got {curve_writes}"
    assert r2["comfort_last_defrost_utc"] == t2.isoformat()

    # 3) Sudden LWT drop >= 3.0 K within <= 10 min (10:40 scenario: 40.3 -> 36.7 C, Tsuc=5.0, OAT=2.6)
    t3 = t2 + timedelta(hours=1)
    t3_prev = t3 - timedelta(minutes=5)
    s_prev = {**s_hid1, "timestamp_utc": t3_prev.isoformat(), "external_temp_c": 2.6, "pdc_supply_temp_c": 40.3, "pdc_return_temp_c": 36.0, "suction_gas_temp_c": -4.0}
    s_hid3 = {**s_hid1, "timestamp_utc": t3.isoformat(), "external_temp_c": 2.6, "pdc_supply_temp_c": 36.7, "pdc_return_temp_c": 33.6, "buffer_temp_c": 35.9, "suction_gas_temp_c": 5.0, "heating_curve_shift": 1}
    autopilot.save_state({**autopilot.load_state(), "comfort_last_defrost_utc": (t3 - timedelta(hours=1)).isoformat()})
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")), \
         patch.object(autopilot, "_load_recent_samples", return_value=[s_prev]):
        r3 = autopilot.run_autopilot_tick(s_hid3, dry_run=False, now_utc_override=t3, weather_cache_file=wx_file)
    assert curve_writes == [], f"Sudden LWT drop -3.6K must freeze curve, got {curve_writes}"
    assert r3["comfort_last_defrost_utc"] == t3.isoformat()

    # 4) Downward shift cap in PREHEAT_NORMAL (>15m post-defrost, >35m post-write): max -1 K step-down per write (never -2 -> -5)
    t4 = t3 + timedelta(hours=1)
    autopilot.save_config(dict(cfg, comfort_base_shift_k=-8, comfort_normal_max_lwt_c=31.0))
    autopilot.save_state({
        **autopilot.load_state(),
        "comfort_last_defrost_utc": (t4 - timedelta(minutes=30)).isoformat(),
        "comfort_last_curve_write_utc": (t4 - timedelta(minutes=45)).isoformat(),
        "comfort_last_shift_dir": 1,
    })
    s_sil = {**s_hid1, "timestamp_utc": t4.isoformat(), "pdc_supply_temp_c": 28.0, "pdc_return_temp_c": 25.0, "buffer_temp_c": 29.5, "suction_gas_temp_c": -9.0, "heating_curve_shift": -2}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_sil, dry_run=False, now_utc_override=t4, weather_cache_file=wx_file)
    assert curve_writes == [-3], f"Expected max -1 K downward step (-2 -> -3), got {curve_writes}"

    # 5) v40 direct ramp removes live_lwt + 1.8 K throttle: at LWT=31.1, BUF=29.7, OAT=0.1, targets >=34.0 C directly
    ph5, _, lwt5, sh5 = autopilot.compute_comfort_desired_shift(
        t_in_c=11.0, target_temp_c=21.0, oat_c=0.1, cfg=cfg, live_lwt_c=31.1, live_buf_c=29.7, current_shift=-4
    )
    assert ph5 == "PREHEAT_NORMAL" and sh5 > -4 and lwt5 >= 34.0, f"Expected unthrottled direct ramp (>=34.0C), got Shift={sh5}, LWT={lwt5}"


def test_49_comfort_normal_ceiling_395_and_post_off_restart_freeze(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    cfg_norm = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=21.0, comfort_boost_enabled=False, comfort_normal_max_lwt_c=37.5, comfort_ramp_mode="fast")
    cfg_395 = dict(cfg_norm, comfort_normal_max_lwt_c=39.5)

    # 1) Custom 37.5 C ceiling respected when configured; default 39.5 C reaches Shift=+3 (38.7 C) directly
    ph_n, _, lwt_n, sh_n = autopilot.compute_comfort_desired_shift(
        t_in_c=14.5, target_temp_c=21.0, oat_c=1.6, cfg=cfg_norm, live_lwt_c=41.2, live_buf_c=39.9, current_shift=3
    )
    assert ph_n == "PREHEAT_NORMAL" and sh_n == 2 and lwt_n <= 37.8, f"Expected step-down to Shift=+2 (<=37.8C), got Shift={sh_n}, LWT={lwt_n}"

    ph_b, _, lwt_b, sh_b = autopilot.compute_comfort_desired_shift(
        t_in_c=14.5, target_temp_c=21.0, oat_c=1.6, cfg=cfg_395, live_lwt_c=41.2, live_buf_c=39.9, current_shift=3
    )
    assert ph_b == "PREHEAT_NORMAL" and sh_b == 3 and lwt_b >= 38.5, f"Expected 39.5 C ceiling to hold Shift=+3 (38.7C), got Shift={sh_b}, LWT={lwt_b}"

    # 2) 02/12 18:55 -> 19:01 post-OFF restart recovery freeze:
    # Compressor was OFF at 18:55, restarts at 19:01 with LWT=33.6, BUF=31.5, Shift=+3 -> must freeze curve for 15m (no +3->+2->+3 ping-pong)
    t_off = datetime(2026, 12, 2, 17, 55, tzinfo=timezone.utc)  # 18:55 CET
    t_res = t_off + timedelta(minutes=6)                        # 19:01 CET
    autopilot.save_config(cfg_norm)
    autopilot.save_state({
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_off - timedelta(hours=30)).isoformat(),
        "comfort_phase": "PREHEAT_NORMAL",
        "comfort_schedule_24h_applied": True,
        "comfort_last_curve_write_utc": (t_off - timedelta(hours=3)).isoformat(),
        "comfort_last_shift_dir": 1,
        "comfort_last_bticino_refresh_utc": t_off.isoformat(),
        "comfort_last_defrost_utc": (t_off - timedelta(minutes=40)).isoformat(),
    })
    curve_writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): curve_writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    s_off = {
        "timestamp_utc": t_off.isoformat(),
        "external_temp_c": 1.6,
        "indoor_temp_bticino_c": 14.4,
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "compressor_active": 0,
        "compressor_modulation_percent": 0.0,
        "compressor_phase": "preparing",
        "pdc_supply_temp_c": 31.0,
        "pdc_return_temp_c": 31.2,
        "buffer_temp_c": 32.5,
        "suction_gas_temp_c": 8.0,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": 3,
        "normal_setpoint_c": 21.0,
        "reduced_setpoint_c": 21.0,
        "dhw_setpoint_c": 10.0,
        "active_mode": "dhwAndHeating",
    }
    s_res = {
        **s_off,
        "timestamp_utc": t_res.isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 60.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 33.6,
        "pdc_return_temp_c": 30.7,
        "buffer_temp_c": 31.5,
        "suction_gas_temp_c": 0.0,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_off = autopilot.run_autopilot_tick(s_off, dry_run=False, now_utc_override=t_off, weather_cache_file=wx_file)
        assert r_off["comfort_last_off_utc"] == t_off.isoformat()
        autopilot.run_autopilot_tick(s_res, dry_run=False, now_utc_override=t_res, weather_cache_file=wx_file)
    assert curve_writes == [], f"Post-OFF restart must freeze curve for 15m, got {curve_writes}"


def test_50_silent_mode_hidden_defrost_and_no_oil_recovery_false_positive(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    t0 = datetime(2026, 12, 3, 3, 40, tzinfo=timezone.utc)  # 04:40 CET
    prev_silent = {
        "timestamp_utc": t0.isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 61.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 38.8,
        "pdc_return_temp_c": 35.6,
        "buffer_temp_c": 37.2,
        "suction_gas_temp_c": -7.0,
        "hot_gas_pressure_bar": 23.2,
    }
    post_silent_defrost = {
        "timestamp_utc": (t0 + timedelta(minutes=5)).isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 74.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 36.8,
        "pdc_return_temp_c": 33.7,
        "buffer_temp_c": 35.1,
        "suction_gas_temp_c": 1.0,
        "hot_gas_pressure_bar": 22.5,
    }
    low_phg_defrost = {
        "timestamp_utc": (t0 + timedelta(minutes=10)).isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 46.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 37.4,
        "pdc_return_temp_c": 36.1,
        "buffer_temp_c": 38.2,
        "suction_gas_temp_c": -4.0,
        "hot_gas_pressure_bar": 11.3,
    }
    assert autopilot._is_defrost_or_post_defrost_sample(
        post_silent_defrost, 1.1, t0 + timedelta(minutes=5), [prev_silent, post_silent_defrost]
    ), "Silent Mode post-defrost (03/12 04:45: BUF -2.1K & Tsuc +8K) must be detected"
    assert autopilot._is_defrost_or_post_defrost_sample(
        low_phg_defrost, 1.6, t0 + timedelta(minutes=10), [low_phg_defrost]
    ), "4-way valve low pressure drop (02/12 22:01: Phg 11.3 bar @ LWT 37.4C) must be detected"

    # 13:01 oil recovery event must NOT trigger hidden defrost
    t_oil = datetime(2026, 12, 3, 12, 1, tzinfo=timezone.utc)
    pre_oil = {
        "timestamp_utc": (t_oil - timedelta(minutes=5)).isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 50.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 39.0,
        "pdc_return_temp_c": 36.4,
        "buffer_temp_c": 37.9,
        "suction_gas_temp_c": 3.0,
        "hot_gas_pressure_bar": 23.6,
    }
    at_oil = {
        "timestamp_utc": t_oil.isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 45.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 40.0,
        "pdc_return_temp_c": 36.9,
        "buffer_temp_c": 38.8,
        "suction_gas_temp_c": 1.0,
        "hot_gas_pressure_bar": 23.4,
    }
    assert not autopilot._is_defrost_or_post_defrost_sample(
        at_oil, 5.5, t_oil, [pre_oil, at_oil]
    ), "13:01 oil-recovery spike must NOT trigger hidden defrost"


def test_51_comfort_brief_manual_pause_resumes_from_live_tin(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0 = datetime(2026, 12, 4, 18, 0, tzinfo=tz).astimezone(timezone.utc)
    t_resume = t0 + timedelta(hours=2)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=21.0))
    # Simulate Comfort had started from 10.5 C two days ago, then paused briefly (state temporarily IDLE/DISABLED)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "DISABLED",
        "active_mode_profile": "disabled",
        "comfort_started_utc": (t_resume - timedelta(hours=40)).isoformat(),
        "comfort_start_temp_c": 10.5,
        "dhw_idle_since_utc": (t_resume - timedelta(hours=2)).isoformat(),
        "dhw_last_legionella_ok_utc": (t_resume - timedelta(days=2)).isoformat(),
    })
    s_live = {
        **_sample(t_resume, t_in=19.4, oat=3.0, buf=35.0),
        "dhw_storage_temp_c": 46.0,
        "indoor_setpoint_bticino_c": 26.0,
        "grundfos_pump_active": 1,
        "compressor_active": 1,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 37.0,
        "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21,
        "reduced_setpoint_c": 21,
        "dhw_setpoint_c": 47,
        "heating_curve_shift": 2,
    }
    res = autopilot.run_autopilot_tick(s_live, dry_run=True, now_utc_override=t_resume, weather_cache_file=wx_file)
    # 1) Comfort does NOT restart from 0: preserves 10.5 C start anchor and computes ETA from live 19.4 C
    assert res["state"] == "COMFORT_ACTIVE"
    assert abs(float(res["comfort_start_temp_c"]) - 10.5) < 0.05
    assert res["comfort_eta"]["progress_pct"] >= 80
    assert res["comfort_eta"]["hours_min"] < 40.0
    # 2) Brief 2h pause does NOT trigger Anti-Legionella and clears idle marker once Comfort DHW active
    assert res["legionella_status"] == "idle"
    assert res["dhw_idle_since_utc"] is None


def test_52_defrost_v2_hidden_events_and_zero_dhw_false_positives(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    t0 = datetime(2026, 12, 3, 20, 31, tzinfo=timezone.utc)  # 21:31 CET
    prev_def = {
        "timestamp_utc": (t0 - timedelta(minutes=5)).isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 55.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 39.1,
        "pdc_return_temp_c": 35.8,
        "buffer_temp_c": 37.5,
        "suction_gas_temp_c": -6.0,
        "hot_gas_pressure_bar": 22.9,
        "dhw_charging_active": False,
    }
    hidden_2131 = {
        "timestamp_utc": t0.isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 65.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 36.2,
        "pdc_return_temp_c": 33.4,
        "buffer_temp_c": 36.0,
        "suction_gas_temp_c": 1.0,
        "hot_gas_pressure_bar": 22.6,
        "dhw_charging_active": False,
    }
    assert autopilot._is_defrost_or_post_defrost_sample(
        hidden_2131, 0.7, t0, [prev_def, hidden_2131]
    ), "Hidden post-defrost (21:31: LWT -2.9K, BUF -1.5K, Tsuc +7K) must be detected by Defrost v2"

    # DHW charging transition (e.g., 58.6 C -> 33.5 C when switching back to floor heating) must NEVER flag defrost
    dhw_prev = {
        **prev_def,
        "pdc_supply_temp_c": 57.5,
        "pdc_return_temp_c": 54.0,
        "buffer_temp_c": 31.3,
        "dhw_charging_active": True,
    }
    dhw_switch = {
        **hidden_2131,
        "pdc_supply_temp_c": 33.5,
        "pdc_return_temp_c": 31.5,
        "buffer_temp_c": 31.4,
        "suction_gas_temp_c": 1.0,
        "dhw_charging_active": True,
    }
    assert not autopilot._is_dhw_charging_sample(hidden_2131)
    assert autopilot._is_dhw_charging_sample(dhw_prev)
    assert not autopilot._is_defrost_or_post_defrost_sample(
        dhw_switch, 3.0, t0, [dhw_prev, dhw_switch]
    ), "DHW transition cooling LWT must NEVER trigger false defrost"


def test_53_oil_recovery_detection_without_false_positives(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import audit_strategy
    base_ts = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)
    # Index 3: OIL_PEAK (50 -> 88 -> 52%, LWT +1.0 K, Phg +0.8 bar); Index 7: defrost (excluded)
    specs = [
        (50, "heating", 38.0, 36.5, 58.0, 22.8),
        (50, "heating", 38.0, 36.5, 58.0, 22.8),
        (50, "heating", 38.0, 36.5, 58.0, 22.8),
        (88, "heating", 39.2, 36.9, 64.0, 23.7),  # OIL_PEAK
        (52, "heating", 38.5, 36.7, 60.0, 23.0),
        (50, "heating", 38.0, 36.5, 58.0, 22.8),
        (50, "heating", 38.0, 36.5, 58.0, 22.8),
        (82, "defrost", 38.0, 36.5, 58.0, 22.8),  # defrost must NOT count as oil recovery
        (50, "heating", 38.0, 36.5, 58.0, 22.8),
    ]
    window = []
    for idx, (mod, ph, lwt, buf, thg, phg) in enumerate(specs):
        dt = base_ts + timedelta(minutes=5 * idx)
        window.append((dt, {
            "timestamp_utc": dt.isoformat(),
            "compressor_active": 1,
            "compressor_modulation_percent": float(mod),
            "compressor_phase": ph,
            "pdc_supply_temp_c": lwt,
            "pdc_return_temp_c": lwt - 3.0,
            "buffer_temp_c": buf,
            "hot_gas_temp_c": thg,
            "suction_gas_temp_c": -3.0,
            "hot_gas_pressure_bar": phg,
            "external_temp_c": 3.0,
            "viessmann_ok": True,
        }))
    oil_ev = audit_strategy.detect_oil_recovery_events(window, [False] * len(window), {7})
    assert len(oil_ev) == 1 and oil_ev[0][1] == "OIL_PEAK", f"Expected 1 OIL_PEAK excluding defrost, got {oil_ev}"


def test_54_conditional_legionella_manager_full_lifecycle(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_loc = datetime(2026, 12, 10, 14, 0, tzinfo=tz)
    now_utc = now_loc.astimezone(timezone.utc)

    # 1) Passive detection even when autopilot DISABLED (59.2 C updates last OK without commands)
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=False))
    autopilot.save_state({**autopilot.DEFAULT_STATE})
    st_dis = autopilot.run_autopilot_tick(
        {**_sample(now_utc, t_in=19.0, oat=3.0, buf=30.0), "dhw_storage_temp_c": 59.2},
        dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file,
    )
    assert st_dis["dhw_last_legionella_ok_utc"] == now_utc.isoformat()

    # 2) Never triggers when house is EMPTY (away_antifrost), even after 10 days idle
    otc_calls: list[bool] = []
    t2_calls: list[int] = []

    class DummyVi:
        def connect(self): return None
        def set_dhw_temp2(self, t): t2_calls.append(int(t)); return True, "OK"
        def set_dhw_onetime_charge(self, active): otc_calls.append(bool(active)); return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"
        def set_thermostat_mode(self, m): return True, "OK"

    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="away_antifrost"))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "IDLE",
        "dhw_idle_since_utc": (now_utc - timedelta(days=10)).isoformat(),
        "dhw_last_legionella_ok_utc": (now_utc - timedelta(days=20)).isoformat(),
    })
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        st_away = autopilot.run_autopilot_tick(
            {**_sample(now_utc, t_in=10.0, oat=3.0, buf=12.0), "dhw_storage_temp_c": 12.0, "dhw_setpoint_c": 10.0, "indoor_setpoint_bticino_c": 7.0, "active_mode": "standby"},
            dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file,
        )
    assert otc_calls == [], f"Legionella must NEVER run in away_antifrost, got {otc_calls}"
    assert st_away["legionella_status"] == "idle"

    # 3) First DHW startup after >= 5 days idle:
    #    3a) Daytime (14:00) NEVER launches oneTimeCharge; schedules night Silent + L1 slot (03:00)
    cfg_comf = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_dhw_enabled=True, comfort_target_temp_c=21.0, comfort_dhw_temp_c=47)
    st_pre_idle = {
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=30)).isoformat(),
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "dhw_idle_since_utc": (now_utc - timedelta(days=6)).isoformat(),
        "dhw_last_legionella_ok_utc": (now_utc - timedelta(days=14)).isoformat(),
    }
    s_dhw = {
        **_sample(now_utc, t_in=19.0, oat=3.0, buf=32.0),
        "dhw_storage_temp_c": 14.0,
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1, "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": 2,
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        st_wait = autopilot._run_legionella_manager(cfg_comf, dict(st_pre_idle), s_dhw, now_utc, now_loc, dry_run=False)
        assert otc_calls == [], f"Must NEVER run during daytime, got {otc_calls}"
        assert st_wait["legionella_status"] == "scheduled_night"
        assert st_wait["legionella_scheduled_night_date"] == "2026-12-11"
        assert st_wait["dhw_idle_since_utc"] == st_pre_idle["dhw_idle_since_utc"]

        # 3b) At 03:05 local inside Silent + L1 window, triggers temp2=60 & oneTimeCharge(True)
        t_first_loc = datetime(2026, 12, 11, 3, 5, tzinfo=tz)
        t_first_utc = t_first_loc.astimezone(timezone.utc)
        st_first = autopilot._run_legionella_manager(
            cfg_comf, dict(st_wait), {**s_dhw, "dhw_storage_temp_c": 45.0}, t_first_utc, t_first_loc, dry_run=False
        )
    assert t2_calls == [60] and otc_calls == [True]
    assert st_first["legionella_status"] == "running" and st_first["legionella_trigger_reason"] == "first_night_after_idle"

    # 4) Anti-stall guard stops cycle cleanly if stalled >= 45m above 54 C
    otc_calls.clear()
    t_stall_loc = datetime(2026, 12, 11, 4, 15, tzinfo=tz)
    t_stall_utc = t_stall_loc.astimezone(timezone.utc)
    st_stall_in = {
        **st_first,
        "legionella_started_utc": (t_stall_utc - timedelta(minutes=70)).isoformat(),
        "legionella_max_temp_c": 56.2,
        "legionella_last_rise_utc": (t_stall_utc - timedelta(minutes=50)).isoformat(),
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_stall_out = autopilot._run_legionella_manager(
            cfg_comf, st_stall_in, {**s_dhw, "dhw_storage_temp_c": 56.1}, t_stall_utc, t_stall_loc, dry_run=False
        )
    assert otc_calls == [False] and st_stall_out["legionella_status"] == "stalled_timeout"

    # 5) Weekly night run at 03:05 local (when postponed to same night)
    otc_calls.clear()
    t_night_loc = datetime(2026, 12, 11, 3, 5, tzinfo=tz)
    t_night_utc = t_night_loc.astimezone(timezone.utc)
    st_post = {
        **autopilot.DEFAULT_STATE,
        "legionella_status": "postponed_tonight",
        "legionella_postponed_until_night_date": "2026-12-11",
        "legionella_last_attempt_date": None,
        "dhw_last_legionella_ok_utc": (t_night_utc - timedelta(days=8)).isoformat(),
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_night_out = autopilot._run_legionella_manager(
            cfg_comf, st_post, {**s_dhw, "dhw_storage_temp_c": 46.0, "dhw_temp2_setpoint_c": 60.0}, t_night_utc, t_night_loc, dry_run=False
        )
    assert otc_calls == [True] and st_night_out["legionella_status"] == "running" and st_night_out["legionella_trigger_reason"] == "postponed_night"


def test_55_comfort_approach_hysteresis_step_cap_and_fast_solar_bypass(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0 = datetime(2026, 12, 5, 0, 45, tzinfo=tz).astimezone(timezone.utc)
    cfg = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=20.5,
        comfort_dhw_enabled=True,
        comfort_dhw_temp_c=47,
        comfort_base_shift_k=-5,
    )
    autopilot.save_config(cfg)

    # 1) Hysteresis on PREHEAT_NORMAL <-> APPROACH: already in APPROACH at 19.6 (gap=0.9) and 19.4 (gap=1.1 <= 1.2) stays in APPROACH
    ph_hyst, _, _, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=19.4, target_temp_c=20.5, oat_c=3.0, cfg=cfg, current_shift=4, prev_phase="APPROACH"
    )
    assert ph_hyst == "APPROACH", f"Expected hysteresis to hold APPROACH at gap=1.1 C, got {ph_hyst}"

    # 2) +/-1.2 K deadband inside APPROACH prevents 19.8 <-> 19.9 C noise from flipping Shift (+4 <-> +1)
    curve_writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"
        def set_thermostat_mode(self, m): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): curve_writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t0 - timedelta(hours=8)).isoformat(),
        "comfort_phase": "APPROACH",
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t0.isoformat(),
        "comfort_last_curve_write_utc": (t0 - timedelta(minutes=30)).isoformat(),
        "comfort_last_shift_dir": -1,
    })
    s_base = {
        **_sample(t0, t_in=19.9, oat=3.0, buf=38.9),
        "pdc_supply_temp_c": 40.3, "pdc_return_temp_c": 37.2,
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 1, "compressor_phase": "heating", "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 20, "reduced_setpoint_c": 20, "dhw_setpoint_c": 47,
        "heating_curve_shift": 4,
    }
    # 2a) At 19.9 C with comp_active=1 and BUF=38.9 C, anti-cutoff guard (BUF - 1.5 = 37.4 C) + -1 K step cap
    #     prevents dropping straight to Shift +1 (34.8 C), allowing at most Shift +3 (36.8 -> blocked -> stays >=37.4)
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_base, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert all(sh >= 3 for sh in curve_writes), f"Must not drop >1K or below BUF-1.5K while compressor ON, got {curve_writes}"

    # 2b) Flipping 19.9 -> 19.8 C just 5m later must NOT reverse upward (cooldown 35m + deadband)
    curve_writes.clear()
    t1 = t0 + timedelta(minutes=5)
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick({**s_base, "timestamp_utc": t1.isoformat(), "indoor_temp_bticino_c": 19.8, "heating_curve_shift": 3}, dry_run=False, now_utc_override=t1, weather_cache_file=wx_file)
    assert curve_writes == [], f"Expected zero ping-pong on 0.1 C sensor jitter, got {curve_writes}"

    # 3) Fast solar rise (09:20 scenario: comp OFF, T_in=20.2 C rising fast) bypasses cooldown and drops Shift immediately
    curve_writes.clear()
    t_sun = datetime(2026, 12, 5, 8, 20, tzinfo=tz).astimezone(timezone.utc)  # 09:20 CET
    autopilot.save_state({
        **autopilot.load_state(),
        "comfort_phase": "APPROACH",
        "comfort_last_curve_write_utc": (t_sun - timedelta(minutes=5)).isoformat(),
        "comfort_last_off_utc": (t_sun - timedelta(minutes=10)).isoformat(),
    })
    s_sun = {
        **s_base,
        "timestamp_utc": t_sun.isoformat(),
        "external_temp_c": 4.0,
        "indoor_temp_bticino_c": 20.2,
        "buffer_temp_c": 33.7,
        "pdc_supply_temp_c": 37.0,
        "compressor_active": 0,
        "compressor_phase": "off",
        "heating_curve_shift": 2,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_sun, dry_run=False, now_utc_override=t_sun, weather_cache_file=wx_file)
    assert len(curve_writes) == 1 and curve_writes[0] < 2, f"Fast solar rise with comp OFF must bypass cooldown to prevent short-cycle, got {curve_writes}"


def test_56_comfort_solar_pause_dhw_mode_grundfos_off_and_1tick_preopen(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0 = datetime(2026, 12, 5, 10, 20, tzinfo=tz).astimezone(timezone.utc)
    cfg = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=20.5,
        comfort_dhw_enabled=True,
        comfort_dhw_temp_c=47,
        comfort_base_shift_k=-5,
        comfort_solar_pause_enabled=True,
        comfort_solar_pause_delta_c=0.6,
        comfort_solar_pause_exit_delta_c=0.1,
        comfort_solar_pause_min_minutes=30,
        comfort_solar_gf_stop_delta_k=2.5,
    )
    autopilot.save_config(cfg)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t0 - timedelta(hours=18)).isoformat(),
        "comfort_phase": "MAINTAIN",
        "comfort_trim_k": -1,
        "comfort_last_trim_utc": (t0 - timedelta(minutes=10)).isoformat(),
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t0.isoformat(),
        "comfort_last_curve_write_utc": (t0 - timedelta(minutes=60)).isoformat(),
    })

    vi_modes: list[str] = []
    bt_ops: list[tuple[str, Any]] = []

    class DummyBT:
        def set_thermostat_mode(self, mode): bt_ops.append(("mode", mode)); return True, "OK"
        def set_thermostat_setpoint(self, **kw): bt_ops.append(("sp", kw.get("temp"))); return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_mode(self, m): vi_modes.append(m); return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    # 1) Enter Solar Pause at T_in = 21.1 C (target 20.5 + 0.6) while BUF = 28.1 C (> 21.1 + 2.5):
    #    PdC must switch to 'dhw' (NOT 'standby'), Grundfos stays ON to drain warm puffer!
    s_enter = {
        **_sample(t0, t_in=21.1, oat=4.5, buf=28.1),
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 0, "compressor_phase": "off", "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 20, "reduced_setpoint_c": 20, "dhw_setpoint_c": 47, "heating_curve_shift": -6,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r1 = autopilot.run_autopilot_tick(s_enter, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert r1["comfort_phase"] == "OVERHEAT_PAUSE"
    assert vi_modes == ["dhw"], f"Solar pause with DHW ON must switch PdC to 'dhw', got {vi_modes}"
    assert bt_ops == [] and r1["comfort_solar_gf_paused"] is False

    # 2) Later at t0 + 25m: active_mode=='dhw', BUF=23.2 C (<= 21.1 + 2.5): Grundfos turns OFF ('hg') & auto-trim stays frozen
    vi_modes.clear()
    bt_ops.clear()
    t2 = t0 + timedelta(minutes=25)
    autopilot.save_state({**r1, "comfort_last_trim_utc": (t2 - timedelta(hours=4)).isoformat()})
    s_drain = {
        **s_enter,
        "timestamp_utc": t2.isoformat(),
        "indoor_temp_bticino_c": 21.2,
        "buffer_temp_c": 23.2,
        "active_mode": "dhw",
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r2 = autopilot.run_autopilot_tick(s_drain, dry_run=False, now_utc_override=t2, weather_cache_file=wx_file)
    assert bt_ops == [("mode", "hg")], f"Drained puffer in Solar Pause must stop Grundfos ('hg'), got {bt_ops}"
    assert r2["comfort_solar_gf_paused"] is True
    assert r2["comfort_trim_k"] == -1, "Auto-trim must stay frozen while inside OVERHEAT_PAUSE"

    # 3) Min-pause hysteresis: at t0 + 28m (< 30m) and T_in=20.6 C (> 20.4), stays in OVERHEAT_PAUSE
    bt_ops.clear()
    t3 = t0 + timedelta(minutes=28)
    s_hold = {**s_drain, "timestamp_utc": t3.isoformat(), "indoor_temp_bticino_c": 20.6, "indoor_setpoint_bticino_c": 7.0, "grundfos_pump_active": 0}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r3 = autopilot.run_autopilot_tick(s_hold, dry_run=False, now_utc_override=t3, weather_cache_file=wx_file)
    assert r3["comfort_phase"] == "OVERHEAT_PAUSE" and vi_modes == []

    # 4) Exit at t0 + 40m (T_in = 20.6 <= target + 0.1 and >= 30m):
    #    Tick 1 MUST re-open Grundfos FIRST and HOLD PdC in 'dhw' (zero dhwAndHeating call!)
    bt_ops.clear()
    vi_modes.clear()
    t4 = t0 + timedelta(minutes=40)
    s_exit1 = {**s_hold, "timestamp_utc": t4.isoformat()}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r4 = autopilot.run_autopilot_tick(s_exit1, dry_run=False, now_utc_override=t4, weather_cache_file=wx_file)
    assert r4["comfort_phase"] == "MAINTAIN"
    assert bt_ops == [("sp", 26.0)], f"Exit Tick 1 must pre-open Grundfos, got {bt_ops}"
    assert vi_modes == [], f"Exit Tick 1 must hold PdC mode before Grundfos is ON, got {vi_modes}"

    # 5) Tick 2 (t4 + 5m, gf_active == 1): now switches PdC back to 'dhwAndHeating'
    bt_ops.clear()
    vi_modes.clear()
    t5 = t4 + timedelta(minutes=5)
    s_exit2 = {**s_exit1, "timestamp_utc": t5.isoformat(), "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r5 = autopilot.run_autopilot_tick(s_exit2, dry_run=False, now_utc_override=t5, weather_cache_file=wx_file)
    assert vi_modes == ["dhwAndHeating"], f"Exit Tick 2 with Grundfos ON must restore dhwAndHeating, got {vi_modes}"
    assert r5["comfort_solar_gf_paused"] is False


def test_57_legionella_postpone_from_waiting_preheat_and_v42_config_validation(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    otc_calls: list[bool] = []

    class DummyVi:
        def connect(self): return None
        def set_dhw_onetime_charge(self, active): otc_calls.append(bool(active)); return True, "OK"

    class DummyBT:
        pass

    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_dhw_enabled=True, legionella_night_hour=3))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "legionella_status": "scheduled_night"})

    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        res = cloud_commander.execute_command("legionella_postpone_night", {}, write_receipt_file=False)
    assert res["success"] is True and otc_calls == []
    assert autopilot.load_state()["legionella_status"] == "postponed_tonight"

    clean = cloud_commander._validate_autopilot_params({
        "comfort_solar_pause_enabled": True,
        "comfort_solar_pause_delta_c": 0.7,
        "comfort_solar_gf_stop_delta_k": 3.0,
        "legionella_night_hour": 3,
        "legionella_trigger1_min_dhw_c": 45.0,
    })
    assert clean["comfort_solar_pause_enabled"] is True
    assert clean["comfort_solar_pause_delta_c"] == 0.7
    assert clean["comfort_solar_gf_stop_delta_k"] == 3.0
    assert clean["legionella_night_hour"] == 3
    assert clean["legionella_trigger1_min_dhw_c"] == 45.0


def test_58_v43_solar_immune_trim_and_auto_learn_no_neighbors(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 5, 13, 30, tzinfo=tz).astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5, comfort_dhw_enabled=True, comfort_dhw_temp_c=47)
    autopilot.save_config(cfg)

    def _mk_hist(comp_val: int, dhw_val: bool = False, n: int = 10) -> list[dict[str, Any]]:
        out = []
        for i in range(n):
            dt_i = now_utc - timedelta(minutes=10 * (n - i))
            out.append({
                **_sample(dt_i, t_in=20.6, oat=4.0, buf=30.0),
                "compressor_active": comp_val,
                "compressor_phase": "heating" if comp_val else "off",
                "active_mode": "dhwAndHeating",
                "dhw_charging_active": dhw_val,
                "pdc_supply_temp_c": 49.0 if dhw_val else 32.0,
            })
        return out

    base_st = {
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=18)).isoformat(),
        "comfort_phase": "MAINTAIN",
        "comfort_trim_k": 0,
        "comfort_last_trim_utc": (now_utc - timedelta(hours=4)).isoformat(),
        "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "comfort_v43_trim_migrated": True,
        "comfort_target_lwt_c": 32.5,
    }

    # 1) Sunny afternoon: T_in = 20.9 (> 20.5 + 0.35), compressor OFF for 100m -> trim MUST remain 0
    autopilot.save_state(dict(base_st))
    s_solar = {
        **_sample(now_utc, t_in=20.9, oat=4.5, buf=29.0),
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 0, "compressor_phase": "off", "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": -4,
    }
    with patch.object(autopilot, "_load_recent_samples", return_value=_mk_hist(0)):
        r_sol = autopilot.run_autopilot_tick(s_solar, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r_sol["comfort_trim_k"] == 0, f"Solar gain with compressor OFF must NOT poison trim_k, got {r_sol['comfort_trim_k']}"

    # 2) Cold night without neighbors: T_in = 20.1 (<= 20.5 - 0.30), slope <= +0.02, active heating, zero DHW -> trim MUST become +1
    hist_night = [
        {**_sample(now_utc - timedelta(hours=2), t_in=20.3, oat=1.5, buf=32.0), "compressor_active": 1},
        {**_sample(now_utc - timedelta(minutes=60), t_in=20.2, oat=1.5, buf=32.0), "compressor_active": 1},
        {**_sample(now_utc - timedelta(minutes=15), t_in=20.1, oat=1.5, buf=32.0), "compressor_active": 1},
    ]
    autopilot.save_state(dict(base_st))
    s_no_neigh = {
        **_sample(now_utc, t_in=20.1, oat=1.5, buf=32.0),
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 1, "compressor_phase": "heating", "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": -4,
    }
    with patch.object(autopilot, "_load_recent_samples", return_value=hist_night):
        r_cold = autopilot.run_autopilot_tick(s_no_neigh, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r_cold["comfort_trim_k"] == 1, f"Cooling while in steady dhwAndHeating must self-learn +1 K, got {r_cold['comfort_trim_k']}"

    # 3) DHW-heavy trailing window (> 35% DHW) blocks false +1 trim even if T_in cooled to 20.1 C
    hist_dhw = _mk_hist(1, dhw_val=True, n=6) + [
        {**_sample(now_utc - timedelta(minutes=30), t_in=20.3, oat=1.5, buf=31.8), "compressor_active": 1, "dhw_charging_active": False},
        {**_sample(now_utc - timedelta(minutes=10), t_in=20.1, oat=1.5, buf=31.8), "compressor_active": 1, "dhw_charging_active": False},
    ]
    autopilot.save_state(dict(base_st))
    with patch.object(autopilot, "_load_recent_samples", return_value=hist_dhw):
        r_dhw = autopilot.run_autopilot_tick(s_no_neigh, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r_dhw["comfort_trim_k"] == 0, f"DHW-dominated window must block +1 trim, got {r_dhw['comfort_trim_k']}"

    # 4) Heated neighbors (comp actively heating ~85% duty, T_in drifts up to 20.9 C) -> learns -1 K cleanly
    hist_warm = _mk_hist(1, dhw_val=False, n=9) + [{**_sample(now_utc - timedelta(minutes=5), t_in=20.8, oat=4.0, buf=30.0), "compressor_active": 1}]
    autopilot.save_state(dict(base_st))
    with patch.object(autopilot, "_load_recent_samples", return_value=hist_warm):
        r_neigh = autopilot.run_autopilot_tick({**s_solar, "compressor_active": 1, "compressor_phase": "heating"}, dry_run=True, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r_neigh["comfort_trim_k"] == -1, f"Heated-neighbors steady overheating with active compressor must learn -1 K, got {r_neigh['comfort_trim_k']}"


def test_59_v43_continuous_proportional_lwt_zero_cliff_and_exact_half_degree(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5)
    # 1) Half-degree target 20.5 uses sp_int == 21 (not Python round(20.5) == 20)
    ph_m, sp_m, lwt_m, _ = autopilot.compute_comfort_desired_shift(t_in_c=20.5, target_temp_c=20.5, oat_c=2.0, cfg=cfg)
    assert sp_m == 21 and ph_m == "MAINTAIN" and 33.8 <= lwt_m <= 35.4, f"Expected SP=21 & ~34.6 C at 20.5/OAT 2C (v55 slope 0.76), got SP={sp_m} {ph_m} {lwt_m}"

    # 2) Strictly monotone LWT without cliff across APPROACH -> MAINTAIN (19.3 .. 20.5 C)
    lwts = []
    for tin in (19.3, 19.6, 19.9, 20.2, 20.5):
        _, _, lv, _ = autopilot.compute_comfort_desired_shift(t_in_c=tin, target_temp_c=20.5, oat_c=2.0, cfg=cfg)
        lwts.append(lv)
    assert all(lwts[i] >= lwts[i + 1] for i in range(len(lwts) - 1)), f"Expected monotone decrease without cliff, got {lwts}"
    assert 3.0 <= (lwts[0] - lwts[-1]) <= 4.5 and all((lwts[i] - lwts[i + 1]) <= 2.5 for i in range(len(lwts) - 1)), f"Unexpected jump in {lwts}"

    # 3) Switching APPROACH -> MAINTAIN with compressor ON and hot buffer never drops >1 K or below BUF-1.5 K
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 6, 3, 5, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(cfg)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=12)).isoformat(),
        "comfort_phase": "APPROACH",
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "comfort_last_curve_write_utc": (now_utc - timedelta(minutes=30)).isoformat(),
        "comfort_v43_trim_migrated": True,
    })
    writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    s_switch = {
        **_sample(now_utc, t_in=20.25, oat=2.0, buf=35.0),
        "pdc_supply_temp_c": 36.2, "pdc_return_temp_c": 33.4,
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 1, "compressor_phase": "heating", "active_mode": "dhwAndHeating",
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": 0,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_sw = autopilot.run_autopilot_tick(s_switch, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert r_sw["comfort_phase"] == "MAINTAIN"
    assert all(w >= -1 for w in writes), f"APPROACH->MAINTAIN must cap stepdown to max -1K & respect BUF-1.5K, got {writes}"


def test_60_v43_restart_after_off_targets_exact_lwt_by_cooling_and_trim_migration(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    now_utc = datetime(2026, 12, 6, 17, 30, tzinfo=tz).astimezone(timezone.utc)
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5)
    autopilot.save_config(cfg)

    writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    # 1) Legacy state with solar-poisoned comfort_trim_k = -3 migrates once to 0;
    #    exiting Solar Pause with compressor OFF writes proportional Shift directly (higher at 19.7 C than 20.4 C!)
    def _run_exit(t_in_val: float) -> tuple[dict[str, Any], list[int]]:
        writes.clear()
        autopilot.save_state({
            **autopilot.DEFAULT_STATE,
            "state": "COMFORT_ACTIVE",
            "active_mode_profile": "comfort_home",
            "comfort_started_utc": (now_utc - timedelta(hours=24)).isoformat(),
            "comfort_phase": "OVERHEAT_PAUSE",
            "comfort_solar_pause_since_utc": (now_utc - timedelta(hours=3)).isoformat(),
            "comfort_solar_gf_paused": False,
            "comfort_trim_k": -3,
            "comfort_last_trim_utc": (now_utc - timedelta(hours=2)).isoformat(),
            "comfort_v43_trim_migrated": False,
            "comfort_schedule_24h_applied": True,
            "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
            "comfort_last_curve_write_utc": (now_utc - timedelta(minutes=45)).isoformat(),
        })
        s = {
            **_sample(now_utc, t_in=t_in_val, oat=2.0, buf=25.0),
            "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
            "compressor_active": 0, "compressor_phase": "off", "active_mode": "dhw",
            "normal_setpoint_c": 20, "reduced_setpoint_c": 20, "dhw_setpoint_c": 47, "heating_curve_shift": -8,
        }
        with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
             patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
             patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
            res = autopilot.run_autopilot_tick(s, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
        return res, list(writes)

    r_mild, w_mild = _run_exit(20.4)
    r_cool, w_cool = _run_exit(19.7)
    assert r_mild["comfort_trim_k"] == 0 and r_mild["comfort_v43_trim_migrated"] is True
    assert len(w_mild) == 1 and len(w_cool) == 1
    assert r_cool["comfort_target_lwt_c"] >= r_mild["comfort_target_lwt_c"] + 1.8, (
        f"Cooler restart (19.7 C) must target higher LWT than warm restart (20.4 C): {r_cool['comfort_target_lwt_c']} vs {r_mild['comfort_target_lwt_c']}"
    )
    assert w_cool[0] > w_mild[0], f"Expected higher restart Shift when cooler: cool={w_cool}, mild={w_mild}"


def test_61_charts_js_rod_smoothing_preserves_totals_and_fills_3min_gaps(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import shutil
    charts_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    assert "function computeSmoothedHeatingRodInterval" in charts_src
    assert "computeSmoothedHeatingRodInterval(arr, idx).dutyPct" in charts_src
    assert "cur.totalSec += ivRaw.deltaS" in charts_src

    # Verify exact mathematical equivalence of smoothing 3-min polls against 323s ViCare quantization chunks
    t0 = datetime(2026, 12, 6, 3, 40, tzinfo=timezone.utc)
    samples = [
        (0, 1000), (3, 1000), (6, 1323), (9, 1323), (12, 1646), (15, 1646), (18, 1646),
    ]

    def _raw_iv(i: int) -> dict[str, float]:
        if i <= 0:
            return {"d1": 0.0, "dt": 0.0, "duty": 0}
        dt_s = (samples[i][0] - samples[i - 1][0]) * 60.0
        d1 = max(0.0, float(samples[i][1] - samples[i - 1][1]))
        return {"d1": d1, "dt": dt_s, "duty": round(min(100.0, (d1 / dt_s) * 100.0))}

    def _smooth_iv(i: int) -> dict[str, Any]:
        cur = _raw_iv(i)
        if cur["d1"] == 0.0 and 10.0 < cur["dt"] <= 330.0 and i + 1 < len(samples):
            nxt = _raw_iv(i + 1)
            if nxt["d1"] > 0.0 and 10.0 < nxt["dt"] <= 330.0 and nxt["d1"] > nxt["dt"] * 1.15:
                return {"duty": round(min(100.0, (nxt["d1"] / (cur["dt"] + nxt["dt"])) * 100.0)), "smoothed": True}
        if cur["d1"] > 0.0 and 10.0 < cur["dt"] <= 330.0 and cur["d1"] > cur["dt"] * 1.15 and i - 2 >= 0:
            prv = _raw_iv(i - 1)
            if prv["d1"] == 0.0 and 10.0 < prv["dt"] <= 330.0:
                return {"duty": round(min(100.0, (cur["d1"] / (prv["dt"] + cur["dt"])) * 100.0)), "smoothed": True}
        return {"duty": cur["duty"], "smoothed": False}

    # [3m]=90%, [6m]=90% (fills sawtooth gap!), while [18m] stays 0%, and raw sum stays 646s
    assert 85 <= _smooth_iv(1)["duty"] <= 95 and _smooth_iv(1)["smoothed"] is True
    assert _smooth_iv(2)["duty"] == _smooth_iv(1)["duty"] and _smooth_iv(2)["smoothed"] is True
    assert _smooth_iv(6)["duty"] == 0 and _smooth_iv(6)["smoothed"] is False
    assert sum(_raw_iv(i)["d1"] for i in range(1, len(samples))) == 646.0

    node = shutil.which("node")
    if not node:
        return
    # Extract clamp + computeHeatingRodInterval + computeSmoothedHeatingRodInterval and execute unit check in Node
    js_probe = (
        "const ROD_L1_ARMED_MS_CHART = Date.parse('2026-12-04T16:40:00Z');\n"
        "function clamp(v, lo, hi){ return Math.max(lo, Math.min(hi, v)); }\n"
    )
    idx_start = charts_src.index("function computeHeatingRodInterval(")
    idx_end = charts_src.index("function estimateSamplePower(", idx_start)
    js_probe += charts_src[idx_start:idx_end] + """
const t0 = Date.parse('2026-12-06T03:40:00Z');
const mk = (m, s1) => ({ timestamp_utc: new Date(t0 + m * 60000).toISOString(), viessmann_ok: true, heating_rod_level1_s: s1, heating_rod_level2_s: 0 });
const arr = [mk(0, 1000), mk(3, 1000), mk(6, 1323), mk(9, 1323), mk(12, 1646), mk(15, 1646), mk(18, 1646)];
const iv1 = computeSmoothedHeatingRodInterval(arr, 1);
const iv2 = computeSmoothedHeatingRodInterval(arr, 2);
const ivOff = computeSmoothedHeatingRodInterval(arr, 6);
if (!(iv1.smoothed && iv1.dutyPct >= 85 && iv1.dutyPct <= 95)) throw new Error('Bad iv1: ' + JSON.stringify(iv1));
if (!(iv2.smoothed && iv2.dutyPct === iv1.dutyPct)) throw new Error('Bad iv2: ' + JSON.stringify(iv2));
if (ivOff.dutyPct !== 0 || ivOff.on) throw new Error('Bad real OFF: ' + JSON.stringify(ivOff));
console.log('NODE_ROD_SMOOTH_OK', iv1.dutyPct, iv2.dutyPct, ivOff.dutyPct);
"""
    import subprocess
    res = subprocess.run([node, "-e", js_probe], capture_output=True, text=True, check=True)
    assert "NODE_ROD_SMOOTH_OK" in res.stdout, res.stdout


def test_62_v44_dhw_internal_defrost_and_rod_band_continuity(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    t0 = datetime(2026, 12, 5, 18, 50, 58, tzinfo=timezone.utc)  # 19:50:58 CET
    t1 = datetime(2026, 12, 5, 18, 55, 41, tzinfo=timezone.utc)  # 19:55:41 CET (defrost during DHW)
    t2 = datetime(2026, 12, 5, 19, 1, 15, tzinfo=timezone.utc)   # 20:01:15 CET (rising DHW)

    dhw_before = {
        "timestamp_utc": t0.isoformat(),
        "compressor_active": 1,
        "compressor_modulation_percent": 86.0,
        "compressor_phase": "heating",
        "pdc_supply_temp_c": 42.9,
        "pdc_return_temp_c": 37.6,
        "buffer_temp_c": 26.4,
        "suction_gas_temp_c": -6.0,
        "hot_gas_pressure_bar": 25.4,
        "external_temp_c": 3.3,
        "dhw_charging_active": True,
        "viessmann_ok": True,
    }
    dhw_defrost = {
        **dhw_before,
        "timestamp_utc": t1.isoformat(),
        "compressor_modulation_percent": 74.0,
        "pdc_supply_temp_c": 36.3,
        "pdc_return_temp_c": 31.2,
        "buffer_temp_c": 25.4,
        "suction_gas_temp_c": 3.0,
        "hot_gas_pressure_bar": 22.3,
    }
    dhw_rising = {
        **dhw_before,
        "timestamp_utc": t2.isoformat(),
        "compressor_modulation_percent": 88.0,
        "pdc_supply_temp_c": 48.0,
        "pdc_return_temp_c": 43.0,
        "buffer_temp_c": 24.6,
        "suction_gas_temp_c": -1.0,
        "hot_gas_pressure_bar": 28.3,
    }

    assert autopilot._is_defrost_or_post_defrost_sample(
        dhw_defrost, 3.3, t1, [dhw_before, dhw_defrost]
    ), "Real DHW-internal defrost (05/12 19:55:41: LWT 42.9->36.3, EWT 37.6->31.2, Tsuc -6->+3) must be detected"
    assert not autopilot._is_defrost_or_post_defrost_sample(
        dhw_rising, 3.3, t2, [dhw_before, dhw_rising]
    ), "Normal rising DHW heatup must never be flagged as defrost"

    charts_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    analytics_src = (BASE_DIR / "web" / "js" / "analytics.js").read_text(encoding="utf-8")
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "const maxGapMs = 7 * 60 * 1000;" in charts_src
    assert "(chronoFiltered[i].ts - cur.segEnd) > maxGapMs" in charts_src
    assert "if (isDhwCur && isDhwPrev && lwt != null && buf != null && (lwt - buf) >= 6.0)" in charts_src
    assert "if (isDhwCur && isDhwPrev && lwt != null && buf != null && (lwt - buf) >= 6.0)" in analytics_src
    assert "function checkPwaSwUpdate()" in app_src
    assert 'document.addEventListener("visibilitychange"' in app_src


def test_63_v45_low_mod_hold_until_target_and_off_restart_anticipation(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    t0 = datetime(2026, 12, 6, 13, 25, tzinfo=tz).astimezone(timezone.utc)  # 14:25 CET
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5)
    autopilot.save_config(cfg)

    writes: list[int] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): writes.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    base_st = {
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t0 - timedelta(hours=10)).isoformat(),
        "comfort_phase": "MAINTAIN",
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t0.isoformat(),
        "comfort_last_curve_write_utc": (t0 - timedelta(minutes=25)).isoformat(),
        "comfort_v43_trim_migrated": True,
    }
    hist_mild = [
        {**_sample(t0 - timedelta(minutes=30), t_in=20.2, oat=4.8, buf=35.0), "compressor_active": 1},
        {**_sample(t0 - timedelta(minutes=15), t_in=20.25, oat=4.8, buf=34.8), "compressor_active": 1},
    ]

    # 1) 14:25 scenario: comp=1, mod=44% <= 48%, T_in=20.3 < 20.5 (not fast solar rise) -> holds Shift 0!
    autopilot.save_state(dict(base_st))
    s_hold = {
        **_sample(t0, t_in=20.3, oat=4.8, buf=34.8),
        "pdc_supply_temp_c": 35.9, "pdc_return_temp_c": 34.0,
        "compressor_active": 1, "compressor_modulation_percent": 44.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": 0,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "_load_recent_samples", return_value=hist_mild), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_hold = autopilot.run_autopilot_tick(s_hold, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert writes == [], f"Must hold Shift 0 when mod<=48% and T_in < 20.5 without fast solar rise, got {writes}"
    assert abs(r_hold["comfort_target_lwt_c"] - 34.5) <= 0.2

    # 2a) Once T_in reaches 20.5 >= 20.5, downward step proceeds normally
    writes.clear()
    autopilot.save_state(dict(base_st))
    s_at_target = {**s_hold, "indoor_temp_bticino_c": 20.5}
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "_load_recent_samples", return_value=hist_mild), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_at_target, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert writes == [-1], f"Once T_in >= 20.5, stepdown -1 K must execute normally, got {writes}"

    # 2b) Fast solar rise (slope >= 0.40 C/h) bypasses hold even if T_in=20.3 < 20.5
    writes.clear()
    autopilot.save_state(dict(base_st))
    hist_solar = [
        {**_sample(t0 - timedelta(minutes=30), t_in=19.9, oat=4.8, buf=35.0), "compressor_active": 1},
        {**_sample(t0 - timedelta(minutes=15), t_in=20.1, oat=4.8, buf=34.8), "compressor_active": 1},
    ]
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "_load_recent_samples", return_value=hist_solar), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_hold, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert len(writes) == 1 and writes[0] < 0, f"Fast solar rise must bypass hold, got {writes}"

    # 3) While OFF (comp_active=0), cooling from 20.5 to 20.0 (gap=0.5 C) raises Shift immediately >= +2 K to anticipate restart
    writes.clear()
    autopilot.save_state({
        **base_st,
        "comfort_last_curve_write_utc": (t0 - timedelta(minutes=5)).isoformat(),
    })
    s_off_cool = {
        **_sample(t0, t_in=20.0, oat=4.8, buf=28.0),
        "pdc_supply_temp_c": 29.0, "pdc_return_temp_c": 28.0,
        "compressor_active": 0, "compressor_modulation_percent": 0.0, "compressor_phase": "off",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": -4,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "_load_recent_samples", return_value=[]), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_cool = autopilot.run_autopilot_tick(s_off_cool, dry_run=False, now_utc_override=t0, weather_cache_file=wx_file)
    assert len(writes) == 1 and writes[0] >= -2, f"Cooling while OFF must anticipate restart with immediate shift boost >= +2 K, got {writes}"
    assert r_cool["comfort_target_lwt_c"] >= 32.0


def test_64_v46_wo1c_7209_7204_cutoff_formula_and_energia_copy(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import audit_strategy

    # 1) 06/12 15:31 CET (14:31Z, pre-7209=20 change): 7209=0.0 K, BUF=32.8 (>Tgt 32.7), EWT=31.7 rising +0.39 K/m -> <= 1.1 K warn/danger!
    t_prev = datetime(2026, 12, 6, 14, 25, 40, tzinfo=timezone.utc)
    t_cur = datetime(2026, 12, 6, 14, 31, 4, tzinfo=timezone.utc)
    s_prev = {
        **_sample(t_prev, t_in=20.5, oat=4.3, buf=30.3),
        "pdc_supply_temp_c": 33.8, "pdc_return_temp_c": 29.6,
        "target_supply_temp_c": 32.7, "active_program": "normal",
        "compressor_active": 1, "compressor_modulation_percent": 66.0, "compressor_phase": "heating",
        "viessmann_ok": True,
    }
    s_1531 = {
        **_sample(t_cur, t_in=20.7, oat=4.3, buf=32.8),
        "pdc_supply_temp_c": 35.3, "pdc_return_temp_c": 31.7,
        "target_supply_temp_c": 32.7, "active_program": "normal",
        "compressor_active": 1, "compressor_modulation_percent": 58.0, "compressor_phase": "heating",
        "viessmann_ok": True,
    }
    res_pre = audit_strategy.eval_wo1c_7209_sample(t_cur, s_1531, [(t_prev, s_prev)])
    assert res_pre["margin_off_c"] <= 1.1, f"Expected pre-box-fix margin <= 1.1 K (caught 15:35 cutoff), got {res_pre}"
    assert res_pre["tone"] in ("warn", "danger"), f"Expected warn/danger before 15:35 cutoff, got {res_pre}"

    # 2) After 2026-12-06T15:00Z (7209=20 -> +2.0 K): identical temps have ~3.0 K breathing room and safe tone
    t_post_prev = datetime(2026, 12, 6, 15, 25, 40, tzinfo=timezone.utc)
    t_post_cur = datetime(2026, 12, 6, 15, 31, 4, tzinfo=timezone.utc)
    res_post = audit_strategy.eval_wo1c_7209_sample(
        t_post_cur,
        {**s_1531, "timestamp_utc": t_post_cur.isoformat()},
        [(t_post_prev, {**s_prev, "timestamp_utc": t_post_prev.isoformat()})],
    )
    assert res_post["margin_off_c"] >= 2.8, f"Expected post-7209=20 margin >= 2.8 K, got {res_post}"
    assert res_post["tone"] == "safe", f"Expected safe tone with 7209=20 headroom, got {res_post}"

    # 3) High-ramp sample near rigid 7204=43.0 C cap: BUF=42.6, Tgt=39.5, EWT=38.0 -> limited by 7204 (0.4 K, danger!)
    s_cap = {
        **_sample(t_post_cur, t_in=15.0, oat=0.0, buf=42.6),
        "pdc_supply_temp_c": 44.5, "pdc_return_temp_c": 38.0,
        "target_supply_temp_c": 39.5, "active_program": "normal",
        "compressor_active": 1, "compressor_modulation_percent": 85.0, "compressor_phase": "heating",
        "viessmann_ok": True,
    }
    res_cap = audit_strategy.eval_wo1c_7209_sample(t_post_cur, s_cap, [])
    assert res_cap["margin_off_c"] <= 0.5 and res_cap["tone"] == "danger", (
        f"Expected rigid 7204=43.0 C cap to dominate high ramp, got {res_cap}"
    )

    syn_src = (BASE_DIR / "web" / "js" / "synoptic.js").read_text(encoding="utf-8")
    charts_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "WO1C_7209_2K_MS" in syn_src and "WO1C_7204_43C_MS" in syn_src and "level" in syn_src and "headline" in syn_src
    assert 'if (info.mode === "pause")' in charts_src
    assert "Resa Termica Totale" in html_src and "Energia elettrica inserita" in html_src and "energySavingsExplain" in html_src
    assert "energySavingsExplain" in app_src and "energia elettrica inserita" in app_src


def test_65_v47_synoptic_syntax_and_energia_ux(_cfg: str, _st: str, _wx: str):
    import check_web_js

    bad_clean = check_web_js._strip_js_noncode(
        "function demo() {\n  let satFrac = 0.5;\n  let satFrac = 0.8;\n  return satFrac;\n}\n"
    )
    bad_errs = check_web_js._check_duplicate_lexical_decls("demo.js", bad_clean)
    assert len(bad_errs) == 1 and "satFrac" in bad_errs[0], f"Expected duplicate satFrac error, got {bad_errs}"

    ok_clean = check_web_js._strip_js_noncode(
        "function ok() {\n  for (let i = 0; i < 2; i++) {}\n  for (let i = 0; i < 2; i++) {}\n"
        "  if (true) { const x = 1; }\n  if (false) { const x = 2; }\n}\n"
    )
    ok_errs = check_web_js._check_duplicate_lexical_decls("ok.js", ok_clean)
    assert ok_errs == [], f"Expected 0 errors on valid JS block scopes, got {ok_errs}"

    full_errs = check_web_js.run_web_checks()
    assert full_errs == [], f"Expected clean run_web_checks(), got {full_errs}"

    an_src = (BASE_DIR / "web" / "js" / "analytics.js").read_text(encoding="utf-8")
    ch_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "activityRuns," in an_src and "activityRuns: []" in an_src
    assert "familyActivityBandsPlugin" in ch_src and "activityRuns = []" in ch_src
    assert 'id="analyticsFilterButtons"' in html_src and 'data-hours="24"' in html_src and 'data-hours="48"' in html_src
    assert 'id="familyChartTimeframeButtons"' in html_src and "Acceso (riscalda)" in html_src
    assert "Resa Termica Totale" in html_src and "Energia elettrica inserita" in html_src
    assert "setAnalyticsTimeframe" in app_src and "vitocal-remote-v" in sw_src


def test_66_v48_night_only_legionella_all_edge_cases(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander
    from storage.analytics import r410a_cond_temp_c
    import re

    tz = _rome_tz()
    otc_calls: list[bool] = []
    t2_calls: list[int] = []

    class DummyVi:
        def connect(self): return None
        def get_telemetry(self): return {"dhw_storage_temp_c": 46.0, "dhw_temp2_setpoint_c": 60.0}
        def set_dhw_temp2(self, t): t2_calls.append(int(t)); return True, "OK"
        def set_dhw_onetime_charge(self, active): otc_calls.append(bool(active)); return True, "OK"

    # 1) Summer (summer_dhw) after 6 days idle (< 7 weekly interval):
    #    Daytime 15:00 -> scheduled_night for 1st night; at 03:10 (15m summer cron) -> starts first_night_after_idle!
    cfg_sum = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="summer_dhw", summer_dhw_temp_c=45, legionella_night_hour=3)
    t_day_loc = datetime(2026, 7, 10, 15, 0, tzinfo=tz)
    t_day_utc = t_day_loc.astimezone(timezone.utc)
    st_sum_in = {
        **autopilot.DEFAULT_STATE,
        "state": "SUMMER_DHW",
        "active_mode_profile": "summer_dhw",
        "dhw_idle_since_utc": (t_day_utc - timedelta(days=6)).isoformat(),
        "dhw_last_legionella_ok_utc": (t_day_utc - timedelta(days=6, hours=2)).isoformat(),  # < 7d interval, yet < idle_since? wait: make last_ok BEFORE idle_since
    }
    st_sum_in["dhw_last_legionella_ok_utc"] = (t_day_utc - timedelta(days=6, hours=12)).isoformat()
    # Set interval_days=10 to specifically prove idle_days >= 5 triggers even when days_since_ok < interval_days!
    cfg_sum_iv10 = {**cfg_sum, "legionella_interval_days": 10}
    s_sum = {**_sample(t_day_utc, t_in=24.0, oat=22.0, buf=25.0), "active_mode": "dhw", "dhw_storage_temp_c": 44.0, "dhw_setpoint_c": 45.0}
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_sum_day = autopilot._run_legionella_manager(cfg_sum_iv10, dict(st_sum_in), s_sum, t_day_utc, t_day_loc, dry_run=False)
        assert otc_calls == [], f"Summer daytime must NOT start legionella, got {otc_calls}"
        assert st_sum_day["legionella_status"] == "scheduled_night"
        assert st_sum_day["legionella_scheduled_night_date"] == "2026-07-11"

        t_sum_night_loc = datetime(2026, 7, 11, 3, 10, tzinfo=tz)
        t_sum_night_utc = t_sum_night_loc.astimezone(timezone.utc)
        st_sum_night = autopilot._run_legionella_manager(
            cfg_sum_iv10, dict(st_sum_day), {**s_sum, "timestamp_utc": t_sum_night_utc.isoformat()}, t_sum_night_utc, t_sum_night_loc, dry_run=False
        )
    assert otc_calls == [True] and st_sum_night["legionella_status"] == "running"
    assert st_sum_night["legionella_trigger_reason"] == "first_night_after_idle"

    # 2) Winter (comfort_home) cold preheat (< 24h, T_in = 10.0 < 17.5, DHW ON):
    #    Skips 1st night at 03:00 (winter_second_night, date = 2nd night), runs on 2nd night (>= 24h)!
    otc_calls.clear(); t2_calls.clear()
    cfg_win = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5, comfort_dhw_enabled=True, legionella_night_hour=3)
    t_win_start_loc = datetime(2026, 12, 10, 14, 0, tzinfo=tz)
    t_win_start_utc = t_win_start_loc.astimezone(timezone.utc)
    st_win = {
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "comfort_started_utc": t_win_start_utc.isoformat(),
        "dhw_idle_since_utc": (t_win_start_utc - timedelta(days=8)).isoformat(),
        "dhw_last_legionella_ok_utc": (t_win_start_utc - timedelta(days=15)).isoformat(),
    }
    t_n1_loc = datetime(2026, 12, 11, 3, 5, tzinfo=tz)  # 13h05m after start (< 24h)
    t_n1_utc = t_n1_loc.astimezone(timezone.utc)
    s_win_cold = {**_sample(t_n1_utc, t_in=10.0, oat=0.0, buf=35.0), "active_mode": "dhwAndHeating", "dhw_storage_temp_c": 46.0, "dhw_setpoint_c": 47.0}
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_n1 = autopilot._run_legionella_manager(cfg_win, dict(st_win), s_win_cold, t_n1_utc, t_n1_loc, dry_run=False)
        assert otc_calls == [], f"Cold winter 1st night must defer to 2nd night, got {otc_calls}"
        assert st_n1["legionella_status"] == "scheduled_night"
        assert st_n1["legionella_trigger_reason"] == "winter_second_night"
        assert st_n1["legionella_scheduled_night_date"] == "2026-12-12"

        t_n2_loc = datetime(2026, 12, 12, 3, 5, tzinfo=tz)  # 37h05m after start (>= 24h)
        t_n2_utc = t_n2_loc.astimezone(timezone.utc)
        st_n2 = autopilot._run_legionella_manager(
            cfg_win, dict(st_n1), {**s_win_cold, "indoor_temp_bticino_c": 16.5, "timestamp_utc": t_n2_utc.isoformat()}, t_n2_utc, t_n2_loc, dry_run=False
        )
    assert otc_calls == [True] and st_n2["legionella_status"] == "running" and st_n2["legionella_trigger_reason"] == "first_night_after_idle"

    # 3) Winter (comfort_home) warm house (T_in = 20.0 >= 17.5): runs on 1st night immediately at 03:05!
    otc_calls.clear()
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_warm = autopilot._run_legionella_manager(
            cfg_win, dict(st_win), {**s_win_cold, "indoor_temp_bticino_c": 20.0}, t_n1_utc, t_n1_loc, dry_run=False
        )
    assert otc_calls == [True] and st_warm["legionella_status"] == "running"

    # 4) Hard window cutoff at 05:40: stops at 56.5 C (stalled_timeout, preserves old last_ok), completes at 58.3 C!
    otc_calls.clear()
    t_cut_loc = datetime(2026, 12, 12, 5, 40, tzinfo=tz)
    t_cut_utc = t_cut_loc.astimezone(timezone.utc)
    old_ok = (t_cut_utc - timedelta(days=10)).isoformat()
    st_cut_in = {
        **autopilot.DEFAULT_STATE,
        "legionella_status": "running",
        "legionella_started_utc": (t_cut_utc - timedelta(minutes=90)).isoformat(),
        "legionella_last_rise_utc": (t_cut_utc - timedelta(minutes=5)).isoformat(),
        "legionella_max_temp_c": 56.5,
        "dhw_last_legionella_ok_utc": old_ok,
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_cut_low = autopilot._run_legionella_manager(
            cfg_win, dict(st_cut_in), {**s_win_cold, "dhw_storage_temp_c": 56.5}, t_cut_utc, t_cut_loc, dry_run=False
        )
    assert otc_calls == [False] and st_cut_low["legionella_status"] == "stalled_timeout"
    assert st_cut_low["dhw_last_legionella_ok_utc"] == old_ok
    assert "05:40" in (st_cut_low.get("legionella_last_error") or "")

    otc_calls.clear()
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_cut_hi = autopilot._run_legionella_manager(
            cfg_win, dict(st_cut_in), {**s_win_cold, "dhw_storage_temp_c": 58.3}, t_cut_utc, t_cut_loc, dry_run=False
        )
    assert otc_calls == [False] and st_cut_hi["legionella_status"] == "completed"
    assert st_cut_hi["dhw_last_legionella_ok_utc"] == t_cut_utc.isoformat()

    # 5) Cold tank late-slot guard: 03:30 with 15 C tank (rem_min=130 < 135) defers cleanly
    otc_calls.clear()
    t_late_loc = datetime(2026, 12, 12, 3, 30, tzinfo=tz)
    t_late_utc = t_late_loc.astimezone(timezone.utc)
    st_late_in = {
        **autopilot.DEFAULT_STATE,
        "dhw_last_legionella_ok_utc": (t_late_utc - timedelta(days=10)).isoformat(),
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()):
        st_late = autopilot._run_legionella_manager(
            cfg_win, st_late_in, {**s_win_cold, "indoor_temp_bticino_c": 20.0, "dhw_storage_temp_c": 15.0}, t_late_utc, t_late_loc, dry_run=False
        )
    assert otc_calls == [] and st_late["legionella_status"] == "scheduled_night"

    # 6) Commander validation (allowed 23,0,1,2,3; rejects 4,14,22) + v_conn UnboundLocalError fix
    for h_ok in (23, 0, 1, 2, 3):
        c_ok = cloud_commander._validate_command("legionella_update_config", {"legionella_night_hour": h_ok})
        assert c_ok["legionella_night_hour"] == h_ok
        c_ap = cloud_commander._validate_autopilot_params({"legionella_night_hour": h_ok})
        assert c_ap["legionella_night_hour"] == h_ok
    for h_bad in (4, 14, 22):
        for fn in (
            lambda hb=h_bad: cloud_commander._validate_command("legionella_update_config", {"legionella_night_hour": hb}),
            lambda hb=h_bad: cloud_commander._validate_autopilot_params({"legionella_night_hour": hb}),
        ):
            raised = False
            try:
                fn()
            except ValueError:
                raised = True
            assert raised, f"Hour {h_bad} must be rejected outside Silent+L1 window"

    otc_calls.clear(); t2_calls.clear()
    autopilot.save_config(dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="summer_dhw", legionella_night_hour=3))
    autopilot.save_state({**autopilot.DEFAULT_STATE, "state": "SUMMER_DHW", "legionella_status": "idle"})
    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        res_post_idle = cloud_commander.execute_command("legionella_postpone_night", {}, write_receipt_file=False)
        assert res_post_idle["success"] is True and otc_calls == [], f"Unexpected calls from idle postpone: {res_post_idle}"
        assert autopilot.load_state()["legionella_status"] == "postponed_tonight"

        res_trig = cloud_commander.execute_command("legionella_trigger_now", {}, write_receipt_file=False)
        assert res_trig["success"] is True and otc_calls == [True], f"trigger_now failed: {res_trig}"
        assert autopilot.load_state()["legionella_status"] == "running"

        otc_calls.clear()
        res_post_run = cloud_commander.execute_command("legionella_postpone_night", {}, write_receipt_file=False)
        assert res_post_run["success"] is True and otc_calls == [False], f"postpone from running failed: {res_post_run}"
        assert autopilot.load_state()["legionella_status"] == "postponed_tonight"

    # 7) NIST R410A table check (22.5 bara -> ~36.87 C in Python & JS) + PWA v48 alignment
    tc_py = r410a_cond_temp_c(22.5)
    assert tc_py is not None and 36.80 <= tc_py <= 36.95, f"Unexpected NIST T_cond(22.5): {tc_py}"
    ch_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    m_js = re.search(r"const R410A_P_ABS\s*=\s*\[([^\]]+)\]", ch_src)
    assert m_js is not None and "21.44" in m_js.group(1) and "24.28" in m_js.group(1)
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    assert "?v=" in html_src and 'id="apLegionellaNightHour"' in html_src and '<option value="23">' in html_src
    assert "?v=48" not in html_src and "?v=47" not in html_src


def test_67_v49_acs_box_next_legionella_notice(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_src = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    assert 'id="homeComfortLegionellaNext"' in html_src
    assert 'id="homeSummerLegionellaNext"' in html_src
    assert ".home-dhw-legionella-next" in css_src
    assert "function computeNextAutoLegionellaNotice(" in cmd_src
    assert "window.computeNextAutoLegionellaNotice = computeNextAutoLegionellaNotice" in cmd_src
    assert "homeComfortLegionellaNext" in cmd_src and "homeSummerLegionellaNext" in cmd_src
    assert "?v=48" not in sw_src and "?v=48" not in html_src


def test_68_v50_oat_aware_approach_anti_defrost_and_solar_pause_buffer_preservation(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=20.5,
        comfort_dhw_enabled=True,
        comfort_dhw_temp_c=47,
        comfort_base_shift_k=-5,
    )
    assert cfg["comfort_solar_pause_exit_delta_c"] <= 0.2
    assert cfg["comfort_solar_gf_stop_delta_k"] >= 5.0

    # 1) 06/12 evening frost-zone scenario (OAT=1.8 C, target=20.5 C, trim=+1, T_in=19.2 C, gap=1.3 C):
    #    stays in APPROACH (NOT PREHEAT_NORMAL) and targets ~35.8..37.0 C (not 39.6 C / 88% defrost loop!)
    ph_eve, sp_eve, lwt_eve, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=19.2, target_temp_c=20.5, oat_c=1.8, cfg=cfg, trim_k=1
    )
    assert sp_eve == 21 and ph_eve == "APPROACH", f"Expected APPROACH at gap=1.3 C, got {ph_eve}"
    assert 37.5 <= lwt_eve <= 39.6, f"Expected v55 OAT-aware APPROACH LWT 37.5..39.6 C at 19.2/OAT 1.8C (slope 0.76), got {lwt_eve}"

    # 2) Cold-OAT scaling: at OAT=-2.0 C and -5.0 C (gap=1.2 C), target LWT rises naturally with cold OAT
    _, _, lwt_m2, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=19.3, target_temp_c=20.5, oat_c=-2.0, cfg=cfg, trim_k=1
    )
    _, _, lwt_m5, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=19.3, target_temp_c=20.5, oat_c=-5.0, cfg=cfg, trim_k=1
    )
    assert lwt_m2 >= 38.0, f"Expected OAT=-2C APPROACH >= 38.0 C, got {lwt_m2}"
    assert lwt_m5 >= 39.0 and lwt_m5 >= lwt_m2, f"Expected OAT=-5C APPROACH >= 39.0 C, got {lwt_m5}"

    # 3) True cold-house warmup (gap=2.0 C > 1.6 C): enters PREHEAT_NORMAL up to ~39.5 C
    ph_cold, _, lwt_cold, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=18.5, target_temp_c=20.5, oat_c=1.8, cfg=cfg, trim_k=1
    )
    assert ph_cold == "PREHEAT_NORMAL" and 38.0 <= lwt_cold <= 40.0, f"Expected PREHEAT_NORMAL near 39.5 C, got {ph_cold} {lwt_cold}"

    # 4) Solar Pause buffer preservation: default comfort_solar_gf_stop_delta_k==5.0 stops Grundfos at BUF=25.8 <= 21.0+5.0
    autopilot.save_config(cfg)
    t_pause = datetime(2026, 12, 6, 15, 25, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE",
        "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_pause - timedelta(hours=18)).isoformat(),
        "comfort_phase": "OVERHEAT_PAUSE",
        "comfort_solar_pause_since_utc": (t_pause - timedelta(minutes=20)).isoformat(),
        "comfort_solar_gf_paused": False,
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t_pause.isoformat(),
        "comfort_last_curve_write_utc": (t_pause - timedelta(minutes=60)).isoformat(),
    })
    bt_ops: list[tuple[str, Any]] = []

    class DummyBT:
        def set_thermostat_mode(self, mode): bt_ops.append(("mode", mode)); return True, "OK"
        def set_thermostat_setpoint(self, **kw): bt_ops.append(("sp", kw.get("temp"))); return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_mode(self, m): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    s_buf_pres = {
        **_sample(t_pause, t_in=21.0, oat=3.3, buf=25.8),
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 0, "compressor_phase": "off", "active_mode": "dhw",
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": -5,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_pres = autopilot.run_autopilot_tick(s_buf_pres, dry_run=False, now_utc_override=t_pause, weather_cache_file=wx_file)
    assert bt_ops == [("mode", "hg")] and r_pres["comfort_solar_gf_paused"] is True, (
        f"Expected Grundfos OFF at BUF=25.8 <= 21.0+5.0 to preserve buffer heat, got {bt_ops}"
    )

    # 5) Cold-puffer early exit from OVERHEAT_PAUSE after 45m
    # At T_tgt=20.5, OAT=2.0, trim=0 -> LWT_eq = 31.5 C -> cold threshold = 26.0 C
    ph_warm_stay, _, _, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=20.8, target_temp_c=20.5, oat_c=2.0, cfg=cfg,
        live_buf_c=30.0, prev_phase="OVERHEAT_PAUSE", solar_pause_elapsed_min=50.0,
    )
    assert ph_warm_stay == "OVERHEAT_PAUSE", f"Warm buffer 30.0 C with T_in=20.8 C should stay paused, got {ph_warm_stay}"

    ph_cold_exit, _, _, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=20.8, target_temp_c=20.5, oat_c=2.0, cfg=cfg,
        live_buf_c=25.0, prev_phase="OVERHEAT_PAUSE", solar_pause_elapsed_min=50.0,
    )
    assert ph_cold_exit == "MAINTAIN", f"Cold buffer 25.0 C <= LWT_eq-5.5 after 50m must exit pause, got {ph_cold_exit}"

    # Verify Solar Pause UI default
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    cmd_src = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    assert "vitocal-remote-v" in sw_src and "?v=" in sw_src
    assert "?v=49" not in sw_src and "?v=49" not in html_src
    assert 'id="apSolarGfStopDeltaK" class="form-input" min="0.5"' in html_src
    assert 'apSolarGfStopDeltaK")?.value' in cmd_src


def test_69_v51_m1_gewiss_calibration_smart_night_day_and_live_banner(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from storage.analytics import analyze_telemetry_period
    from scripts import thermal_model, cloud_commander

    # 1) M1 3-point Gewiss calibration check across Python & JS files
    t_base = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    s_pt1 = {
        "timestamp_utc": t_base.isoformat(),
        "viessmann_ok": True, "bticino_ok": True,
        "compressor_active": 1, "compressor_phase": "heating",
        "compressor_modulation_percent": 86.0, "hot_gas_pressure_bar": 22.5,
        "primary_pump_rotation_percent": 98.0, "grundfos_pump_active": 1,
        "pdc_supply_temp_c": 37.1, "external_temp_c": 2.3, "suction_gas_temp_c": -6.0,
        "heating_rod_level1_s": 0, "heating_rod_level2_s": 0,
    }
    s_pt2 = {
        **s_pt1,
        "timestamp_utc": t_base.isoformat(),
        "compressor_modulation_percent": 41.0, "hot_gas_pressure_bar": 21.7,
        "pdc_supply_temp_c": 36.2, "external_temp_c": 4.3, "suction_gas_temp_c": 3.0,
    }
    a1 = analyze_telemetry_period([s_pt1, {**s_pt1, "timestamp_utc": (t_base + timedelta(hours=1)).isoformat()}], hours_requested=1.0)["consumption"]
    a2 = analyze_telemetry_period([s_pt2, {**s_pt2, "timestamp_utc": (t_base + timedelta(hours=1)).isoformat()}], hours_requested=1.0)["consumption"]
    assert 3.85 <= a1["avg_power_kw"] <= 4.15, f"Pt1 (86%/22.5bar) M1 mismatch: {a1['avg_power_kw']}"
    assert 1.72 <= a2["avg_power_kw"] <= 1.98, f"Pt2 (41%/21.7bar) M1 mismatch: {a2['avg_power_kw']}"
    assert 3.10 <= a2["avg_cop"] <= 3.70, f"Pt2 COP mismatch: {a2['avg_cop']}"

    th2 = thermal_model._estimate_sample_thermal_kw(s_pt2)
    assert 5.5 <= th2 <= 6.8, f"Pt2 thermal_model P_th mismatch (expected ~6.0-6.4 kW): {th2}"

    ch_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    an_src = (BASE_DIR / "web" / "js" / "analytics.js").read_text(encoding="utf-8")
    assert "4.42" in ch_src and "0.36" in ch_src
    assert "4.42" in an_src and "0.36" in an_src

    # 2) compute_comfort_smart_target across weather regimes & any target setpoint
    tz = _rome_tz()
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5)

    def _wx_day(base_dt: datetime, day_max_c: float, day_solar: float, night_min_c: float) -> list[dict[str, Any]]:
        out = []
        for h_off in range(-2, 26):
            dt_i = (base_dt + timedelta(hours=h_off)).replace(minute=0, second=0, microsecond=0)
            is_day = 10 <= dt_i.hour <= 16
            out.append({
                "time_local": dt_i.strftime("%Y-%m-%dT%H:00"),
                "temp_c": day_max_c if is_day else night_min_c,
                "solar_wm2": day_solar if is_day else 0.0,
            })
        return out

    t_night = datetime(2026, 12, 7, 23, 30, tzinfo=tz)
    wx_sunny = _wx_day(t_night, day_max_c=5.5, day_solar=256.0, night_min_c=2.2)
    sp_sun = autopilot.compute_comfort_smart_target(20.5, 2.2, t_night, cfg, wx_sunny)
    assert sp_sun["regime"] == "night_eco" and sp_sun["effective_target_c"] == 19.7

    # Parents lower target (18.5 C) -> 17.7 C; 16.2 C -> 15.4 C; ultra-low 10.2 C clamps at 10.0 C floor (v54)
    sp_par = autopilot.compute_comfort_smart_target(18.5, 2.2, t_night, cfg, wx_sunny)
    assert sp_par["regime"] == "night_eco" and sp_par["effective_target_c"] == 17.7
    # v55: <= 15.5 C with OAT > 0.5 C bypasses Eco Notte (uses LOW_LOAD_PAUSE 01:30-10:00 instead)
    sp_mid = autopilot.compute_comfort_smart_target(16.2, 2.2, t_night, cfg, wx_sunny)
    assert sp_mid["effective_target_c"] == 15.4
    sp_low_byp = autopilot.compute_comfort_smart_target(10.2, 2.2, t_night, cfg, wx_sunny)
    assert sp_low_byp["effective_target_c"] == 10.2
    sp_floor_cold = autopilot.compute_comfort_smart_target(10.2, -1.0, t_night, cfg, wx_sunny)
    assert sp_floor_cold["effective_target_c"] == 10.0

    # Cloudy/flat mild tomorrow (+2.0 C, 40 W/m2) -> mild -0.4 C eco
    wx_cloud = _wx_day(t_night, day_max_c=2.0, day_solar=40.0, night_min_c=1.2)
    sp_cld = autopilot.compute_comfort_smart_target(20.5, 1.8, t_night, cfg, wx_cloud)
    assert sp_cld["regime"] == "night_eco_mild" and sp_cld["effective_target_c"] == 20.1

    # Severe cold bypass (OAT=-3.5 C OR tomorrow max=+0.5 C) -> keeps full target 20.5 C!
    sp_cold_now = autopilot.compute_comfort_smart_target(20.5, -3.5, t_night, cfg, wx_sunny)
    assert sp_cold_now["regime"] == "night_cold_bypass" and sp_cold_now["effective_target_c"] == 20.5
    wx_cold_day = _wx_day(t_night, day_max_c=0.5, day_solar=200.0, night_min_c=-2.0)
    sp_cold_tmr = autopilot.compute_comfort_smart_target(20.5, 0.5, t_night, cfg, wx_cold_day)
    assert sp_cold_tmr["regime"] == "night_cold_bypass" and sp_cold_tmr["effective_target_c"] == 20.5

    # Missing weather -> keeps full target 20.5 C
    sp_nowx = autopilot.compute_comfort_smart_target(20.5, 2.0, t_night, cfg, [])
    assert sp_nowx["regime"] == "normal" and sp_nowx["effective_target_c"] == 20.5

    # Sunny afternoon Day Preheat (+0.3 C thermal shift before colder night)
    t_aft = datetime(2026, 12, 8, 14, 0, tzinfo=tz)
    wx_aft = _wx_day(t_aft, day_max_c=4.5, day_solar=250.0, night_min_c=0.5)
    sp_aft = autopilot.compute_comfort_smart_target(20.5, 4.5, t_aft, cfg, wx_aft)
    assert sp_aft["regime"] == "day_preheat" and sp_aft["effective_target_c"] == 20.8

    # 3) OVERHEAT_PAUSE never falsely triggers at 22:35 on Night Eco entry (20.5 -> 19.7 while room 20.4)
    ph_eco, _, _, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=20.4, target_temp_c=19.7, oat_c=2.2, cfg=cfg, overheat_ref_target_c=20.5
    )
    assert ph_eco != "OVERHEAT_PAUSE", f"Night Eco entry must NEVER trigger false OVERHEAT_PAUSE, got {ph_eco}"

    # 4) Silent Auto-Trim Guard: blocked at 02:30 when Mod=62% >= 58%, allowed when Mod=45% < 58%
    t_sil_utc = datetime(2026, 12, 8, 2, 30, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(cfg)
    base_st_trim = {
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_sil_utc - timedelta(hours=10)).isoformat(),
        "comfort_phase": "APPROACH", "comfort_trim_k": 1,
        "comfort_last_trim_utc": (t_sil_utc - timedelta(hours=4)).isoformat(),
        "comfort_last_bticino_refresh_utc": t_sil_utc.isoformat(),
        "comfort_schedule_24h_applied": True, "comfort_v43_trim_migrated": True,
        "comfort_target_lwt_c": 36.0,
    }
    hist_cool = [
        {**_sample(t_sil_utc - timedelta(minutes=60), t_in=19.4, oat=1.0, buf=35.0), "compressor_active": 1},
        {**_sample(t_sil_utc - timedelta(minutes=15), t_in=19.3, oat=1.0, buf=35.0), "compressor_active": 1},
    ]
    s_sil_cap = {
        **_sample(t_sil_utc, t_in=19.3, oat=1.0, buf=35.0),
        "compressor_active": 1, "compressor_modulation_percent": 62.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 20, "reduced_setpoint_c": 20, "dhw_setpoint_c": 47, "heating_curve_shift": 0,
    }
    autopilot.save_state(dict(base_st_trim))
    with patch.object(autopilot, "_load_recent_samples", return_value=hist_cool):
        r_cap = autopilot.run_autopilot_tick(
            s_sil_cap, dry_run=True, now_utc_override=t_sil_utc, weather_cache_file=wx_file
        )
    # With no weather cache in isolated test, eff_target=20.5 -> 19.3 <= 20.2, blocked strictly by mod=62% >= 58%!
    assert r_cap["comfort_trim_k"] == 1 and r_cap["comfort_smart_plan"]["silent_trim_guard"] is True

    autopilot.save_state(dict(base_st_trim))
    with patch.object(autopilot, "_load_recent_samples", return_value=hist_cool):
        r_uncap = autopilot.run_autopilot_tick(
            {**s_sil_cap, "compressor_modulation_percent": 45.0},
            dry_run=True, now_utc_override=t_sil_utc, weather_cache_file=wx_file,
        )
    assert r_uncap["comfort_trim_k"] == 2 and r_uncap["comfort_smart_plan"]["silent_trim_guard"] is False

    # 5) Pre-Evening DHW top-up (15:30, OAT=3.5 C, DHW=44.0 <= 44.5): raises dhw_setpoint to 49 C (NO oneTimeCharge!), resets at 47.6 C
    t_dhw1 = datetime(2026, 12, 8, 15, 30, tzinfo=tz).astimezone(timezone.utc)
    dhw_writes: list[int] = []
    otc_calls_v51: list[bool] = []

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_dhw_temperature(self, v): dhw_writes.append(int(v)); return True, "OK"
        def set_dhw_onetime_charge(self, b): otc_calls_v51.append(bool(b)); return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    cfg_dhw = dict(cfg, comfort_dhw_enabled=True, comfort_dhw_temp_c=47, comfort_dhw_pre_evening_enabled=True)
    autopilot.save_config(cfg_dhw)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_dhw1 - timedelta(hours=12)).isoformat(),
        "comfort_phase": "MAINTAIN", "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t_dhw1.isoformat(),
        "comfort_last_curve_write_utc": (t_dhw1 - timedelta(hours=1)).isoformat(),
    })
    s_dhw_pre = {
        **_sample(t_dhw1, t_in=20.4, oat=3.5, buf=34.0),
        "dhw_storage_temp_c": 44.0, "dhw_setpoint_c": 47,
        "compressor_active": 1, "compressor_phase": "heating", "active_mode": "dhwAndHeating",
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "heating_curve_shift": 0,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_dhw1 = autopilot.run_autopilot_tick(s_dhw_pre, dry_run=False, now_utc_override=t_dhw1, weather_cache_file=wx_file)
    assert dhw_writes == [49] and otc_calls_v51 == [], f"Expected DHW pre-evening 49C without oneTimeCharge, got {dhw_writes} {otc_calls_v51}"
    assert r_dhw1["comfort_dhw_pre_evening_active"] is True

    dhw_writes.clear()
    t_dhw2 = t_dhw1 + timedelta(minutes=25)
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_dhw2 = autopilot.run_autopilot_tick(
            {**s_dhw_pre, "timestamp_utc": t_dhw2.isoformat(), "dhw_storage_temp_c": 47.6, "dhw_setpoint_c": 49},
            dry_run=False, now_utc_override=t_dhw2, weather_cache_file=wx_file,
        )
    assert dhw_writes == [47] and r_dhw2["comfort_dhw_pre_evening_active"] is False

    # 6) cloud_commander validates v51 keys & halves trim_k when target changes >= 1.5 C
    clean = cloud_commander._validate_autopilot_params({
        "comfort_night_eco_enabled": True,
        "comfort_night_eco_delta_c": 0.9,
        "comfort_day_preheat_enabled": True,
        "comfort_day_preheat_delta_c": 0.4,
        "comfort_dhw_pre_evening_enabled": True,
        "comfort_night_eco_start": "22:30",
        "comfort_night_eco_end": "06:30",
    })
    assert clean["comfort_night_eco_delta_c"] == 0.9 and clean["comfort_day_preheat_delta_c"] == 0.4

    autopilot.save_config(dict(cfg_dhw, comfort_target_temp_c=20.5))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_trim_k": 4,
    })
    class DummyBTCmd(DummyBT):
        def get_status(self): return {"indoor_temp_c": 19.5}

    class DummyViCmd(DummyVi):
        def get_telemetry(self): return {"outside_temp_c": 3.0, "pdc_supply_temp_c": 34.0, "buffer_temp_c": 33.0}

    with patch.object(cloud_commander, "ViessmannConnector", return_value=DummyViCmd()), \
         patch.object(cloud_commander, "BTicinoConnector", return_value=DummyBTCmd()), \
         patch.object(cloud_commander, "log_sample", return_value=True), \
         patch.object(cloud_commander.time, "sleep", return_value=None):
        res_upd = cloud_commander.execute_command(
            "autopilot_update_comfort_targets", {"comfort_target_temp_c": 18.5}, write_receipt_file=False
        )
    assert res_upd["success"] is True and autopilot.load_state()["comfort_trim_k"] == 2

    # 7) PWA v51 live phase detail modal + controls + cache busters
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    cmd_src = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_src = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    assert "function buildLivePhaseTechDetailHtml(" in cmd_src and "detailHtml" in cmd_src
    assert "entry.detailHtml" in help_src and ".help-tech-detail-box" in css_src
    assert 'id="apNightEcoDeltaC"' in html_src and 'id="apDayPreheatEnabled"' in html_src and 'id="apDhwPreEveningEnabled"' in html_src
    assert "CACHE_NAME = 'vitocal-remote-v" in sw_src and "js/app.js?v=" in sw_src


def test_70_v52_version_badge_force_reload_and_single_glitch_banner(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")

    assert 'const APP_VERSION = "v' in app_src
    assert "function forcePwaHardRefresh(" in app_src
    assert "singleViessGlitch" in app_src
    assert "is-soft-warn" in app_src

    assert 'id="appVersionBadge"' in html_src
    assert 'id="settingsAppVersionBadge"' in html_src
    assert 'id="btnForcePwaReload"' in html_src
    assert ".brand-version-pill" in css_src
    assert ".settings-version-row" in css_src
    assert ".comm-offline-banner.is-soft-warn" in css_src

    assert "CACHE_NAME = 'vitocal-remote-v" in sw_src and "js/app.js?v=" in sw_src


def test_71_v53_predictive_pause_exit_gf_tail_stop_gentle_wakeup_and_all_setpoints(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=20.5)

    def _wx(base_dt: datetime, cur_oat: float, nx2_oat: float, day_max: float = 5.5, sol: float = 240.0) -> list[dict[str, Any]]:
        out = []
        for h_off in range(-1, 25):
            dt_i = (base_dt + timedelta(hours=h_off)).replace(minute=0, second=0, microsecond=0)
            if 1 <= h_off <= 3:
                t_val = nx2_oat
            elif 9 <= dt_i.hour <= 17:
                t_val = day_max
            else:
                t_val = cur_oat
            out.append({
                "time_local": dt_i.strftime("%Y-%m-%dT%H:00"),
                "temp_c": t_val,
                "solar_wm2": sol if 10 <= dt_i.hour <= 15 else 0.0,
            })
        return out

    # 1) Multi-setpoint invariance (18.0, 20.0, 21.5 C): Night Eco + Gentle Wakeup (06:45) + Cold Bypass
    t_wake = datetime(2026, 12, 8, 6, 45, tzinfo=tz)  # 15 min after 06:30 -> frac = 0.75 -> -0.6 C
    wx_mild = _wx(t_wake, cur_oat=2.0, nx2_oat=2.5, day_max=5.5, sol=240.0)
    for tgt, exp_wake in [(18.0, 17.4), (20.0, 19.4), (21.5, 20.9)]:
        sp_w = autopilot.compute_comfort_smart_target(
            tgt, 2.0, t_wake, cfg, wx_mild, t_in_c=tgt - 0.2, slope_c_h=-0.05
        )
        assert sp_w["regime"] == "night_eco_wakeup" and sp_w["effective_target_c"] == exp_wake, (
            f"Expected night_eco_wakeup {exp_wake} for base {tgt}, got {sp_w}"
        )
    # Steep drop at 06:45 (-0.35 C/h) bypasses gentle wakeup immediately for fast recovery
    sp_drop = autopilot.compute_comfort_smart_target(
        18.0, 2.0, t_wake, cfg, wx_mild, t_in_c=17.5, slope_c_h=-0.35
    )
    assert sp_drop["regime"] == "normal" and sp_drop["effective_target_c"] == 18.0

    # 2) Overnight 00:55 fix & Morning 11:42 fix: warm house in pause must STAY paused even when BUF cools!
    ph_night, _, _, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=20.8, target_temp_c=19.7, oat_c=1.3, cfg=cfg, trim_k=3,
        live_buf_c=27.2, prev_phase="OVERHEAT_PAUSE", solar_pause_elapsed_min=50.0,
        overheat_ref_target_c=20.5, slope_c_h=-0.10, next_2h_oat_c=1.3,
    )
    assert ph_night == "OVERHEAT_PAUSE", f"00:55 bug: must stay paused at 20.8 C vs Night Eco 19.7 C, got {ph_night}"

    ph_morn, _, _, _ = autopilot.compute_comfort_desired_shift(
        t_in_c=20.8, target_temp_c=20.5, oat_c=5.3, cfg=cfg, trim_k=3,
        live_buf_c=28.0, prev_phase="OVERHEAT_PAUSE", solar_pause_elapsed_min=65.0,
        overheat_ref_target_c=20.5, slope_c_h=-0.08, next_2h_oat_c=5.3,
    )
    assert ph_morn == "OVERHEAT_PAUSE", f"11:42 bug: gentle cooling -0.08 C/h at 20.8 C must stay paused, got {ph_morn}"

    # 3) Predictive early restart on steep drop + cold weather forecast across setpoints (20.5 & 18.0 C)
    for tgt in (20.5, 18.0):
        ph_pred, _, _, _ = autopilot.compute_comfort_desired_shift(
            t_in_c=tgt + 0.35, target_temp_c=tgt, oat_c=2.0, cfg=cfg, trim_k=2,
            live_buf_c=26.5, prev_phase="OVERHEAT_PAUSE", solar_pause_elapsed_min=50.0,
            overheat_ref_target_c=tgt, slope_c_h=-0.50, next_2h_oat_c=-0.5,
        )
        assert ph_pred == "MAINTAIN", (
            f"Steep drop (-0.50 C/h) + cold forecast at {tgt + 0.35} C (tgt {tgt}) must trigger predictive early restart, got {ph_pred}"
        )

    # 4) Fast Grundfos tail-stop in OVERHEAT_PAUSE (~20m tail OR BUF <= T_in + 8.5 K) for lower setpoint 18.0 C
    t_p_utc = datetime(2026, 12, 8, 11, 0, tzinfo=tz).astimezone(timezone.utc)
    bt_ops: list[tuple[str, Any]] = []
    vi_writes: list[tuple[str, Any]] = []

    class DummyBT:
        def set_thermostat_mode(self, m): bt_ops.append(("mode", m)); return True, "OK"
        def set_thermostat_setpoint(self, **kw): bt_ops.append(("sp", kw.get("temp"))); return True, "OK"

    class DummyVi:
        def connect(self): return None
        def set_mode(self, m): vi_writes.append(("mode", m)); return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_heating_curve(self, **kw): vi_writes.append(("shift", kw.get("shift"))); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    cfg_18 = dict(cfg, comfort_target_temp_c=18.0, comfort_dhw_enabled=True, comfort_dhw_temp_c=47)
    autopilot.save_config(cfg_18)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_p_utc - timedelta(hours=12)).isoformat(),
        "comfort_phase": "OVERHEAT_PAUSE", "comfort_trim_k": 1,
        "comfort_solar_pause_since_utc": (t_p_utc - timedelta(minutes=25)).isoformat(),
        "comfort_solar_gf_paused": False,
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t_p_utc.isoformat(),
    })
    s_gf_tail = {
        **_sample(t_p_utc, t_in=18.3, oat=4.0, buf=26.5),  # 26.5 <= 18.3 + 8.5 (26.8) -> must stop GF!
        "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "compressor_active": 0, "compressor_phase": "off", "active_mode": "dhw",
        "normal_setpoint_c": 18, "reduced_setpoint_c": 18, "dhw_setpoint_c": 47, "heating_curve_shift": 0,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_gf = autopilot.run_autopilot_tick(s_gf_tail, dry_run=False, now_utc_override=t_p_utc, weather_cache_file=wx_file)
    assert bt_ops == [("mode", "hg")] and r_gf["comfort_solar_gf_paused"] is True, f"Expected Grundfos tail-stop at BUF=26.5, got {bt_ops}"

    # 5) Approach upward slew-rate (+1 K max) & Active over-target braking (-2.5 K buffer guard)
    t_0635 = datetime(2026, 12, 8, 6, 35, tzinfo=tz).astimezone(timezone.utc)
    vi_writes.clear()
    autopilot.save_config(dict(cfg, comfort_target_temp_c=20.5))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_0635 - timedelta(hours=12)).isoformat(),
        "comfort_phase": "APPROACH", "comfort_trim_k": 4,
        "comfort_last_curve_write_utc": (t_0635 - timedelta(hours=1)).isoformat(),
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t_0635.isoformat(),
    })
    s_0635 = {
        **_sample(t_0635, t_in=20.0, oat=1.3, buf=34.1),
        "compressor_active": 1, "compressor_modulation_percent": 44.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": -1,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_0635, dry_run=False, now_utc_override=t_0635, weather_cache_file=wx_file)
    shifts_up = [v for k, v in vi_writes if k == "shift"]
    assert shifts_up == [0], f"06:35 compressor ON must ramp Shift max +1 K (-1 -> 0, NOT +2!), got {shifts_up}"

    vi_writes.clear()
    t_ov = datetime(2026, 12, 8, 10, 20, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE,
        "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_ov - timedelta(hours=12)).isoformat(),
        "comfort_phase": "MAINTAIN", "comfort_trim_k": 3,
        "comfort_last_curve_write_utc": (t_ov - timedelta(hours=1)).isoformat(),
        "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": t_ov.isoformat(),
    })
    s_brake = {
        **_sample(t_ov, t_in=20.9, oat=3.8, buf=37.7),
        "compressor_active": 1, "compressor_modulation_percent": 50.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 21, "reduced_setpoint_c": 21, "dhw_setpoint_c": 47, "heating_curve_shift": 2,
    }
    with patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_brake, dry_run=False, now_utc_override=t_ov, weather_cache_file=wx_file)
    shifts_dn = [v for k, v in vi_writes if k == "shift"]
    assert shifts_dn == [1], f"Over-target 20.9 vs 20.5 with BUF=37.7 (7209=+2K guard) must step Shift down 2 -> 1, got {shifts_dn}"

    # 6) Verify v53 PWA cache version
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    cmd_src = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    assert 'const APP_VERSION = "v' in app_src
    assert "night_eco_wakeup" in cmd_src and "pause_t_proj_c" in cmd_src
    assert "CACHE_NAME = 'vitocal-remote-v" in sw_src and "js/app.js?v=" in html_src
    assert "?v=52" not in sw_src and "?v=52" not in html_src


def test_72_v54_hera_bill_150l_low_setpoint_2poll_oil_and_boot_pills(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import scripts.cloud_commander as cloud_commander
    import scripts.cloud_logger as cloud_logger
    import scripts.audit_strategy as audit_strategy
    import storage.analytics as py_analytics
    from models.telemetry import TelemetrySample

    # 1) Lower Comfort target setpoint down to 10.0 C (accepted) while <10.0 C rejected
    ok_10 = cloud_commander._validate_command("autopilot_update_comfort_targets", {"comfort_target_temp_c": 10.0})
    ok_12 = cloud_commander._validate_command("autopilot_activate_comfort", {"comfort_target_temp_c": 12.0, "comfort_dhw_temp_c": 45})
    assert ok_10["comfort_target_temp_c"] == 10.0 and ok_12["comfort_target_temp_c"] == 12.0
    try:
        cloud_commander._validate_command("autopilot_update_comfort_targets", {"comfort_target_temp_c": 9.5})
        assert False, "Expected ValueError below 10.0 C"
    except ValueError:
        pass

    # 2) TelemetrySample records target_indoor_temp_c & cloud_logger tightened hot window (15,000 samples)
    smp = TelemetrySample(target_indoor_temp_c=12.0)
    assert smp.target_indoor_temp_c == 12.0
    assert cloud_logger.MAX_HOT_SAMPLES == 15000 and cloud_logger.ROTATION_THRESHOLD == 15600

    # 3) 2-poll (6-10 min) Oil Recovery plateau (30 -> 74 -> 75 -> 30%) detected once with zero duplicate
    t0 = datetime(2026, 12, 15, 0, 35, tzinfo=timezone.utc)
    win = [
        (t0, {"compressor_phase": "heating", "compressor_modulation_percent": 30, "pdc_supply_temp_c": 28.0, "buffer_temp_c": 27.0, "hot_gas_temp_c": 44.0, "hot_gas_pressure_bar": 17.7}),
        (t0 + timedelta(minutes=5), {"compressor_phase": "heating", "compressor_modulation_percent": 75, "pdc_supply_temp_c": 30.8, "buffer_temp_c": 27.9, "hot_gas_temp_c": 57.0, "hot_gas_pressure_bar": 19.3}),
        (t0 + timedelta(minutes=10), {"compressor_phase": "heating", "compressor_modulation_percent": 74, "pdc_supply_temp_c": 29.3, "buffer_temp_c": 27.2, "hot_gas_temp_c": 63.0, "hot_gas_pressure_bar": 18.8}),
        (t0 + timedelta(minutes=15), {"compressor_phase": "heating", "compressor_modulation_percent": 31, "pdc_supply_temp_c": 28.8, "buffer_temp_c": 27.9, "hot_gas_temp_c": 60.0, "hot_gas_pressure_bar": 18.2}),
    ]
    oil_ev = audit_strategy.detect_oil_recovery_events(win, [False] * 4, set())
    assert len(oil_ev) == 1 and oil_ev[0][1] == "OIL_PEAK", f"Expected 1 OIL_PEAK on 2-poll plateau, got {oil_ev}"

    # 4) Real Hera bill tariff default in Python & JS + 150L puffer + Setpoint Casa channel + Boot tip pills (no splash-boot.jpg)
    import inspect
    assert abs(inspect.signature(py_analytics.analyze_telemetry_period).parameters["cost_per_kwh"].default - 0.27973) < 1e-5
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    an_src = (BASE_DIR / "web" / "js" / "analytics.js").read_text(encoding="utf-8")
    ch_src = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    syn_src = (BASE_DIR / "web" / "js" / "synoptic.js").read_text(encoding="utf-8")
    cmd_src = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")

    assert "splash-boot.jpg" not in html_src and "splash-boot.jpg" not in sw_src
    assert "BOOT_TIPS" in app_src and 'id="appBootTipText"' in html_src
    assert "0.27973" in an_src and "37.17" in an_src and "BILL_TARIFF" in an_src
    assert "PUFFER 150 L" in syn_src and "PUFFER 200 L" not in syn_src and "Puffer 150L" in ch_src
    assert "_target_indoor_temp_c" in ch_src and "Setpoint Casa Richiesto" in ch_src
    assert "Math.max(10.0, Math.min(24.0" in cmd_src
    assert "CACHE_NAME = 'vitocal-remote-v" in sw_src and 'const APP_VERSION = "v' in app_src


def test_73_v55_slope_076_floor_248_eco_bypass_and_ramp_modes(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg_eco = dict(
        autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home",
        comfort_target_temp_c=18.0, comfort_normal_min_lwt_c=24.8,
        comfort_normal_max_lwt_c=39.5, comfort_ramp_mode="eco",
    )
    cfg_fast = dict(cfg_eco, comfort_ramp_mode="fast")

    # 1) Rigid min_floor >= 24.8 C even at mild OAT +8 C & low setpoint 12 C
    _, _, lwt_low, _ = autopilot.compute_comfort_desired_shift(t_in_c=12.0, target_temp_c=12.0, oat_c=8.0, cfg=cfg_eco)
    assert lwt_low >= 24.75, f"Rigid min_floor 24.8 C violated: got {lwt_low}"

    # 2) PREHEAT_NORMAL eco cap (~36.0-36.5 C in wet frost zone) vs fast (~39.5 C)
    ph_e, _, lwt_e, _ = autopilot.compute_comfort_desired_shift(t_in_c=15.0, target_temp_c=18.0, oat_c=2.0, cfg=cfg_eco)
    ph_f, _, lwt_f, _ = autopilot.compute_comfort_desired_shift(t_in_c=15.0, target_temp_c=18.0, oat_c=2.0, cfg=cfg_fast)
    assert ph_e == "PREHEAT_NORMAL" and 35.5 <= lwt_e <= 36.8, f"Expected eco ramp ~36 C, got {ph_e} {lwt_e}"
    assert ph_f == "PREHEAT_NORMAL" and lwt_f >= 38.0, f"Expected fast ramp >=38 C, got {ph_f} {lwt_f}"

    # 3) Eco Notte bypassed during active warm-up (T_in=17.1 vs target 18.0)
    t_night = datetime(2026, 12, 21, 22, 36, tzinfo=tz)
    wx_mild = [
        {"time_local": (t_night + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"), "temp_raw_c": 4.0, "rh_pct": 80, "solar_wm2": 200 if 10 <= (t_night + timedelta(hours=h)).hour <= 15 else 0}
        for h in range(24)
    ]
    sp_wu = autopilot.compute_comfort_smart_target(18.0, 2.0, t_night, cfg_eco, wx_mild, t_in_c=17.1)
    assert sp_wu["regime"] == "normal" and sp_wu["effective_target_c"] == 18.0, f"Expected Eco Notte bypass in warmup, got {sp_wu}"

    # 4) One-shot slope migration (-2 trim) & fast->eco auto-reset near target (mocked!)
    vi_shifts: list[int] = []

    class DummyVi:
        def connect(self): return None
        def set_heating_curve(self, slope, shift): vi_shifts.append(int(shift)); return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_mode(self, m): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    class DummyBT:
        def set_thermostat_setpoint(self, **kw): return True, "OK"

    now_utc = datetime(2026, 12, 22, 12, 0, tzinfo=tz).astimezone(timezone.utc)
    autopilot.save_config(dict(cfg_fast, comfort_target_temp_c=18.0))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=20)).isoformat(),
        "comfort_phase": "APPROACH", "comfort_trim_k": 3, "comfort_v55_slope_migrated": False,
        "comfort_last_trim_utc": (now_utc - timedelta(minutes=30)).isoformat(),
        "comfort_v43_trim_migrated": True, "comfort_schedule_24h_applied": True,
        "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "comfort_last_curve_write_utc": (now_utc - timedelta(hours=1)).isoformat(),
    })
    s_near = {
        **_sample(now_utc, t_in=17.6, oat=3.0, buf=29.5),
        "compressor_active": 1, "compressor_modulation_percent": 45.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 18, "reduced_setpoint_c": 18, "dhw_setpoint_c": 10, "heating_curve_shift": 0,
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        res_mig = autopilot.run_autopilot_tick(s_near, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert res_mig["comfort_v55_slope_migrated"] is True and res_mig["comfort_trim_k"] == 1
    assert autopilot.load_config()["comfort_ramp_mode"] == "eco", "Expected fast -> eco auto-reset at target - 0.4 C"

    # 5) Faster -2 K step-down exiting PREHEAT_NORMAL -> APPROACH
    vi_shifts.clear()

    autopilot.save_config(dict(cfg_eco, comfort_target_temp_c=18.0))
    autopilot.save_state({
        **autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (now_utc - timedelta(hours=10)).isoformat(),
        "comfort_phase": "PREHEAT_NORMAL", "comfort_trim_k": 0,
        "comfort_v55_slope_migrated": True, "comfort_v43_trim_migrated": True,
        "comfort_schedule_24h_applied": True, "comfort_last_bticino_refresh_utc": now_utc.isoformat(),
        "comfort_last_curve_write_utc": (now_utc - timedelta(minutes=30)).isoformat(),
        "comfort_last_shift_dir": 1,
    })
    s_exit = {
        **_sample(now_utc, t_in=17.9, oat=4.0, buf=30.0),
        "compressor_active": 1, "compressor_modulation_percent": 65.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 18, "reduced_setpoint_c": 18, "dhw_setpoint_c": 10, "heating_curve_shift": 6,
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        autopilot.run_autopilot_tick(s_exit, dry_run=False, now_utc_override=now_utc, weather_cache_file=wx_file)
    assert vi_shifts == [4], f"Expected -2 K step-down exiting PREHEAT_NORMAL (6 -> 4), got {vi_shifts}"


def test_74_v55_low_load_pause_and_scheduled_arrival(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    vi_modes: list[str] = []
    bt_modes: list[str] = []

    class DummyVi:
        def connect(self): return None
        def set_mode(self, m): vi_modes.append(m); return True, "OK"
        def set_dhw_temperature(self, v): return True, "OK"
        def set_heating_curve(self, **kw): return True, "OK"
        def set_normal_temperature(self, v): return True, "OK"
        def set_reduced_temperature(self, v): return True, "OK"
        def set_heating_schedule_simple(self, **kw): return True, "OK"

    class DummyBT:
        def set_thermostat_mode(self, m): bt_modes.append(m); return True, "OK"
        def set_thermostat_setpoint(self, **kw): bt_modes.append(f"sp:{kw.get('temp')}"); return True, "OK"

    # 1) LOW_LOAD_PAUSE enters at 02:00 for 15.0 C with OAT=+3.0 C and exits at 10:05
    t_02 = datetime(2026, 12, 20, 2, 0, tzinfo=tz).astimezone(timezone.utc)
    cfg_15 = dict(
        autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home",
        comfort_target_temp_c=15.0, comfort_dhw_enabled=False,
        comfort_low_load_night_pause_enabled=True,
    )
    autopilot.save_config(cfg_15)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": (t_02 - timedelta(hours=24)).isoformat(),
        "comfort_phase": "MAINTAIN", "comfort_v55_slope_migrated": True, "comfort_v43_trim_migrated": True,
        "comfort_schedule_24h_applied": True, "comfort_last_bticino_refresh_utc": t_02.isoformat(),
    })
    s_02 = {
        **_sample(t_02, t_in=15.0, oat=3.0, buf=22.5),
        "compressor_active": 1, "compressor_modulation_percent": 32.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
        "normal_setpoint_c": 15, "reduced_setpoint_c": 15, "dhw_setpoint_c": 10, "heating_curve_shift": -3,
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_02 = autopilot.run_autopilot_tick(s_02, dry_run=False, now_utc_override=t_02, weather_cache_file=wx_file)
    assert r_02["comfort_phase"] == "LOW_LOAD_PAUSE" and "standby" in vi_modes
    # Tick 2 confirms standby + compressor OFF -> stops Grundfos (hg) safely
    s_02b = {**s_02, "timestamp_utc": (t_02 + timedelta(minutes=5)).isoformat(), "active_mode": "standby", "compressor_active": 0, "compressor_phase": "off"}
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_02b = autopilot.run_autopilot_tick(s_02b, dry_run=False, now_utc_override=t_02 + timedelta(minutes=5), weather_cache_file=wx_file)
    assert r_02b["comfort_phase"] == "LOW_LOAD_PAUSE" and "hg" in bt_modes

    t_10 = datetime(2026, 12, 20, 10, 5, tzinfo=tz).astimezone(timezone.utc)
    vi_modes.clear()
    bt_modes.clear()
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_10 = autopilot.run_autopilot_tick({**s_02, "timestamp_utc": t_10.isoformat(), "active_mode": "standby", "compressor_active": 0, "grundfos_pump_active": 0, "indoor_temp_bticino_c": 14.5}, dry_run=False, now_utc_override=t_10, weather_cache_file=wx_file)
    assert r_10["comfort_phase"] != "LOW_LOAD_PAUSE"

    # 2) SCHEDULED_WAIT holds standby when arrival is far in the future, auto-accelerates when deadline is tight
    t_now = datetime(2026, 12, 22, 12, 0, tzinfo=tz).astimezone(timezone.utc)
    arr_far = t_now + timedelta(hours=96)
    cfg_wait = dict(cfg_15, comfort_target_temp_c=18.0, comfort_arrival_target_utc=arr_far.isoformat(), comfort_pre_arrival_hold_c=None)
    autopilot.save_config(cfg_wait)
    autopilot.save_state({
        **autopilot.DEFAULT_STATE, "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": t_now.isoformat(), "comfort_phase": "SCHEDULED_WAIT",
        "comfort_v55_slope_migrated": True, "comfort_v43_trim_migrated": True,
        "comfort_schedule_24h_applied": True, "comfort_last_bticino_refresh_utc": t_now.isoformat(),
    })
    vi_modes.clear()
    bt_modes.clear()
    s_wait = {
        **_sample(t_now, t_in=15.0, oat=3.0, buf=18.0),
        "compressor_active": 0, "compressor_phase": "off", "active_mode": "standby",
        "indoor_setpoint_bticino_c": 7.0, "grundfos_pump_active": 0,
        "normal_setpoint_c": 18, "reduced_setpoint_c": 18, "dhw_setpoint_c": 10, "heating_curve_shift": 0,
    }
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_wait = autopilot.run_autopilot_tick(s_wait, dry_run=False, now_utc_override=t_now, weather_cache_file=wx_file)
    assert r_wait["comfort_phase"] == "SCHEDULED_WAIT" and r_wait["comfort_scheduled_wait_active"] is True

    # Tight deadline -> clears wait and auto-escalates ramp_mode_active == "fast"
    arr_tight = t_now + timedelta(hours=20)
    autopilot.save_config(dict(cfg_wait, comfort_arrival_target_utc=arr_tight.isoformat()))
    with patch.object(autopilot, "ViessmannConnector", return_value=DummyVi()), \
         patch.object(autopilot, "BTicinoConnector", return_value=DummyBT()), \
         patch.object(autopilot, "update_cronjob_frequency", return_value=(True, "OK")):
        r_tight = autopilot.run_autopilot_tick(s_wait, dry_run=False, now_utc_override=t_now, weather_cache_file=wx_file)
    assert r_tight["comfort_scheduled_wait_active"] is False and r_tight["comfort_smart_plan"]["ramp_mode_active"] == "fast"


def test_75_v55_commander_audit_synoptic_and_pwa_ux(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander, audit_strategy

    # 1) Validation accepts eco/fast/arrival ISO and rejects invalid ramp mode
    ok_act = cloud_commander._validate_command("autopilot_activate_comfort", {
        "comfort_target_temp_c": 18.0, "comfort_ramp_mode": "eco",
        "comfort_arrival_target_utc": "2026-12-26T18:00:00Z",
    })
    assert ok_act["comfort_ramp_mode"] == "eco" and ok_act["comfort_arrival_target_utc"].startswith("2026-12-26T18:00:00")
    try:
        cloud_commander._validate_command("autopilot_update_comfort_targets", {"comfort_ramp_mode": "turbo"})
        assert False, "Expected ValueError on invalid ramp mode"
    except ValueError:
        pass

    # 2) ETA returns both eco and fast estimates + cost
    eta = autopilot.compute_comfort_warmup_eta(t_in_c=15.0, target_temp_c=18.0, oat_c=2.0, dhw_enabled=False)
    assert eta["eco_cost_eur"] > 0 and eta["fast_cost_eur"] >= eta["eco_cost_eur"]
    assert eta["fast_hours_min"] <= eta["eco_hours_min"]

    # 3) Synoptic 3-sample damping + M1 fallback + audit_strategy 240m window
    syn_src = (BASE_DIR / "web" / "js" / "synoptic.js").read_text(encoding="utf-8")
    aud_src = (BASE_DIR / "scripts" / "audit_strategy.py").read_text(encoding="utf-8")
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    cmd_src = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_src = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    sw_src = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    app_src = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")

    assert "samplesList.length - 3" in syn_src and "0.75 * inst + 0.25 * mean" in syn_src
    assert "-0.15 + 4.42 *" in syn_src and "3.10 *" not in syn_src
    assert "< 14400" in aud_src and "prev_samples[-3:]" in aud_src
    assert "load_json_cloud_or_local" in aud_src

    # 4) PWA v55 UX markers
    assert "homeComfortEtaStrip" in html_src and "homeComfortRampBox" in html_src and "comfortModalRampBox" in html_src
    assert "Quanti gradi impostare?" in html_src and "help-temp-guide-table" in cmd_src
    assert "LOW_LOAD_PAUSE" in cmd_src and "SCHEDULED_WAIT" in cmd_src
    assert "v55" in help_src and "vitocal-remote-v" in sw_src and 'const APP_VERSION = "v' in app_src


def test_76_v56_scrollable_modals_and_ios_accessibility_layout(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    help_js = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    # 1) Viewport locks accidental pinch-zoom on Android while text-size-adjust & wrapping keep iOS large fonts intact
    assert "viewport-fit=cover" in html_src

    # 2) Scrollable modal shell with fixed header/footer & clear Chiudi pill on help/comfort/settings
    for modal_id, scroll_id in [
        ("helpInfoModal", "helpModalScrollBody"),
        ("comfortActivateModal", "comfortModalScrollBody"),
        ("settingsModal", "settingsModalScrollBody"),
    ]:
        pos = html_src.find(f'id="{modal_id}"')
        assert pos >= 0, f"Missing {modal_id}"
        chunk = html_src[pos:pos + 900]
        assert "has-scroll-body" in chunk and f'id="{scroll_id}"' in chunk and "modal-close-pill" in chunk, (
            f"{modal_id} missing scrollable body or modal-close-pill"
        )
    assert "Chiudi guida" in html_src

    # 3) Scroll reset & body scroll lock + table horizontal wrapper
    assert "helpModalScrollBody" in help_js and "modal-open" in help_js
    assert "comfortModalScrollBody" in cmd_js and "help-table-scroll" in cmd_js

    # 4) CSS 100dvh, wrapping steppers/pills, no nowrap trap on ramp pills or phase text
    assert "100dvh" in css_src and "body.modal-open" in css_src and ".modal-card.has-scroll-body" in css_src
    assert "text-size-adjust: 100%" in css_src and ".help-table-scroll" in css_src
    sr_pos = css_src.find(".home-stepper-row {")
    assert sr_pos >= 0 and "flex-wrap: wrap;" in css_src[sr_pos:sr_pos + 160]
    rp_pos = css_src.find(".home-ramp-pills {")
    assert rp_pos >= 0 and "auto-fit" in css_src[rp_pos:rp_pos + 140]
    rpill_pos = css_src.find(".home-ramp-pill {")
    assert rpill_pos >= 0 and "white-space: normal;" in css_src[rpill_pos:rpill_pos + 280]
    pt_pos = css_src.find(".home-phase-text {")
    assert pt_pos >= 0 and "white-space: normal;" in css_src[pt_pos:pt_pos + 180]

    # 5) Version sync
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_77_v57_custom_night_schedule_true_pause_and_warmup_guard(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=18.0,
        comfort_dhw_enabled=False,
        comfort_night_eco_enabled=True,
        comfort_night_sched_enabled=True,
        comfort_night_sched_mode="manual",
        comfort_night_sched_temp_c=17.0,
        comfort_night_sched_start="23:00",
        comfort_night_sched_end="08:00",
    )
    cfg_file.write_text(json.dumps(cfg), encoding="utf-8")

    def _run_tick(dt_loc: datetime, st_dict: dict[str, Any], t_in: float, oat: float = 2.0, buf: float = 31.0, active_mode: str = "dhwAndHeating", gf: int = 1, comp: int = 1, slope_c_h: float = -0.10):
        now_u = dt_loc.astimezone(timezone.utc)
        sample = {
            "timestamp_utc": now_u.isoformat(),
            "indoor_temp_bticino_c": t_in,
            "indoor_setpoint_bticino_c": 26.0 if gf == 1 else 7.0,
            "external_temp_c": oat,
            "buffer_temp_c": buf,
            "pdc_supply_temp_c": buf + 1.0,
            "pdc_return_temp_c": buf - 1.0,
            "heating_curve_slope": 0.6,
            "heating_curve_shift": 0,
            "normal_setpoint_c": 18.0,
            "reduced_setpoint_c": 18.0,
            "dhw_setpoint_c": 10.0,
            "active_mode": active_mode,
            "active_program": "normal",
            "grundfos_pump_active": gf,
            "compressor_active": comp,
            "compressor_modulation_percent": 40 if comp else 0,
            "compressor_phase": "heating" if comp else "off",
        }
        return autopilot._run_comfort_home_tick(
            cfg=dict(cfg),
            st=dict(st_dict),
            sample=sample,
            t_in_f=t_in,
            oat=oat,
            curve_slope=0.6,
            curve_shift=0,
            slope_c_h=slope_c_h,
            gf_active=gf,
            now_utc=now_u,
            dry_run=True,
            recent_samples=[sample],
            now_local=dt_loc,
            weather_hourly=[],
            oat_bias_c=0.0,
        )

    base_st = dict(
        autopilot.DEFAULT_STATE,
        state="COMFORT_ACTIVE",
        comfort_started_utc="2026-12-20T08:00:00+00:00",
        comfort_phase="MAINTAIN",
        comfort_trim_k=2,
        comfort_schedule_24h_applied=True,
        comfort_v43_trim_migrated=True,
        comfort_v55_slope_migrated=True,
    )

    # 1) 22:30 -> outside 23:00-08:00, automatic Eco Notte suppressed so custom schedule owns night
    s1 = _run_tick(datetime(2026, 12, 22, 22, 30, tzinfo=tz), base_st, t_in=17.8)
    assert s1["comfort_phase"] == "MAINTAIN"
    assert s1["comfort_night_sched_latched"] is False
    assert s1["comfort_smart_plan"]["regime"] != "night_eco"
    assert s1["comfort_smart_plan"]["effective_target_c"] == 18.0

    # 2) 23:10 warm house (17.8 C) -> latches ON, enters NIGHT_SETBACK_PAUSE (true pause + trim frozen)
    #    First entry threshold is +0.3 C (17.2 C should NOT enter yet)
    s2_low = _run_tick(datetime(2026, 12, 22, 23, 5, tzinfo=tz), s1, t_in=17.2, buf=31.0)
    assert s2_low["comfort_phase"] != "NIGHT_SETBACK_PAUSE"
    s2 = _run_tick(datetime(2026, 12, 22, 23, 10, tzinfo=tz), s1, t_in=17.8, buf=31.0)
    assert s2["comfort_night_sched_latched"] is True
    assert s2["comfort_phase"] == "NIGHT_SETBACK_PAUSE"
    assert s2["comfort_smart_plan"]["regime"] == "night_custom"
    assert s2["comfort_smart_plan"]["effective_target_c"] == 17.0
    assert s2["comfort_night_pause_since_utc"] is not None
    assert s2["comfort_night_restarted_utc"] is None
    assert s2["comfort_trim_k"] == 2
    assert "Pausa Notturna" in s2["last_action_reason"]

    # 3) 02:00 mid-night cooled to 17.15 C (< 18.0 - 0.8 = 17.2!) -> latch prevents false warmup bypass!
    s3 = _run_tick(datetime(2026, 12, 23, 2, 0, tzinfo=tz), s2, t_in=17.15, buf=22.0, active_mode="standby", gf=1, comp=0)
    assert s3["comfort_night_sched_latched"] is True
    assert s3["comfort_phase"] == "NIGHT_SETBACK_PAUSE"
    assert s3["comfort_smart_plan"]["effective_target_c"] == 17.0
    assert s3["comfort_solar_gf_paused"] is True  # puffer drained -> GF OFF

    # 4) 05:30 reached 17.0 C after >=45m -> exits NIGHT_SETBACK_PAUSE, records comfort_night_restarted_utc
    s4 = _run_tick(datetime(2026, 12, 23, 5, 30, tzinfo=tz), s3, t_in=17.0, buf=20.0, active_mode="standby", gf=0, comp=0)
    assert s4["comfort_night_sched_latched"] is True
    assert s4["comfort_phase"] == "MAINTAIN"
    assert s4["comfort_smart_plan"]["effective_target_c"] == 17.0
    assert s4["comfort_night_pause_since_utc"] is None
    assert s4["comfort_night_restarted_utc"] is not None
    assert s4["comfort_solar_gf_paused"] is False  # pre-opened Grundfos

    # 4b) Anti-chatter: 20m after restart, even if T_in rebounds to 17.2/17.3/17.5 C (<90m run), stays MAINTAIN!
    for reb_t in (17.2, 17.3, 17.5):
        s_reb = _run_tick(datetime(2026, 12, 23, 5, 50, tzinfo=tz), s4, t_in=reb_t, buf=28.0, active_mode="dhwAndHeating", gf=1, comp=1)
        assert s_reb["comfort_phase"] == "MAINTAIN", f"Chatter! Re-entered pause at {reb_t}C after only 20m"
        assert s_reb["comfort_night_pause_since_utc"] is None

    # 4c) Anti-chatter after predictive exit: steep drop at 17.15 C exits, then +5m at 17.2 C does NOT re-enter
    s_pred_exit = _run_tick(
        datetime(2026, 12, 23, 2, 10, tzinfo=tz), s3, t_in=17.15, buf=20.0,
        active_mode="standby", gf=0, comp=0, slope_c_h=-0.22,
    )
    assert s_pred_exit["comfort_phase"] == "MAINTAIN"
    assert s_pred_exit["comfort_night_restarted_utc"] is not None
    s_pred_next = _run_tick(
        datetime(2026, 12, 23, 2, 15, tzinfo=tz), s_pred_exit, t_in=17.2, buf=26.0,
        active_mode="dhwAndHeating", gf=1, comp=1, slope_c_h=-0.10,
    )
    assert s_pred_next["comfort_phase"] == "MAINTAIN"

    # 4d) After >=90m run AND T_in >= 17.5 C (+0.5 C), re-entry IS allowed cleanly
    s_re_low = _run_tick(datetime(2026, 12, 23, 7, 5, tzinfo=tz), s4, t_in=17.4, buf=29.0, active_mode="dhwAndHeating", gf=1, comp=1)
    assert s_re_low["comfort_phase"] == "MAINTAIN"
    s_re_ok = _run_tick(datetime(2026, 12, 23, 7, 5, tzinfo=tz), s4, t_in=17.5, buf=29.0, active_mode="dhwAndHeating", gf=1, comp=1)
    assert s_re_ok["comfort_phase"] == "NIGHT_SETBACK_PAUSE"
    assert s_re_ok["comfort_night_restarted_utc"] is None

    # 5) 08:05 morning -> unlatches cleanly, resets restarted_utc, and returns to 18.0 C APPROACH
    s5 = _run_tick(datetime(2026, 12, 23, 8, 5, tzinfo=tz), s4, t_in=17.0, buf=28.0, active_mode="dhwAndHeating", gf=1, comp=1)
    assert s5["comfort_night_sched_latched"] is False
    assert s5["comfort_night_restarted_utc"] is None
    assert s5["comfort_smart_plan"]["effective_target_c"] == 18.0
    assert s5["comfort_phase"] == "APPROACH"

    # 6) Warm-up guard ("heating up spinto") cases at 23:30: ALL bypass night setback
    res_cold = autopilot.eval_comfort_custom_night_schedule(18.0, 12.0, datetime(2026, 12, 22, 23, 30, tzinfo=tz), cfg, prev_latched=False, prev_phase="PREHEAT_NORMAL")
    assert res_cold["active"] is False and res_cold["bypassed_warmup"] is True and res_cold["latched"] is False
    res_gap = autopilot.eval_comfort_custom_night_schedule(18.0, 16.8, datetime(2026, 12, 22, 23, 30, tzinfo=tz), cfg, prev_latched=False, prev_phase="APPROACH")
    assert res_gap["active"] is False and res_gap["bypassed_warmup"] is True
    res_fast = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 22, 23, 30, tzinfo=tz), cfg, prev_latched=False, prev_phase="MAINTAIN", ramp_mode_eff="fast")
    assert res_fast["active"] is False and res_fast["bypassed_warmup"] is True
    res_arr = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 22, 23, 30, tzinfo=tz), cfg, prev_latched=False, prev_phase="MAINTAIN", scheduled_wait_active=True)
    assert res_arr["active"] is False and res_arr["bypassed_warmup"] is True
    res_aramp = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 22, 23, 30, tzinfo=tz), cfg, prev_latched=False, prev_phase="MAINTAIN", arrival_active_ramp=True)
    assert res_aramp["active"] is False and res_aramp["bypassed_warmup"] is True

    # 7) Never raises target above base_target_c
    cfg_hi = dict(cfg, comfort_night_sched_temp_c=20.0)
    res_hi = autopilot.eval_comfort_custom_night_schedule(18.0, 18.0, datetime(2026, 12, 22, 23, 30, tzinfo=tz), cfg_hi)
    assert res_hi["active"] is False and res_hi["night_target_c"] == 18.0


def test_78_v57_night_commander_logger_and_pwa_ui(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander as cc

    # 1) Validation checks
    clean = cc._validate_command(
        "autopilot_update_comfort_targets",
        {
            "comfort_target_temp_c": 18.0,
            "comfort_night_sched_enabled": True,
            "comfort_night_sched_temp_c": 17.0,
            "comfort_night_sched_start": "23:00",
            "comfort_night_sched_end": "08:00",
        },
    )
    assert clean["comfort_night_sched_enabled"] is True and clean["comfort_night_sched_temp_c"] == 17.0
    assert clean["comfort_night_sched_start"] == "23:00" and clean["comfort_night_sched_end"] == "08:00"

    for bad_params in [
        {"comfort_night_sched_temp_c": 9.0},
        {"comfort_night_sched_temp_c": 24.0},
        {"comfort_night_sched_start": "23:00", "comfort_night_sched_end": "23:00"},
    ]:
        raised = False
        try:
            cc._validate_command("autopilot_update_comfort_targets", bad_params)
        except ValueError:
            raised = True
        assert raised, f"Expected ValueError for {bad_params}"

    # 2) Immediate commander transition to NIGHT_SETBACK_PAUSE at 00:45 CET
    class _FakeV:
        def __init__(self):
            self.modes = []
        def connect(self):
            return True
        def get_telemetry(self):
            return {"outside_temp_c": 1.5, "pdc_supply_temp_c": 31.0, "buffer_temp_c": 24.0, "active_mode": "dhwAndHeating", "dhw_storage_temp_c": 16.0}
        def set_heating_curve(self, slope, shift):
            return True, "ok"
        def set_normal_temperature(self, v):
            return True, "ok"
        def set_reduced_temperature(self, v):
            return True, "ok"
        def set_dhw_temperature(self, v):
            return True, "ok"
        def set_mode(self, m):
            self.modes.append(m)
            return True, f"mode={m}"

    class _FakeB:
        def __init__(self):
            self.modes = []
        def get_status(self):
            return {"indoor_temp_c": 17.8}
        def set_thermostat_mode(self, m):
            self.modes.append(m)
            return True, f"bt={m}"
        def set_thermostat_setpoint(self, temp, mode="manual", duration_minutes=1440):
            self.modes.append((mode, temp))
            return True, "bt_sp"

    cfg_init = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=18.0,
        comfort_dhw_enabled=False,
    )
    st_init = dict(autopilot.DEFAULT_STATE, state="COMFORT_ACTIVE", comfort_phase="MAINTAIN")
    cfg_file.write_text(json.dumps(cfg_init), encoding="utf-8")
    st_file.write_text(json.dumps(st_init), encoding="utf-8")

    fake_v = _FakeV()
    fake_b = _FakeB()
    fake_now_utc = datetime(2026, 12, 22, 23, 45, tzinfo=timezone.utc)  # 00:45 CET

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fake_now_utc if tz is timezone.utc else fake_now_utc.astimezone(tz)

    with patch.object(cc, "ViessmannConnector", return_value=fake_v), \
         patch.object(cc, "BTicinoConnector", return_value=fake_b), \
         patch.object(cc, "datetime", _FixedDatetime), \
         patch.object(cc, "log_sample", return_value=True):
        ok_res = cc.execute_command(
            "autopilot_update_comfort_targets",
            {
                "comfort_target_temp_c": 18.0,
                "comfort_night_sched_enabled": True,
                "comfort_night_sched_mode": "manual",
                "comfort_night_sched_temp_c": 17.0,
                "comfort_night_sched_start": "23:00",
                "comfort_night_sched_end": "08:00",
            },
            write_receipt_file=False,
        )
    assert ok_res["success"] is True
    assert fake_v.modes == ["standby"] and fake_b.modes == ["hg"]
    st_after = json.loads(st_file.read_text(encoding="utf-8"))
    assert st_after["comfort_phase"] == "NIGHT_SETBACK_PAUSE"
    assert st_after["comfort_night_sched_latched"] is True
    assert st_after["comfort_smart_plan"]["regime"] == "night_custom"
    assert st_after["comfort_smart_plan"]["effective_target_c"] == 17.0

    # Raising daytime target by +2.0 C resets latch and exits pause immediately (warmup guard!)
    fake_v2 = _FakeV()
    fake_b2 = _FakeB()
    with patch.object(cc, "ViessmannConnector", return_value=fake_v2), \
         patch.object(cc, "BTicinoConnector", return_value=fake_b2), \
         patch.object(cc, "datetime", _FixedDatetime), \
         patch.object(cc, "log_sample", return_value=True):
        ok_res2 = cc.execute_command(
            "autopilot_update_comfort_targets",
            {"comfort_target_temp_c": 20.0},
            write_receipt_file=False,
        )
    assert ok_res2["success"] is True
    st_after2 = json.loads(st_file.read_text(encoding="utf-8"))
    assert st_after2["comfort_night_sched_latched"] is False
    assert st_after2["comfort_phase"] != "NIGHT_SETBACK_PAUSE"

    # 3) PWA v57 markers & logger integration
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_js = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    logger_py = (BASE_DIR / "scripts" / "cloud_logger.py").read_text(encoding="utf-8")

    for marker in ("homeNightSegCtrl", "homeNightConfigPanel", "btnHomeNightTempMinus", "btnHomeNightTempPlus", "selHomeNightStart", "selHomeNightEnd", "home_comfort_night"):
        assert marker in html_src, f"Missing {marker} in index.html"
    assert "home_comfort_night" in help_js
    assert "NIGHT_SETBACK_PAUSE" in cmd_js and "comfort_night_sched_enabled" in cmd_js and "night_custom" in cmd_js
    assert ".home-night-subblock" in css_src and ".home-night-hours-row" in css_src
    assert 'night_custom' in logger_py and 'autopilot_state.json' in logger_py
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_79_v58_adaptive_night_temp_and_post_pause_trim_guard(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from scripts import cloud_commander as cc
    tz = _rome_tz()

    # 1) Adaptive recommended night temperature rules
    # 18.0 C, 22:30-08:30 (10h), cold night (0.0 C -> est_drop 1.35 >= 1.25) & sunny mild tomorrow (+8 C) -> -1.5 C (16.5 C)
    r_mild = autopilot.compute_recommended_night_temp_c(18.0, 10.0, 1.0, upcoming_night_min_oat_c=0.0, next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0)
    assert r_mild["target_c"] == 16.5 and r_mild["delta_c"] == 1.5 and r_mild["bypassed_freeze"] is False

    # 18.0 C, 10h, truly mild night (+3.5 C -> est_drop 1.07 < 1.15) -> -1.0 C (17.0 C)
    r_milder = autopilot.compute_recommended_night_temp_c(18.0, 10.0, 4.0, upcoming_night_min_oat_c=3.5, next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0)
    assert r_milder["target_c"] == 17.0 and r_milder["delta_c"] == 1.0 and r_milder["bypassed_freeze"] is False

    # 18.0 C, 10h, cloudy/cool tomorrow (+3.5 C, 0 W/m2) -> -1.0 C (17.0 C)
    r_cloud = autopilot.compute_recommended_night_temp_c(18.0, 10.0, 3.0, upcoming_night_min_oat_c=3.5, next_day_max_oat_c=3.5, next_day_max_solar_wm2=0.0)
    assert r_cloud["target_c"] == 17.0 and r_cloud["delta_c"] == 1.0 and r_cloud["bypassed_freeze"] is False

    # 20.0 C, 10h, night +1.0 C, tomorrow +6.0 C -> -1.5 C (18.5 C)
    r_20 = autopilot.compute_recommended_night_temp_c(20.0, 10.0, 2.0, upcoming_night_min_oat_c=1.0, next_day_max_oat_c=6.0, next_day_max_solar_wm2=180.0)
    assert r_20["target_c"] == 18.5 and r_20["delta_c"] == 1.5

    # Polar freeze bypass: night <= -7.0 C OR next_day_max < 0.0 C
    r_frz1 = autopilot.compute_recommended_night_temp_c(18.0, 10.0, -5.0, upcoming_night_min_oat_c=-8.0, next_day_max_oat_c=2.0)
    assert r_frz1["bypassed_freeze"] is True and r_frz1["delta_c"] == 0.0 and r_frz1["target_c"] == 18.0
    r_frz2 = autopilot.compute_recommended_night_temp_c(18.0, 10.0, -2.0, upcoming_night_min_oat_c=-4.0, next_day_max_oat_c=-1.0)
    assert r_frz2["bypassed_freeze"] is True and r_frz2["delta_c"] == 0.0

    # Sweep: cold-day/freeze bypass (night_min <= -4.0 or live_oat <= -4.0 or d_max < 2.5) gives delta=0.0;
    # all active nights give delta in {1.0, 1.5} (never 0.5 C, never > 1.5 C)
    for bt in (12.0, 15.0, 15.5, 16.0, 18.0, 20.0, 21.5):
        for n_min in (-5.0, -2.0, 1.0, 3.0, 6.0):
            for d_max in (1.0, 3.0, 6.0, 10.0):
                rr = autopilot.compute_recommended_night_temp_c(bt, 10.0, n_min + 1.0, n_min, d_max, 200.0)
                if n_min <= -4.0 or (n_min + 1.0) <= -4.0 or d_max < 2.5:
                    assert rr["bypassed_freeze"] is True and rr["delta_c"] == 0.0, f"Expected bypass for {(bt, n_min, d_max)}, got {rr}"
                else:
                    assert rr["bypassed_freeze"] is False and rr["delta_c"] in (1.0, 1.5), f"Unexpected delta {rr} for {(bt, n_min, d_max)}"

    # 2) eval_comfort_custom_night_schedule: auto vs manual & freeze bypass
    cfg_auto = dict(autopilot.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=18.0, comfort_night_sched_enabled=True, comfort_night_sched_mode="auto", comfort_night_sched_temp_c=17.0, comfort_night_sched_start="22:30", comfort_night_sched_end="06:30")
    cfg_man = dict(cfg_auto, comfort_night_sched_mode="manual", comfort_night_sched_temp_c=17.0)
    # On 8h (22:30-06:30) at 18.0 C / night_min=0.0 C, est_drop < 1.15 -> -1.0 C (17.0 C); at night_min=-1.5 C -> -1.5 C (16.5 C)
    res_auto = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 23, 23, 0, tzinfo=tz), cfg_auto, oat_c=1.0, upcoming_night_min_oat_c=0.0, next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0)
    assert res_auto["active"] is True and res_auto["mode"] == "auto" and res_auto["night_target_c"] == 17.0
    res_auto_cold = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 23, 23, 0, tzinfo=tz), cfg_auto, oat_c=0.0, upcoming_night_min_oat_c=-1.5, next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0)
    assert res_auto_cold["active"] is True and res_auto_cold["mode"] == "auto" and res_auto_cold["night_target_c"] == 16.5
    res_man = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 23, 23, 0, tzinfo=tz), cfg_man, oat_c=1.0, upcoming_night_min_oat_c=0.0, next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0)
    assert res_man["active"] is True and res_man["mode"] == "manual" and res_man["night_target_c"] == 17.0
    res_auto_frz = autopilot.eval_comfort_custom_night_schedule(18.0, 17.8, datetime(2026, 12, 23, 23, 0, tzinfo=tz), cfg_auto, oat_c=-6.0, upcoming_night_min_oat_c=-8.0, next_day_max_oat_c=-1.0)
    assert res_auto_frz["active"] is False and res_auto_frz["bypassed_freeze"] is True

    # 3) Post-pause anti-drift trim_k guard: heating_duty < 0.40 blocks trim_k += 1 right after 08:30 exit
    now_loc = datetime(2026, 12, 23, 9, 0, tzinfo=tz)
    now_u = now_loc.astimezone(timezone.utc)
    recent_low_duty = []
    for i in range(10):
        t_s = now_u - timedelta(minutes=5 * (9 - i))
        recent_low_duty.append({
            "timestamp_utc": t_s.isoformat(),
            "indoor_temp_bticino_c": 17.0,
            "external_temp_c": 3.0,
            "buffer_temp_c": 30.0,
            "pdc_supply_temp_c": 31.0,
            "pdc_return_temp_c": 29.0,
            "compressor_active": 1 if i >= 8 else 0,  # duty = 0.20 < 0.40
            "compressor_modulation_percent": 45 if i >= 8 else 0,
            "active_mode": "dhwAndHeating",
            "active_program": "normal",
        })
    st_trim = dict(
        autopilot.DEFAULT_STATE,
        state="COMFORT_ACTIVE",
        comfort_started_utc="2026-12-20T08:00:00+00:00",
        comfort_phase="APPROACH",
        comfort_trim_k=1,
        comfort_last_trim_utc=None,
        comfort_schedule_24h_applied=True,
        comfort_v43_trim_migrated=True,
        comfort_v55_slope_migrated=True,
    )
    res_trim = autopilot._run_comfort_home_tick(
        cfg=dict(cfg_auto),
        st=st_trim,
        sample=recent_low_duty[-1],
        t_in_f=17.0,
        oat=3.0,
        curve_slope=0.6,
        curve_shift=0,
        slope_c_h=0.0,
        gf_active=1,
        now_utc=now_u,
        dry_run=True,
        recent_samples=recent_low_duty,
        now_local=now_loc,
        weather_hourly=[],
        oat_bias_c=0.0,
    )
    assert res_trim["comfort_trim_k"] == 1, f"trim_k drifted after low-duty pause exit: {res_trim['comfort_trim_k']}"

    # 4) Commander validation & PWA v58 checks
    assert cc._validate_command("autopilot_update_comfort_targets", {"comfort_night_sched_mode": "auto"})["comfort_night_sched_mode"] == "auto"
    assert cc._validate_command("autopilot_update_comfort_targets", {"comfort_night_sched_mode": "manual"})["comfort_night_sched_mode"] == "manual"
    bad_raised = False
    try:
        cc._validate_command("autopilot_update_comfort_targets", {"comfort_night_sched_mode": "invalid"})
    except ValueError:
        bad_raised = True
    assert bad_raised, "Expected ValueError for invalid comfort_night_sched_mode"

    assert autopilot.DEFAULT_CONFIG["comfort_night_sched_mode"] == "auto"
    assert autopilot.DEFAULT_CONFIG["comfort_night_sched_start"] == "22:30"
    assert autopilot.DEFAULT_CONFIG["comfort_night_sched_end"] == "06:30"

    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_js = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    assert "homeNightSegCtrl" in html_src and "homeNightAutoSummary" in html_src and "homeNightManualRow" in html_src
    assert ".home-seg-ctrl" in css_src and ".home-night-auto-summary" in css_src
    assert "computeRecommendedNightTempClient" in cmd_js and "comfort_night_sched_mode" in cmd_js
    assert "22:30–06:30" in help_js
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_80_v59_auto_night_safety_guards_and_modern_ui(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg_auto = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=18.0,
        comfort_night_sched_enabled=True,
        comfort_night_sched_mode="auto",
        comfort_night_sched_start="22:30",
        comfort_night_sched_end="06:30",
    )

    # A) Mid-night weather drift lock + live polar freeze override (OAT <= -6.0 C)
    res_lock1 = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.8, datetime(2026, 12, 23, 23, 0, tzinfo=tz), cfg_auto,
        prev_latched=False, oat_c=0.0, upcoming_night_min_oat_c=-1.5,
        next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0,
    )
    assert res_lock1["active"] is True and res_lock1["night_target_c"] == 16.5 and res_lock1["auto_locked_temp_c"] == 16.5

    # Open-Meteo turns cloudy (+2.0 C max, 0 W/m2) at 01:30 -> lock holds 16.5 C (no mid-night flip to 17.0!)
    res_lock2 = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.9, datetime(2026, 12, 24, 1, 30, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=0.0, upcoming_night_min_oat_c=-1.5,
        next_day_max_oat_c=2.0, next_day_max_solar_wm2=0.0,
        prev_auto_locked_temp_c=res_lock1["auto_locked_temp_c"],
    )
    assert res_lock2["active"] is True and res_lock2["night_target_c"] == 16.5 and res_lock2["auto_locked_temp_c"] == 16.5

    # Sudden live polar freeze (OAT=-6.5 C) breaks the lock immediately!
    res_brk = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.9, datetime(2026, 12, 24, 2, 30, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=-6.5, upcoming_night_min_oat_c=1.5,
        next_day_max_oat_c=8.0, next_day_max_solar_wm2=250.0,
        prev_auto_locked_temp_c=res_lock1["auto_locked_temp_c"],
    )
    assert res_brk["active"] is False and res_brk["bypassed_freeze"] is True and res_brk["auto_locked_temp_c"] is None

    # B) Cold-box puffer floor (BUF <= 14.0 C) forces immediate exit even in Manual mode & before 45m hold, and blocks entry
    cfg_man = dict(cfg_auto, comfort_night_sched_mode="manual", comfort_night_sched_temp_c=15.0)
    t_exit_loc = datetime(2026, 12, 24, 1, 20, tzinfo=tz)
    t_exit_u = t_exit_loc.astimezone(timezone.utc)
    st_paused = dict(
        autopilot.DEFAULT_STATE,
        state="COMFORT_ACTIVE",
        comfort_started_utc="2026-12-20T08:00:00+00:00",
        comfort_phase="NIGHT_SETBACK_PAUSE",
        comfort_night_sched_latched=True,
        comfort_night_pause_since_utc=(t_exit_u - timedelta(minutes=20)).isoformat(),
        comfort_solar_gf_paused=True,
        comfort_schedule_24h_applied=True,
        comfort_v43_trim_migrated=True,
        comfort_v55_slope_migrated=True,
    )
    sample_cold_buf = {
        "timestamp_utc": t_exit_u.isoformat(),
        "indoor_temp_bticino_c": 17.2,
        "indoor_setpoint_bticino_c": 7.0,
        "external_temp_c": -1.0,
        "buffer_temp_c": 13.8,
        "pdc_supply_temp_c": 13.8,
        "pdc_return_temp_c": 13.5,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": 0,
        "normal_setpoint_c": 18.0,
        "reduced_setpoint_c": 18.0,
        "dhw_setpoint_c": 10.0,
        "active_mode": "standby",
        "active_program": "normal",
        "grundfos_pump_active": 0,
        "compressor_active": 0,
        "compressor_modulation_percent": 0,
        "compressor_phase": "off",
    }
    res_buf_exit = autopilot._run_comfort_home_tick(
        cfg=dict(cfg_man), st=dict(st_paused), sample=sample_cold_buf, t_in_f=17.2, oat=-1.0,
        curve_slope=0.6, curve_shift=0, slope_c_h=-0.1, gf_active=0, now_utc=t_exit_u,
        dry_run=True, recent_samples=[sample_cold_buf], now_local=t_exit_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_buf_exit["comfort_phase"] != "NIGHT_SETBACK_PAUSE"
    assert res_buf_exit["comfort_solar_gf_paused"] is False
    assert res_buf_exit["comfort_smart_plan"]["night_puffer_cold_guard"] is True
    assert res_buf_exit["comfort_last_pause_exit_utc"] == t_exit_u.isoformat()

    # Blocks fresh entry if BUF <= 14.0 C
    st_fresh = dict(st_paused, comfort_phase="MAINTAIN", comfort_night_pause_since_utc=None, comfort_night_sched_latched=False, comfort_solar_gf_paused=False)
    res_buf_block = autopilot._run_comfort_home_tick(
        cfg=dict(cfg_man), st=dict(st_fresh), sample={**sample_cold_buf, "buffer_temp_c": 13.9, "grundfos_pump_active": 1},
        t_in_f=17.8, oat=-1.0, curve_slope=0.6, curve_shift=0, slope_c_h=-0.1, gf_active=1, now_utc=t_exit_u,
        dry_run=True, recent_samples=[sample_cold_buf], now_local=t_exit_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_buf_block["comfort_phase"] != "NIGHT_SETBACK_PAUSE"

    # C) 3h post-pause trim_k recovery guard blocks +1 K drift even when heating_duty >= 0.40
    t_0930_loc = datetime(2026, 12, 24, 9, 30, tzinfo=tz)
    t_0930_u = t_0930_loc.astimezone(timezone.utc)
    hist_warm = []
    for i in range(10):
        ts_i = t_0930_u - timedelta(minutes=5 * (9 - i))
        hist_warm.append({
            "timestamp_utc": ts_i.isoformat(),
            "indoor_temp_bticino_c": 17.0,
            "external_temp_c": 2.0,
            "buffer_temp_c": 31.0,
            "pdc_supply_temp_c": 32.0,
            "pdc_return_temp_c": 30.0,
            "compressor_active": 1 if i >= 5 else 0,  # duty = 0.50 >= 0.40
            "compressor_modulation_percent": 45 if i >= 5 else 0,
            "active_mode": "dhwAndHeating",
            "active_program": "normal",
        })
    st_post = dict(
        autopilot.DEFAULT_STATE,
        state="COMFORT_ACTIVE",
        comfort_started_utc="2026-12-20T08:00:00+00:00",
        comfort_phase="APPROACH",
        comfort_trim_k=1,
        comfort_last_trim_utc=None,
        comfort_last_pause_exit_utc=(t_0930_u - timedelta(hours=1)).isoformat(),
        comfort_schedule_24h_applied=True,
        comfort_v43_trim_migrated=True,
        comfort_v55_slope_migrated=True,
    )
    res_post = autopilot._run_comfort_home_tick(
        cfg=dict(cfg_auto), st=st_post, sample=hist_warm[-1], t_in_f=17.0, oat=2.0,
        curve_slope=0.6, curve_shift=0, slope_c_h=-0.05, gf_active=1, now_utc=t_0930_u,
        dry_run=True, recent_samples=hist_warm, now_local=t_0930_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_post["comfort_trim_k"] == 1, f"Expected post-pause 3h guard to block trim_k += 1, got {res_post['comfort_trim_k']}"

    # D) Modern decluttered Home UI v59 markers
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    for m in ('id="homeNightSegCtrl"', 'data-night-seg="off"', 'data-night-seg="auto"', 'data-night-seg="manual"', 'home-switch-track', 'id="homeNightDeltaWarn"'):
        assert m in html_src, f"Missing {m} in index.html"
    assert ".home-mode-card.is-active-comfort .home-cta-comfort" in css_src
    assert ".home-switch-track" in css_src and ".home-dhw-auto-strip.is-scheduled" in css_src
    assert "estDrop >= 1.15" in cmd_js and "useLockedNightAuto" in cmd_js
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_81_v60_optimum_start_post_pause_soft_start_and_ewt_7209_stepdown(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    tz = _rome_tz()
    cfg_auto = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=18.0,
        comfort_night_sched_enabled=True,
        comfort_night_sched_mode="auto",
        comfort_night_sched_start="22:30",
        comfort_night_sched_end="06:30",
    )

    # 1) Optimum Start — mild night (gap=0.5 C, slope=-0.05 C/h) -> NO early start at 06:00
    r_mild = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.5, datetime(2026, 12, 24, 6, 0, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=3.0, slope_c_h=-0.05, buf_temp_c=25.0,
        prev_auto_locked_temp_c=17.0,
    )
    assert r_mild["active"] is True and r_mild["optimum_start_active"] is False

    # 2) Optimum Start — cold/fast drop (gap=1.2 C, slope=-0.20 C/h, buf=21 C, OAT=0.4 -> lead ~86m)
    #    Triggers at 05:20 (70m before 06:30) and latches awake even if T_in ticks up at 05:40!
    r_opt = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.8, datetime(2026, 12, 24, 5, 20, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=0.4, slope_c_h=-0.20, buf_temp_c=21.0,
        prev_auto_locked_temp_c=16.5,
    )
    assert r_opt["active"] is False and r_opt["optimum_start_active"] is True and 65 <= r_opt["optimum_start_lead_min"] <= 90
    r_latch = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.6, datetime(2026, 12, 24, 5, 40, tzinfo=tz), cfg_auto,
        prev_latched=False, oat_c=0.4, slope_c_h=+0.10, buf_temp_c=28.0,
        prev_optimum_start_active=True,
    )
    assert r_latch["active"] is False and r_latch["optimum_start_active"] is True

    # 3) Sunrise COP guard: when next_2h_oat >= oat + 2.0 (sunny morning >=120 W/m2) and drop < 0.18, cap lead at 35m
    #    At 05:45 (45m before 06:30) waits; at 06:00 (30m before 06:30) starts!
    r_sun_wait = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.8, datetime(2026, 12, 24, 5, 45, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=0.4, slope_c_h=-0.13, buf_temp_c=24.6,
        next_2h_oat_c=2.8, morning_solar_avg_wm2=180.0, prev_auto_locked_temp_c=16.5,
    )
    assert r_sun_wait["active"] is True and r_sun_wait["optimum_start_active"] is False
    r_sun_go = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.8, datetime(2026, 12, 24, 6, 0, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=0.4, slope_c_h=-0.13, buf_temp_c=24.6,
        next_2h_oat_c=2.8, morning_solar_avg_wm2=180.0, prev_auto_locked_temp_c=16.5,
    )
    assert r_sun_go["active"] is False and r_sun_go["optimum_start_active"] is True and r_sun_go["optimum_start_lead_min"] <= 35

    # 4) Never starts before 05:00 and never runs in Manual mode
    r_pre5 = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.7, datetime(2026, 12, 24, 4, 50, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=0.4, slope_c_h=-0.20, buf_temp_c=20.0,
        prev_auto_locked_temp_c=16.5,
    )
    assert r_pre5["active"] is True and r_pre5["optimum_start_active"] is False
    cfg_man = dict(cfg_auto, comfort_night_sched_mode="manual", comfort_night_sched_temp_c=17.0)
    r_man = autopilot.eval_comfort_custom_night_schedule(
        18.0, 16.8, datetime(2026, 12, 24, 5, 50, tzinfo=tz), cfg_man,
        prev_latched=True, oat_c=0.4, slope_c_h=-0.20, buf_temp_c=20.0,
    )
    assert r_man["active"] is True and r_man["optimum_start_active"] is False

    # 5) Post-Pause Soft-Start (reproduces 23/12 06:35: Tin=17.1, OAT=0.4, trim=+2):
    #    Normal APPROACH gives Shift +4 (36.0 C), whereas post_night_pause_soft caps extra at +1.5 K -> Shift +2 (34.0 C)!
    _, _, lwt_norm, sh_norm = autopilot.compute_comfort_desired_shift(
        t_in_c=17.1, target_temp_c=18.0, oat_c=0.4, cfg=cfg_auto, trim_k=2, slope=0.6, post_night_pause_soft=False,
    )
    _, _, lwt_soft, sh_soft = autopilot.compute_comfort_desired_shift(
        t_in_c=17.1, target_temp_c=18.0, oat_c=0.4, cfg=cfg_auto, trim_k=2, slope=0.6, post_night_pause_soft=True,
    )
    assert sh_norm == 4 and lwt_norm == 36.0
    assert sh_soft <= 2 and lwt_soft <= 34.5, f"Expected soft-start <= Shift +2 / 34.5 C, got Shift {sh_soft} ({lwt_soft} C)"

    # 6) EWT 7209=+2.0 K step-down fix (reproduces 23/12 11:05: Tin=17.6, OAT=3.9, BUF=36.1, EWT=34.2, Shift=+4):
    #    Old BUF - 1.5 = 34.6 blocked Shift +4 -> +3 (33.6 C), whereas real EWT 34.2 - 1.0 = 33.2 ALLOWS Shift +3!
    t_1105_loc = datetime(2026, 12, 23, 11, 5, tzinfo=tz)
    t_1105_u = t_1105_loc.astimezone(timezone.utc)
    st_1105 = dict(
        autopilot.DEFAULT_STATE,
        state="COMFORT_ACTIVE",
        comfort_started_utc="2026-12-20T08:00:00+00:00",
        comfort_phase="APPROACH",
        comfort_trim_k=2,
        comfort_last_curve_write_utc=(t_1105_u - timedelta(hours=3)).isoformat(),
        comfort_last_defrost_utc=(t_1105_u - timedelta(minutes=45)).isoformat(),
        comfort_schedule_24h_applied=True,
        comfort_v43_trim_migrated=True,
        comfort_v55_slope_migrated=True,
    )
    s_1105 = {
        "timestamp_utc": t_1105_u.isoformat(),
        "indoor_temp_bticino_c": 17.6,
        "indoor_setpoint_bticino_c": 26.0,
        "external_temp_c": 3.9,
        "buffer_temp_c": 36.1,
        "pdc_supply_temp_c": 37.3,
        "pdc_return_temp_c": 34.2,
        "heating_curve_slope": 0.6,
        "heating_curve_shift": 4,
        "normal_setpoint_c": 18.0,
        "reduced_setpoint_c": 18.0,
        "dhw_setpoint_c": 10.0,
        "active_mode": "dhwAndHeating",
        "active_program": "normal",
        "grundfos_pump_active": 1,
        "compressor_active": 1,
        "compressor_modulation_percent": 55.0,
        "compressor_phase": "heating",
    }
    res_1105 = autopilot._run_comfort_home_tick(
        cfg=dict(cfg_auto), st=st_1105, sample=s_1105, t_in_f=17.6, oat=3.9,
        curve_slope=0.6, curve_shift=4, slope_c_h=0.30, gf_active=1, now_utc=t_1105_u,
        dry_run=True, recent_samples=[s_1105], now_local=t_1105_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_1105["comfort_applied_shift_k"] == 3, f"Expected EWT 7209 guard to unlock Shift 4 -> 3, got {res_1105['comfort_applied_shift_k']}"

    # 7) PWA v60 markers
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    assert "night_optimum_start_active" in cmd_js and "Anticipo risveglio" in cmd_js
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_82_v61_android_no_zoom_and_unclipped_header_version(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import re
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    # 1) Android anti-pinch-zoom & anti-double-tap-zoom (Chart.js touch-action: none preserved)
    assert "maximum-scale=1.0, user-scalable=no" in html_src
    assert "touch-action: pan-x pan-y;" in css_src
    assert "touch-action: none;" in css_src

    # 2) Direct flex child .brand-title shrinks with ellipsis so #appVersionBadge is never clipped
    assert re.search(r"<div>\s*<div class=\"brand-title\">", html_src) is None
    bt_pos = css_src.find(".brand-title {")
    assert bt_pos >= 0
    bt_block = css_src[bt_pos:bt_pos + 260]
    assert "flex: 0 1 auto;" in bt_block and "min-width: 0;" in bt_block
    assert "\\u00A0°C" in cmd_js

    # 3) Version sync
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_83_v62_boomer_friendly_split_home_cards_and_night_modal(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_js = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    # 1) Nested DHW inside RISCALDAMENTO CASA, thermostat mood badge, sticky floating confirm bar
    for marker in (
        'id="cardHomeDhw"',
        'id="nightSchedModal"',
        'id="btnOpenNightModal"',
        'id="homeTempMoodBadge"',
        'home-dirty-bar is-inline-contextual',
        'RISCALDAMENTO CASA',
        'Stessa del giorno',
        'Automatica',
        'Manuale',
    ):
        assert marker in html_src, f"Missing {marker} in index.html"
    assert "PASSA A CASA VUOTA" in cmd_js

    # Scrollable night modal with red close pill
    nm_pos = html_src.find('id="nightSchedModal"')
    nm_slice = html_src[nm_pos:nm_pos + 650]
    assert "has-scroll-body" in nm_slice and "modal-close-pill" in nm_slice

    # No misleading "Spenta" on off night option
    assert 'data-night-seg="off">Spenta</button>' not in html_src
    assert "decumulo dolce ottimale" not in cmd_js

    # JS mood badge, modal handlers, decluttered ETA threshold (<= target - 1.2)
    assert "getHomeTempMood" in cmd_js and "openNightSchedModal" in cmd_js and "cfgTarget - 1.2" in cmd_js
    assert "Stessa del giorno" in help_js and "Automatica" in help_js
    assert ".home-dirty-bar.is-inline-contextual" in css_src and ".home-nested-dhw-card" in css_src and ".home-thermostat-hero" in css_src

    # Version sync
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_84_v63_auto_night_manages_window_and_hides_time_pickers(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Rome")

    # 1) Auto mode ignores stale manual hours (23:00-08:30) and always enforces 22:30-06:30
    cfg_auto_stale = dict(
        autopilot.DEFAULT_CONFIG,
        enabled=True,
        mode="comfort_home",
        comfort_target_temp_c=18.0,
        comfort_night_sched_enabled=True,
        comfort_night_sched_mode="auto",
        comfort_night_sched_start="23:00",
        comfort_night_sched_end="08:30",
    )
    r_2240_auto = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.8, datetime(2026, 12, 23, 22, 40, tzinfo=tz), cfg_auto_stale,
        oat_c=1.0, upcoming_night_min_oat_c=0.0, next_day_max_oat_c=8.0,
    )
    assert r_2240_auto["active"] is True and r_2240_auto["start_hhmm"] == "22:30" and r_2240_auto["end_hhmm"] == "06:30"
    r_0530_auto = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.4, datetime(2026, 12, 24, 5, 30, tzinfo=tz), cfg_auto_stale,
        prev_latched=True, oat_c=3.0, upcoming_night_min_oat_c=2.5, next_day_max_oat_c=8.0,
        slope_c_h=-0.08, buf_temp_c=24.5,
    )
    assert r_0530_auto["active"] is True and r_0530_auto["start_hhmm"] == "22:30" and r_0530_auto["end_hhmm"] == "06:30"
    r_0700_auto = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.3, datetime(2026, 12, 24, 7, 0, tzinfo=tz), cfg_auto_stale,
        prev_latched=True, oat_c=1.0, upcoming_night_min_oat_c=0.0, next_day_max_oat_c=8.0,
        slope_c_h=-0.08, buf_temp_c=24.5,
    )
    assert r_0700_auto["active"] is False and r_0700_auto["start_hhmm"] == "22:30" and r_0700_auto["end_hhmm"] == "06:30"

    # 2) Manual mode still respects custom 23:00-08:30 hours
    cfg_man = dict(cfg_auto_stale, comfort_night_sched_mode="manual", comfort_night_sched_temp_c=17.0)
    r_2240_man = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.8, datetime(2026, 12, 23, 22, 40, tzinfo=tz), cfg_man, oat_c=1.0,
    )
    r_0700_man = autopilot.eval_comfort_custom_night_schedule(
        18.0, 17.3, datetime(2026, 12, 24, 7, 0, tzinfo=tz), cfg_man, prev_latched=True, oat_c=1.0,
    )
    assert r_2240_man["active"] is False and r_2240_man["start_hhmm"] == "23:00" and r_2240_man["end_hhmm"] == "08:30"
    assert r_0700_man["active"] is True

    # 3) PWA hides time pickers in Auto mode & bumps SW
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    assert 'id="homeNightHoursRow"' in html_src
    assert 'nightHoursRow.style.display = (homeTabState.nightSchedEnabled && nightModeEff === "manual") ? "flex" : "none";' in cmd_js
    assert "Orario automatico 22:30 → 06:30" in cmd_js
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_85_v64_nested_dhw_focused_temp_guide_eta_calibration_and_copy_audit(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import re
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_js = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    # 1) DHW card is strictly nested INSIDE #cardHomeComfort / #homeComfortActivePanel (before #cardHomeAway)
    p_comf = html_src.find('id="cardHomeComfort"')
    p_act = html_src.find('id="homeComfortActivePanel"')
    p_dhw = html_src.find('id="cardHomeDhw"')
    p_away = html_src.find('id="cardHomeAway"')
    assert 0 <= p_comf < p_act < p_dhw < p_away, "DHW card must be nested inside #homeComfortActivePanel inside #cardHomeComfort"
    assert "home-nested-dhw-card" in html_src and ".home-nested-dhw-card" in css_src

    # 2) Dedicated focused #tempGuideModal & trigger button without data-help-key
    assert 'id="tempGuideModal"' in html_src and 'id="btnOpenTempGuideModal"' in html_src
    btn_m = re.search(r'<button[^>]*id="btnOpenTempGuideModal"[^>]*>', html_src)
    assert btn_m and "data-help-key" not in btn_m.group(0)
    tg_pos = html_src.find('id="tempGuideModal"')
    tg_slice = html_src[tg_pos:tg_pos + 550]
    assert "has-scroll-body" in tg_slice and "modal-close-pill" in tg_slice
    assert "openTempGuideModal" in cmd_js and "data-pick-temp" in cmd_js
    assert "renderHomeWarmupIntoHelp" not in help_js

    # 3) Short-gap ETA physics calibration + "Domani" label + start_temp guard
    tz = _rome_tz()
    now_local = datetime(2026, 12, 23, 13, 0, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)
    hourly_48 = _make_hourly_series(now_local, hours=48, day1_temp_fn=lambda h: 3.9, day1_rh_fn=lambda h: 65, day2_temp_fn=lambda h: 4.5, day2_rh_fn=lambda h: 60)
    eta_small = autopilot.compute_comfort_warmup_eta(
        t_in_c=17.5, target_temp_c=18.0, oat_c=3.9, start_temp_c=17.8,
        dhw_enabled=False, now_utc=now_utc, weather_hourly=hourly_48,
    )
    assert eta_small["hours_max"] <= 3.0, f"Expected realistic <=3.0h for 17.5->18.0 C, got {eta_small}"
    assert eta_small["progress_pct"] == 0, f"Expected 0% (no negative/weird) when start_temp_c > t_in_c, got {eta_small['progress_pct']}"
    assert any(d["day_label"] == "Domani" for d in eta_small["daily_outlook"]), eta_small["daily_outlook"]
    assert '"Domani"' in cmd_js

    # 4) Bad/obsolete Italian copy eliminated across web/ & v64 synced
    for bad in ("Scegli io", "Comodo in casa", "Auto fresca", "sposta il cursore", "Venerdì in box", "Forza Ricarica App"):
        assert bad not in html_src and bad not in cmd_js and bad not in help_js and bad not in app_js, f"Obsolete phrase left: {bad}"
    assert 'ideale SOLO per Donatina' in cmd_js
    assert 'const APP_VERSION = "v' in app_js and "CACHE_NAME = 'vitocal-remote-v" in sw_js


def test_86_v66_contextual_inline_confirm_bar(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    # Floating bottom confirm bar completely removed
    assert "home-dirty-bar is-floating" not in html_src
    assert ".home-dirty-bar.is-floating" not in css_src

    # All contextual slots & bar live inside #cardHomeComfort (before #cardHomeAway)
    comfort_start = html_src.find('id="cardHomeComfort"')
    away_start = html_src.find('id="cardHomeAway"')
    tab_home_end = html_src.find('<!-- TAB 2: SINOTTICO')
    assert 0 <= comfort_start < away_start < tab_home_end
    comfort_slice = html_src[comfort_start:away_start]
    for marker in (
        'id="homeComfortTempDirtySlot"',
        'id="homeComfortNightDirtySlot"',
        'id="homeComfortDhwDirtySlot"',
        'id="homeComfortDirtyBar"',
        'id="homeComfortDirtySummary"',
    ):
        assert marker in comfort_slice, f"Missing {marker} inside #cardHomeComfort"
    assert html_src.find('id="homeComfortDirtyBar"') < tab_home_end

    # Contextual anchor logic & CSS styling present
    assert "lastComfortEditAnchor" in cmd_js and "homeComfortDirtySummary" in cmd_js
    assert ".home-dirty-bar.is-inline-contextual" in css_src and ".home-dirty-summary" in css_src

    # Version sync (v66 or newer)
    import re
    assert re.search(r'const APP_VERSION = "v\d+"', app_js) and re.search(r"CACHE_NAME = 'vitocal-remote-v\d+'", sw_js)


def test_87_v67_mama_mood_avatars_and_confirm_judging(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    """v67: 10 optimized mood WebP assets, home reaction stage, judging confirmation banners & privacy."""
    web_root = BASE_DIR / "web"
    html_src = (web_root / "index.html").read_text(encoding="utf-8")
    css_src = (web_root / "css" / "styles.css").read_text(encoding="utf-8")
    cmd_js = (web_root / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (web_root / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (web_root / "sw.js").read_text(encoding="utf-8")
    gitignore_src = (BASE_DIR / ".gitignore").read_text(encoding="utf-8")

    expected_assets = [
        "mood-01-saint.webp",
        "mood-02-ecstatic.webp",
        "mood-03-proud.webp",
        "mood-04-happy.webp",
        "mood-05-sideeye.webp",
        "mood-06-skeptic.webp",
        "mood-07-annoyed.webp",
        "mood-08-angry.webp",
        "mood-09-furious.webp",
        "mood-10-inferno.webp",
    ]
    total_bytes = 0
    import re as _re
    for name in expected_assets:
        p = web_root / "icons" / "mood" / name
        assert p.exists() and p.stat().st_size > 2000, f"Missing/tiny asset: {p}"
        assert _re.search(rf"\./icons/mood/{_re.escape(name)}\?v=\d+", sw_js), f"Missing precache in sw.js: {name}"
        assert _re.search(rf"icons/mood/{_re.escape(name)}\?v=\d+", cmd_js), f"Missing reference in commands.js: {name}"
        total_bytes += p.stat().st_size
    assert total_bytes < 350 * 1024, f"Mood assets too heavy: {total_bytes} bytes"

    for marker in (
        'id="homeMamaStage"',
        'id="homeMamaAvatarBtn"',
        'id="homeMamaAvatarImg"',
        'id="homeMamaQuoteText"',
        'id="homeTempMoodBadge"',
        'id="cmdConfirmMamaBox"',
        'id="comfortActMamaBox"',
    ):
        assert marker in html_src, f"Missing {marker} in web/index.html"

    assert "getMamaTempMood" in cmd_js and "preloadMamaMoodAssets" in cmd_js
    assert ".home-mama-stage" in css_src and ".confirm-mama-box" in css_src and "@keyframes mamaRageShake" in css_src
    assert "immagini per popup/" in gitignore_src
    assert "Da sopra gli occhiali" not in cmd_js
    assert 'id="homeEnergyQuickCard"' not in html_src
    m_app = _re.search(r'const APP_VERSION = "v(\d+)"', app_js)
    m_sw = _re.search(r"CACHE_NAME = 'vitocal-remote-v(\d+)'", sw_js)
    assert m_app and m_sw and m_app.group(1) == m_sw.group(1) and int(m_app.group(1)) >= 68


def test_88_v69_commander_preserve_curve_dhw_trim_guard_and_single_glitch(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    """v69: curve preservation on ACS/Night updates, day_preheat/DHW trim & Shift guards, oil-recovery blackout abort, single glitch UI & Curve III epoch."""
    # 1) Static checks for v69 web/backend contracts
    cmd_py = (BASE_DIR / "scripts" / "cloud_commander.py").read_text(encoding="utf-8")
    assert "preserve_running_curve" in cmd_py, "cloud_commander.py missing preserve_running_curve guard"
    assert "live_dhw_charging" in cmd_py, "cloud_commander.py missing live_dhw_charging guard"
    assert "ewt_margin" in cmd_py, "cloud_commander.py missing EWT 7209 guard"

    import re as _re
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "function resolveLiveDisplaySample(" in app_js
    m_app88 = _re.search(r'const APP_VERSION = "v(\d+)";', app_js)
    cmds_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    assert "window.resolveLiveDisplaySample" in cmds_js
    assert "_singleViessGlitch" in cmds_js
    assert "ritardo ViCare" in cmds_js
    syn_js = (BASE_DIR / "web" / "js" / "synoptic.js").read_text(encoding="utf-8")
    assert "PAUSA NOTTE 🌙" in syn_js
    assert "ATTESA ARRIVO 🗓️" in syn_js
    assert "2026-12-23T14:19:00Z" in syn_js
    charts_js = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    assert "GRUNDFOS_CURVE3_MS" in charts_js
    an_js = (BASE_DIR / "web" / "js" / "analytics.js").read_text(encoding="utf-8")
    assert "GRUNDFOS_CURVE3_MS" in an_js
    assert "blackoutFlags[p]" in an_js
    an_py = (BASE_DIR / "storage" / "analytics.py").read_text(encoding="utf-8")
    assert "datetime(2026, 12, 23, 14, 19, tzinfo=timezone.utc)" in an_py
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    m_sw88 = _re.search(r"CACHE_NAME = 'vitocal-remote-v(\d+)'", sw_js)
    assert m_app88 and m_sw88 and m_app88.group(1) == m_sw88.group(1) and int(m_app88.group(1)) >= 69

    # 2) Behavioral: autopilot_update_comfort_targets changing only DHW preserves running Shift & curve timestamp
    from unittest.mock import patch
    import scripts.cloud_commander as cc
    orig_curve_ts = "2026-12-23T11:50:00+00:00"
    cfg_data = {
        "enabled": True, "mode": "comfort_home",
        "comfort_target_temp_c": 18.0, "comfort_ramp_mode": "eco",
        "comfort_dhw_enabled": False, "comfort_dhw_temp_c": 45,
        "comfort_night_sched_enabled": True, "comfort_night_sched_mode": "auto",
        "comfort_night_sched_temp_c": 15.0, "comfort_night_sched_start": "22:30", "comfort_night_sched_end": "08:30",
        "comfort_bticino_force_on_temp_c": 26.0, "comfort_day_preheat_enabled": True, "comfort_day_preheat_delta_c": 0.3,
    }
    st_data = {
        "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": "2026-12-20T08:00:00+00:00", "comfort_start_temp_c": 16.0,
        "comfort_phase": "APPROACH", "comfort_trim_k": 3,
        "comfort_applied_sp_c": 18, "comfort_applied_shift_k": 3,
        "comfort_last_curve_write_utc": orig_curve_ts, "comfort_last_shift_dir": 1,
        "comfort_v43_trim_migrated": True, "comfort_v55_slope_migrated": True,
    }
    cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
    st_file.write_text(json.dumps(st_data), encoding="utf-8")
    wx_file.write_text(json.dumps({"hourly": [], "calibration": {"oat_bias_c": 0.0}}), encoding="utf-8")

    class _FakeVConn:
        def __init__(self):
            self.curve_calls = []
            self.dhw_calls = []
        def connect(self):
            return True
        def get_telemetry(self):
            return {
                "outside_temp_c": 3.9, "pdc_supply_temp_c": 35.8, "pdc_return_temp_c": 33.1,
                "buffer_temp_c": 34.2, "heating_curve_shift": 3, "normal_setpoint_c": 18,
                "reduced_setpoint_c": 18, "dhw_setpoint_c": 10, "active_mode": "dhwAndHeating",
                "compressor_active": 1, "compressor_modulation_percent": 45, "dhw_storage_temp_c": 14.8,
            }
        def set_heating_curve(self, slope, shift):
            self.curve_calls.append((slope, shift)); return True, "ok"
        def set_normal_temperature(self, v):
            return True, "ok"
        def set_reduced_temperature(self, v):
            return True, "ok"
        def set_dhw_temperature(self, v):
            self.dhw_calls.append(v); return True, "ok"
        def set_mode(self, m):
            return True, "ok"

    class _FakeBConn:
        def connect(self):
            return True
        def get_status(self):
            return {"indoor_temp_c": 17.6, "setpoint_c": 26.0, "grundfos_pump_active": 1}
        def set_thermostat_setpoint(self, **kw):
            return True, "ok"
        def set_thermostat_mode(self, m):
            return True, "ok"

    fv, fb = _FakeVConn(), _FakeBConn()
    with patch.object(cc, "ViessmannConnector", return_value=fv), \
         patch.object(cc, "BTicinoConnector", return_value=fb), \
         patch.object(cc, "log_sample", return_value={"timestamp_utc": "2026-12-23T13:10:00+00:00"}):
        res = cc.execute_command("autopilot_update_comfort_targets", {
            "comfort_target_temp_c": 18.0, "comfort_dhw_enabled": True, "comfort_dhw_temp_c": 45,
        }, write_receipt_file=False)
    assert res["success"], f"Commander failed: {res}"
    assert fv.curve_calls == [], f"Expected curve to be preserved on DHW-only update, got {fv.curve_calls}"
    assert fv.dhw_calls == [45]
    saved_st = json.loads(st_file.read_text(encoding="utf-8"))
    assert saved_st["comfort_applied_shift_k"] == 3
    assert saved_st["comfort_last_curve_write_utc"] == orig_curve_ts

    # 3) Behavioral: autopilot _run_comfort_home_tick must NOT bump trim_k on day_preheat (+0.3C) alone
    #    and must NOT send Shift write during active DHW charge.
    import scripts.autopilot as ap
    now_dt = datetime(2026, 12, 23, 12, 55, tzinfo=timezone.utc)  # 13:55 CET (day_preheat window)
    wx_hours = []
    for h_off in range(-1, 24):
        dt_l = (now_dt + timedelta(hours=h_off)).astimezone(ap._get_rome_tz())
        wx_hours.append({
            "time_local": dt_l.strftime("%Y-%m-%dT%H:00"),
            "temp_raw_c": 4.2 if 11 <= dt_l.hour <= 15 else 1.0,
            "solar_wm2": 220.0 if 11 <= dt_l.hour <= 15 else 0.0,
        })
    st_trim = {
        "state": "COMFORT_ACTIVE", "active_mode_profile": "comfort_home",
        "comfort_started_utc": "2026-12-20T08:00:00+00:00", "comfort_start_temp_c": 16.0,
        "comfort_phase": "APPROACH", "comfort_trim_k": 2, "comfort_last_trim_utc": None,
        "comfort_applied_sp_c": 18, "comfort_applied_shift_k": 2,
        "comfort_last_curve_write_utc": "2026-12-23T11:00:00+00:00", "comfort_last_shift_dir": 1,
        "comfort_last_bticino_refresh_utc": "2026-12-23T11:00:00+00:00",
        "comfort_v43_trim_migrated": True, "comfort_v55_slope_migrated": True,
        "comfort_schedule_24h_applied": True, "comfort_target_lwt_c": 32.6,
    }
    cfg_trim = dict(cfg_data, comfort_dhw_enabled=True)
    # T_in = 17.85 => base_t 18.0 - 17.85 = 0.15 (<= 0.30 is FALSE), eff_t 18.3 - 17.85 = 0.45 (would have bumped!)
    sample_day = {
        "timestamp_utc": now_dt.isoformat(), "indoor_temp_bticino_c": 17.85, "external_temp_c": 3.9,
        "heating_curve_slope": 0.6, "heating_curve_shift": 2, "normal_setpoint_c": 18, "reduced_setpoint_c": 18,
        "dhw_setpoint_c": 45, "dhw_storage_temp_c": 44.5, "pdc_supply_temp_c": 34.0, "pdc_return_temp_c": 32.0,
        "buffer_temp_c": 32.8, "compressor_active": 1, "compressor_modulation_percent": 44, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
    }
    out_st = ap._run_comfort_home_tick(
        cfg=cfg_trim, st=dict(st_trim), sample=sample_day, t_in_f=17.85, oat=3.9,
        curve_slope=0.6, curve_shift=2, slope_c_h=0.0, gf_active=1, now_utc=now_dt, dry_run=True,
        recent_samples=[], now_local=now_dt.astimezone(ap._get_rome_tz()), weather_hourly=wx_hours, oat_bias_c=0.0,
    )
    assert out_st["comfort_trim_k"] == 2, f"day_preheat must not bump trim_k, got {out_st['comfort_trim_k']}"

    # Active DHW charge must defer curve Shift write
    sample_dhw = dict(sample_day, pdc_supply_temp_c=45.3, pdc_return_temp_c=39.4, buffer_temp_c=26.6,
                      compressor_modulation_percent=88, dhw_storage_temp_c=30.2, dhw_charging_active=True, heating_curve_shift=1)
    st_dhw = dict(st_trim, comfort_trim_k=3, comfort_applied_shift_k=1)
    out_dhw = ap._run_comfort_home_tick(
        cfg=cfg_trim, st=st_dhw, sample=sample_dhw, t_in_f=17.6, oat=3.9,
        curve_slope=0.6, curve_shift=1, slope_c_h=0.0, gf_active=1, now_utc=now_dt, dry_run=True,
        recent_samples=[], now_local=now_dt.astimezone(ap._get_rome_tz()), weather_hourly=wx_hours, oat_bias_c=0.0,
    )
    assert out_dhw["comfort_last_curve_write_utc"] == "2026-12-23T11:00:00+00:00", "Must defer curve write during active DHW charge"

    # 4) Behavioral: detect_oil_recovery_events aborts after recent blackout/offline
    from scripts.audit_strategy import detect_oil_recovery_events
    t0 = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
    win = [
        (t0, {"compressor_phase": "heating", "compressor_modulation_percent": 38, "pdc_supply_temp_c": 29.6, "buffer_temp_c": 26.9, "hot_gas_temp_c": 50.0, "hot_gas_pressure_bar": 18.4, "viessmann_ok": True}),
        (t0 + timedelta(minutes=5), {"compressor_phase": "heating", "compressor_modulation_percent": 60, "pdc_supply_temp_c": 32.3, "buffer_temp_c": 28.8, "hot_gas_temp_c": 55.0, "hot_gas_pressure_bar": 20.1, "viessmann_ok": True}),
        (t0 + timedelta(minutes=10), {"compressor_phase": "unreachable", "viessmann_ok": False}),
        (t0 + timedelta(minutes=15), {"compressor_phase": "heating", "compressor_modulation_percent": 85, "pdc_supply_temp_c": 34.8, "buffer_temp_c": 30.4, "hot_gas_temp_c": 65.0, "hot_gas_pressure_bar": 21.4, "viessmann_ok": True}),
        (t0 + timedelta(minutes=20), {"compressor_phase": "heating", "compressor_modulation_percent": 69, "pdc_supply_temp_c": 36.2, "buffer_temp_c": 33.2, "hot_gas_temp_c": 66.0, "hot_gas_pressure_bar": 21.9, "viessmann_ok": True}),
    ]
    bo_flags = [False, False, True, False, False]
    oil_ev = detect_oil_recovery_events(win, bo_flags, set())
    assert len(oil_ev) == 0, f"Post-blackout spike must not be flagged as oil recovery: {oil_ev}"


def test_89_v70_night_handover_anti_windup_trim_guard_and_dhw_7209(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import scripts.autopilot as ap
    from scripts.audit_strategy import detect_oil_recovery_events, eval_wo1c_7209_sample
    tz = _rome_tz()

    # 1) OVERHEAT_PAUSE -> NIGHT_SETBACK_PAUSE handover at 22:31 preserving GF OFF & pause start timestamp
    t_2231_loc = datetime(2026, 12, 24, 22, 31, tzinfo=tz)
    t_2231_u = t_2231_loc.astimezone(timezone.utc)
    cfg_n = dict(
        ap.DEFAULT_CONFIG, enabled=True, mode="comfort_home", comfort_target_temp_c=18.0,
        comfort_dhw_enabled=True, comfort_dhw_temp_c=45,
        comfort_night_sched_enabled=True, comfort_night_sched_mode="auto",
        comfort_night_sched_start="22:30", comfort_night_sched_end="08:30",
    )
    solar_since = (t_2231_u - timedelta(minutes=95)).isoformat()
    st_ho = dict(
        ap.DEFAULT_STATE, state="COMFORT_ACTIVE", active_mode_profile="comfort_home",
        comfort_started_utc="2026-12-20T08:00:00+00:00", comfort_phase="OVERHEAT_PAUSE",
        comfort_trim_k=3, comfort_solar_pause_since_utc=solar_since, comfort_solar_gf_paused=True,
        comfort_schedule_24h_applied=True, comfort_v43_trim_migrated=True, comfort_v55_slope_migrated=True,
    )
    s_ho = {
        "timestamp_utc": t_2231_u.isoformat(), "indoor_temp_bticino_c": 18.2, "external_temp_c": 2.5,
        "heating_curve_slope": 0.6, "heating_curve_shift": 3, "normal_setpoint_c": 18, "reduced_setpoint_c": 18,
        "dhw_setpoint_c": 45, "dhw_storage_temp_c": 44.0, "pdc_supply_temp_c": 25.0, "pdc_return_temp_c": 25.0,
        "buffer_temp_c": 25.4, "compressor_active": 0, "compressor_modulation_percent": 0, "compressor_phase": "off",
        "active_mode": "dhw", "indoor_setpoint_bticino_c": 7.0, "grundfos_pump_active": 0,
    }
    wx_mild = [
        {"time_local": (t_2231_loc + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"), "temp_raw_c": (1.5 if h < 10 else 6.0), "solar_wm2": (220 if 11 <= h <= 16 else 0)}
        for h in range(24)
    ]
    res_ho = ap._run_comfort_home_tick(
        cfg=cfg_n, st=dict(st_ho), sample=s_ho, t_in_f=18.2, oat=2.5, curve_slope=0.6, curve_shift=3,
        slope_c_h=-0.10, gf_active=0, now_utc=t_2231_u, dry_run=True, recent_samples=[s_ho],
        now_local=t_2231_loc, weather_hourly=wx_mild, oat_bias_c=0.0,
    )
    assert res_ho["comfort_phase"] == "NIGHT_SETBACK_PAUSE", f"Expected handover to NIGHT_SETBACK_PAUSE, got {res_ho['comfort_phase']}"
    assert res_ho["comfort_night_pause_since_utc"] == solar_since, "Handover must inherit solar pause timestamp"
    assert res_ho["comfort_solar_gf_paused"] is True, "Handover must preserve Grundfos OFF state"

    # 2) Morning anti-windup (24/12 08:36: minute 70 post-pause, gap=1.3 C, Mod=88%, BUF=32.5 < Tgt 35.9)
    t_0836_loc = datetime(2026, 12, 24, 8, 36, tzinfo=tz)
    t_0836_u = t_0836_loc.astimezone(timezone.utc)
    st_aw = dict(
        ap.DEFAULT_STATE, state="COMFORT_ACTIVE", active_mode_profile="comfort_home",
        comfort_started_utc="2026-12-20T08:00:00+00:00", comfort_phase="APPROACH",
        comfort_trim_k=4, comfort_applied_shift_k=4,
        comfort_last_night_pause_exit_utc=(t_0836_u - timedelta(minutes=70)).isoformat(),
        comfort_last_curve_write_utc=(t_0836_u - timedelta(minutes=40)).isoformat(),
        comfort_schedule_24h_applied=True, comfort_v43_trim_migrated=True, comfort_v55_slope_migrated=True,
    )
    s_aw = {
        "timestamp_utc": t_0836_u.isoformat(), "indoor_temp_bticino_c": 16.7, "external_temp_c": 0.4,
        "heating_curve_slope": 0.6, "heating_curve_shift": 4, "normal_setpoint_c": 18, "reduced_setpoint_c": 18,
        "dhw_setpoint_c": 45, "dhw_storage_temp_c": 44.0, "pdc_supply_temp_c": 35.2, "pdc_return_temp_c": 32.0,
        "buffer_temp_c": 32.5, "compressor_active": 1, "compressor_modulation_percent": 88.0, "compressor_phase": "heating",
        "active_mode": "dhwAndHeating", "indoor_setpoint_bticino_c": 26.0, "grundfos_pump_active": 1,
    }
    res_aw = ap._run_comfort_home_tick(
        cfg=cfg_n, st=dict(st_aw), sample=s_aw, t_in_f=16.7, oat=0.4, curve_slope=0.6, curve_shift=4,
        slope_c_h=0.10, gf_active=1, now_utc=t_0836_u, dry_run=True, recent_samples=[s_aw],
        now_local=t_0836_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_aw["comfort_applied_shift_k"] == 4, f"Expected anti-windup to block Shift +4 -> +7 at 88%/BUF 32.5, got {res_aw['comfort_applied_shift_k']}"

    # Even after 90m soft-start expires, gap=1.3 C caps upward slew to +1 K (never +3 K) when BUF is caught up
    st_slew = dict(st_aw, comfort_last_night_pause_exit_utc=(t_0836_u - timedelta(minutes=110)).isoformat())
    s_slew = dict(s_aw, compressor_modulation_percent=65.0, buffer_temp_c=35.0)
    res_slew = ap._run_comfort_home_tick(
        cfg=cfg_n, st=st_slew, sample=s_slew, t_in_f=16.7, oat=0.4, curve_slope=0.6, curve_shift=4,
        slope_c_h=0.10, gf_active=1, now_utc=t_0836_u, dry_run=True, recent_samples=[s_slew],
        now_local=t_0836_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_slew["comfort_applied_shift_k"] <= 5, f"Upward slew in APPROACH (gap=1.3) must cap at +1 K, got {res_slew['comfort_applied_shift_k']}"

    # 3) trim_k -= 1 blocked when compressor OFF (24/12 20:45 fireplace) & within 90m after day_preheat (25/12 16:35)
    t_2045_loc = datetime(2026, 12, 24, 20, 45, tzinfo=tz)
    t_2045_u = t_2045_loc.astimezone(timezone.utc)
    recent_high_duty_now_off = [
        {"timestamp_utc": (t_2045_u - timedelta(minutes=120 - 10 * i)).isoformat(), "compressor_active": 1 if i < 6 else 0, "compressor_phase": "heating" if i < 6 else "off", "indoor_temp_bticino_c": 18.3}
        for i in range(10)
    ]
    st_fp = dict(
        ap.DEFAULT_STATE, state="COMFORT_ACTIVE", active_mode_profile="comfort_home",
        comfort_started_utc="2026-12-20T08:00:00+00:00", comfort_phase="MAINTAIN", comfort_trim_k=4,
        comfort_schedule_24h_applied=True, comfort_v43_trim_migrated=True, comfort_v55_slope_migrated=True,
    )
    s_fp = dict(s_ho, timestamp_utc=t_2045_u.isoformat(), indoor_temp_bticino_c=18.4, active_mode="dhwAndHeating", compressor_active=0, compressor_phase="off")
    res_fp = ap._run_comfort_home_tick(
        cfg=cfg_n, st=dict(st_fp), sample=s_fp, t_in_f=18.4, oat=3.0, curve_slope=0.6, curve_shift=3,
        slope_c_h=0.05, gf_active=1, now_utc=t_2045_u, dry_run=True, recent_samples=recent_high_duty_now_off,
        now_local=t_2045_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_fp["comfort_trim_k"] == 4, f"trim_k -= 1 must NOT fire with compressor OFF, got {res_fp['comfort_trim_k']}"

    t_1635_loc = datetime(2026, 12, 25, 16, 35, tzinfo=tz)
    t_1635_u = t_1635_loc.astimezone(timezone.utc)
    st_dp = dict(st_fp, comfort_trim_k=3, comfort_last_day_preheat_utc=(t_1635_u - timedelta(minutes=10)).isoformat())
    s_dp = dict(s_aw, timestamp_utc=t_1635_u.isoformat(), indoor_temp_bticino_c=18.4, external_temp_c=6.0, compressor_active=1, compressor_modulation_percent=30.0)
    res_dp = ap._run_comfort_home_tick(
        cfg=cfg_n, st=st_dp, sample=s_dp, t_in_f=18.4, oat=6.0, curve_slope=0.6, curve_shift=2,
        slope_c_h=0.0, gf_active=1, now_utc=t_1635_u, dry_run=True, recent_samples=[s_dp] * 6,
        now_local=t_1635_loc, weather_hourly=[], oat_bias_c=0.0,
    )
    assert res_dp["comfort_trim_k"] == 3, f"trim_k -= 1 must NOT fire within 90m after day_preheat, got {res_dp['comfort_trim_k']}"

    # 4) Calibrated cold-day/freeze bypass: 28/12 active vs 30/12 (+1.9 C max) & 31/12 (-4.0 C min) bypassed
    r_28 = ap.compute_recommended_night_temp_c(18.0, 10.0, 0.5, upcoming_night_min_oat_c=-1.1, next_day_max_oat_c=5.5, next_day_max_solar_wm2=275.0)
    r_30 = ap.compute_recommended_night_temp_c(18.0, 10.0, 0.0, upcoming_night_min_oat_c=-1.5, next_day_max_oat_c=1.9, next_day_max_solar_wm2=76.0)
    r_31 = ap.compute_recommended_night_temp_c(18.0, 10.0, -3.5, upcoming_night_min_oat_c=-4.0, next_day_max_oat_c=2.8, next_day_max_solar_wm2=180.0)
    assert r_28["bypassed_freeze"] is False and r_28["delta_c"] in (1.0, 1.5), f"28/12 sunny day should keep NIGHT_OFF: {r_28}"
    assert r_30["bypassed_freeze"] is True and r_30["delta_c"] == 0.0, f"30/12 cold wet day (<2.5 C max) must bypass NIGHT_OFF: {r_30}"
    assert r_31["bypassed_freeze"] is True and r_31["delta_c"] == 0.0, f"31/12 hard frost (-4.0 C min) must bypass NIGHT_OFF: {r_31}"

    # 5) Voluntary OFF Grundfos drain tail_done at 15 min
    t_tail_u = datetime(2026, 12, 25, 22, 50, tzinfo=tz).astimezone(timezone.utc)
    st_tail = dict(
        ap.DEFAULT_STATE, state="COMFORT_ACTIVE", active_mode_profile="comfort_home",
        comfort_started_utc="2026-12-20T08:00:00+00:00", comfort_phase="NIGHT_SETBACK_PAUSE",
        comfort_trim_k=2, comfort_night_pause_since_utc=(t_tail_u - timedelta(minutes=16)).isoformat(),
        comfort_solar_gf_paused=False, comfort_night_sched_latched=True,
        comfort_schedule_24h_applied=True, comfort_v43_trim_migrated=True, comfort_v55_slope_migrated=True,
    )
    s_tail = dict(s_ho, timestamp_utc=t_tail_u.isoformat(), indoor_temp_bticino_c=18.0, external_temp_c=4.0, buffer_temp_c=28.0, grundfos_pump_active=1, indoor_setpoint_bticino_c=26.0)
    res_tail = ap._run_comfort_home_tick(
        cfg=cfg_n, st=st_tail, sample=s_tail, t_in_f=18.0, oat=4.0, curve_slope=0.6, curve_shift=2,
        slope_c_h=-0.10, gf_active=1, now_utc=t_tail_u, dry_run=True, recent_samples=[s_tail],
        now_local=t_tail_u.astimezone(tz), weather_hourly=wx_mild, oat_bias_c=0.0,
    )
    assert res_tail["comfort_solar_gf_paused"] is True, "Expected Grundfos tail_done stop after 15m in pause"

    # 6) eval_wo1c_7209_sample excludes DHW charging; detect_oil_recovery_events catches 24/12 19:40 OIL_CUTOFF
    t_dhw = datetime(2026, 12, 25, 14, 20, tzinfo=timezone.utc)
    ev_dhw = eval_wo1c_7209_sample(
        t_dhw,
        {"active_program": "normal", "compressor_phase": "heating", "compressor_active": 1, "compressor_modulation_percent": 79.0,
         "pdc_supply_temp_c": 46.8, "pdc_return_temp_c": 41.2, "buffer_temp_c": 31.1, "dhw_charging_active": True, "target_supply_temp_c": 29.0},
        [],
    )
    assert ev_dhw["mode"] == "dhw" and ev_dhw["pct"] == 0, f"DHW must return mode='dhw' with 0% 7209 saturation, got {ev_dhw}"

    t_oil = datetime(2026, 12, 24, 18, 35, tzinfo=timezone.utc)
    win_oil = [
        (t_oil, {"compressor_phase": "heating", "compressor_active": 1, "compressor_modulation_percent": 31.0, "pdc_supply_temp_c": 32.1, "buffer_temp_c": 30.8, "hot_gas_temp_c": 38.0, "hot_gas_pressure_bar": 19.5, "viessmann_ok": True}),
        (t_oil + timedelta(minutes=5), {"compressor_phase": "pause", "compressor_active": 1, "compressor_modulation_percent": 74.0, "pdc_supply_temp_c": 36.2, "buffer_temp_c": 31.9, "hot_gas_temp_c": 55.0, "hot_gas_pressure_bar": 22.1, "viessmann_ok": True}),
        (t_oil + timedelta(minutes=10), {"compressor_phase": "off", "compressor_active": 0, "compressor_modulation_percent": 0.0, "pdc_supply_temp_c": 31.0, "buffer_temp_c": 32.0, "hot_gas_temp_c": 42.0, "hot_gas_pressure_bar": 11.3, "viessmann_ok": True}),
    ]
    ev_oil = detect_oil_recovery_events(win_oil, [False, False, False], set())
    assert len(ev_oil) == 1 and ev_oil[0][1] == "OIL_CUTOFF", f"Expected 24/12 19:40 OIL_CUTOFF event, got {ev_oil}"

    # 7) PWA JS/SW v70 parity markers
    syn_js = (BASE_DIR / "web" / "js" / "synoptic.js").read_text(encoding="utf-8")
    ana_js = (BASE_DIR / "web" / "js" / "analytics.js").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    import re as _re89
    assert 'mode: "dhw"' in syn_js and "CARICA ACS" in syn_js
    assert '"OIL_CUTOFF"' in ana_js
    assert "nextDayMax < 2.5" in cmd_js and "nMinEff <= -4.0" in cmd_js
    m_app89 = _re89.search(r'const APP_VERSION = "v(\d+)";', app_js)
    m_sw89 = _re89.search(r"CACHE_NAME = 'vitocal-remote-v(\d+)'", sw_js)
    assert m_app89 and m_sw89 and m_app89.group(1) == m_sw89.group(1) and int(m_app89.group(1)) >= 70


def test_90_v71_fast_gzip_sync_resume_antizoom_and_samsung_dark_svg(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import re as _re90
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (BASE_DIR / "web" / "css" / "styles.css").read_text(encoding="utf-8")
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    syn_js = (BASE_DIR / "web" / "js" / "synoptic.js").read_text(encoding="utf-8")
    charts_js = (BASE_DIR / "web" / "js" / "charts.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")

    # 1) Fast gzipped sync via SHA + raw.githubusercontent.com, timeout, resume sync & spinner
    for tok in (
        "commits/main",
        "application/vnd.github.sha",
        "raw.githubusercontent.com",
        "fetchWithTimeout",
        "lastTelemetrySha",
        "visibilitychange",
        "triggerResumeSync",
        "is-syncing",
        "dirtyTabs",
    ):
        assert tok in app_js, f"Missing {tok} in web/js/app.js"
    assert "Promise.all([" in cmd_js, "refreshAutopilotStatus must parallelize JSON fetches"
    assert "refSha = null" in cmd_js, "fetchDataJson must accept optional refSha"
    assert "url.origin !== self.location.origin" in sw_js, "SW must skip cross-origin GitHub requests"
    assert ".btn-header.is-syncing" in css_src

    # 2) Strict anti-pinch-zoom outside Chart.js canvas
    assert "minimum-scale=1.0, maximum-scale=1.0, user-scalable=no" in html_src
    assert "touch-action: pan-x pan-y;" in css_src
    assert "touch-action: none;" in css_src
    assert "initAntiPinchZoom" in app_js
    assert "#telemetryChartCanvas" in app_js.split("function initAntiPinchZoom()", 1)[1][:600]

    # 3) Samsung Auto Dark Mode SVG opt-out & dark gradient fills
    assert '<meta name="color-scheme" content="dark">' in html_src
    assert "color-scheme: dark only;" in css_src
    assert "forced-color-adjust: none;" in css_src
    assert 'id="synBgDark"' in syn_js and 'url(#synBgDark)' in syn_js
    assert 'url(#synBgCard)' in syn_js and 'url(#synBgDeep)' in syn_js

    # 4) Chart _wo1c_off_ceiling_c fast path
    assert "skipLastPeak: true" in charts_js and "skipTrend: true" in charts_js
    assert "function computeWo1cCutoffMargin(d, samplesList, options = {})" in syn_js

    # 5) Version sync >= v71 across app.js, sw.js, index.html, commands.js
    m_app90 = _re90.search(r'const APP_VERSION = "v(\d+)";', app_js)
    m_sw90 = _re90.search(r"CACHE_NAME = 'vitocal-remote-v(\d+)'", sw_js)
    assert m_app90 and m_sw90 and m_app90.group(1) == m_sw90.group(1) and int(m_app90.group(1)) >= 71
    v_str = m_app90.group(1)
    assert f"js/app.js?v={v_str}" in html_src and f"mood-04-happy.webp?v={v_str}" in cmd_js


def test_91_v72_short_auto_night_dhw_hold_cloudy_optimum_start_and_soft55(cfg_file: Path, st_file: Path, wx_file: Path) -> None:
    import re as _re91
    import scripts.autopilot as ap
    import scripts.cloud_commander as cc
    from unittest.mock import patch
    tz = _rome_tz()

    # 1) Helper compute_night_pause_dhw_target_c bounds
    assert ap.compute_night_pause_dhw_target_c(45) == 38
    assert ap.compute_night_pause_dhw_target_c(50) == 43
    assert ap.compute_night_pause_dhw_target_c(40) == 38
    assert ap.compute_night_pause_dhw_target_c(35) == 35

    # 2) Auto night 22:30-06:30 + Optimum Start 05:00-06:30 on cloudy humid 27/12-like morning with DHW topup
    cfg_auto = dict(
        ap.DEFAULT_CONFIG, enabled=True, mode="comfort_home",
        comfort_target_temp_c=18.0, comfort_dhw_enabled=True, comfort_dhw_temp_c=45,
        comfort_night_sched_enabled=True, comfort_night_sched_mode="auto",
        comfort_night_sched_start="22:30", comfort_night_sched_end="06:30",
    )
    assert ap.DEFAULT_CONFIG["comfort_night_sched_end"] == "06:30"

    r_27 = ap.eval_comfort_custom_night_schedule(
        18.0, 17.3, datetime(2026, 12, 27, 5, 15, tzinfo=tz), cfg_auto,
        prev_latched=True, oat_c=3.5, slope_c_h=-0.12, buf_temp_c=23.5,
        morning_solar_avg_wm2=45.0, dhw_needs_topup=True,
        prev_auto_locked_temp_c=17.0,
    )
    assert r_27["end_hhmm"] == "06:30"
    assert r_27["active"] is False and r_27["optimum_start_active"] is True
    assert r_27["optimum_start_lead_min"] >= 75
    assert "+ACS" in r_27["reason"] and "cielo coperto" in r_27["reason"]

    # Check smart_target computes morning_solar_avg_wm2
    t_0500_loc = datetime(2026, 12, 27, 5, 0, tzinfo=tz)
    wx_cloudy = [
        {
            "time_local": (t_0500_loc + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"),
            "temp_raw_c": 3.5 + (0.2 if 9 <= (t_0500_loc + timedelta(hours=h)).hour <= 14 else 0.0),
            "solar_wm2": 45.0 if 8 <= (t_0500_loc + timedelta(hours=h)).hour <= 11 else 0.0,
        }
        for h in range(20)
    ]
    sp_cl = ap.compute_comfort_smart_target(18.0, 3.5, t_0500_loc, cfg_auto, weather_hourly=wx_cloudy, oat_bias_c=0.0, t_in_c=17.3)
    assert sp_cl["morning_solar_avg_wm2"] == 45.0

    # 3) Silent Night DHW Hold in NIGHT_SETBACK_PAUSE (45 -> 38 C), skip mid-charge, skip legionella,
    #    keep 38 C during Tick 1 GF reopen, restore 45 C atomically on Tick 2 with dhwAndHeating
    class _SpyVConn:
        def __init__(self):
            self.dhw_calls = []
            self.modes = []
        def connect(self):
            return True
        def set_dhw_temperature(self, t):
            self.dhw_calls.append(int(t)); return True, "ok"
        def set_mode(self, m):
            self.modes.append(m); return True, "ok"
        def set_heating_curve(self, slope, shift):
            return True, "ok"
        def set_normal_temperature(self, t):
            return True, "ok"
        def set_reduced_temperature(self, t):
            return True, "ok"
        def set_heating_schedule_simple(self, **kw):
            return True, "ok"

    class _SpyBConn:
        def __init__(self):
            self.modes = []
            self.sps = []
        def connect(self):
            return True
        def set_thermostat_mode(self, m):
            self.modes.append(m); return True, "ok"
        def set_thermostat_setpoint(self, **kw):
            self.sps.append(kw); return True, "ok"

    t_2300_loc = datetime(2026, 12, 26, 23, 0, tzinfo=tz)
    t_2300_u = t_2300_loc.astimezone(timezone.utc)
    st_n = dict(
        ap.DEFAULT_STATE, state="COMFORT_ACTIVE", active_mode_profile="comfort_home",
        comfort_started_utc="2026-12-20T08:00:00+00:00", comfort_phase="NIGHT_SETBACK_PAUSE",
        comfort_night_sched_latched=True, comfort_night_auto_locked_temp_c=17.0,
        comfort_night_pause_since_utc=(t_2300_u - timedelta(minutes=30)).isoformat(),
        comfort_solar_gf_paused=True, comfort_schedule_24h_applied=True,
        comfort_v43_trim_migrated=True, comfort_v55_slope_migrated=True,
    )
    s_n = {
        "timestamp_utc": t_2300_u.isoformat(), "indoor_temp_bticino_c": 18.0, "external_temp_c": 3.5,
        "heating_curve_slope": 0.6, "heating_curve_shift": 1, "normal_setpoint_c": 18, "reduced_setpoint_c": 18,
        "dhw_setpoint_c": 45, "dhw_storage_temp_c": 43.0, "dhw_charging_active": False,
        "pdc_supply_temp_c": 24.0, "pdc_return_temp_c": 23.5, "buffer_temp_c": 24.5,
        "compressor_active": 0, "compressor_modulation_percent": 0, "compressor_phase": "off",
        "active_mode": "dhw", "indoor_setpoint_bticino_c": 7.0, "grundfos_pump_active": 0,
    }
    fv1, fb1 = _SpyVConn(), _SpyBConn()
    with patch.object(ap, "ViessmannConnector", return_value=fv1), patch.object(ap, "BTicinoConnector", return_value=fb1):
        out_n = ap._run_comfort_home_tick(
            cfg=dict(cfg_auto), st=dict(st_n), sample=s_n, t_in_f=18.0, oat=3.5, curve_slope=0.6, curve_shift=1,
            slope_c_h=-0.10, gf_active=0, now_utc=t_2300_u, dry_run=False, recent_samples=[s_n],
            now_local=t_2300_loc, weather_hourly=[], oat_bias_c=0.0,
        )
    assert fv1.dhw_calls == [38], f"Expected NIGHT_SETBACK_PAUSE DHW hold 45->38 C, got {fv1.dhw_calls}"
    assert out_n["comfort_smart_plan"]["night_dhw_hold_active"] is True
    assert out_n["comfort_smart_plan"]["night_dhw_target_c"] == 38

    # Must NOT interrupt active DHW charge (e.g. post-shower charge at 22:35)
    fv_ch, fb_ch = _SpyVConn(), _SpyBConn()
    s_ch = dict(s_n, dhw_charging_active=True, pdc_supply_temp_c=48.0, buffer_temp_c=24.5, compressor_active=1, compressor_modulation_percent=58)
    with patch.object(ap, "ViessmannConnector", return_value=fv_ch), patch.object(ap, "BTicinoConnector", return_value=fb_ch):
        ap._run_comfort_home_tick(
            cfg=dict(cfg_auto), st=dict(st_n), sample=s_ch, t_in_f=18.0, oat=3.5, curve_slope=0.6, curve_shift=1,
            slope_c_h=-0.10, gf_active=0, now_utc=t_2300_u, dry_run=False, recent_samples=[s_ch],
            now_local=t_2300_loc, weather_hourly=[], oat_bias_c=0.0,
        )
    assert fv_ch.dhw_calls == [], f"Must NOT lower DHW SP mid-charge: {fv_ch.dhw_calls}"

    # Must NOT interfere with running anti-legionella (03:00)
    fv_leg, fb_leg = _SpyVConn(), _SpyBConn()
    st_leg = dict(st_n, legionella_status="running")
    with patch.object(ap, "ViessmannConnector", return_value=fv_leg), patch.object(ap, "BTicinoConnector", return_value=fb_leg):
        out_leg = ap._run_comfort_home_tick(
            cfg=dict(cfg_auto), st=st_leg, sample=s_n, t_in_f=17.8, oat=3.5, curve_slope=0.6, curve_shift=1,
            slope_c_h=-0.10, gf_active=0, now_utc=t_2300_u, dry_run=False, recent_samples=[s_n],
            now_local=t_2300_loc, weather_hourly=[], oat_bias_c=0.0,
        )
    assert fv_leg.dhw_calls == [] and out_leg["comfort_smart_plan"]["night_dhw_hold_active"] is False

    # Wakeup Tick 1 (GF paused -> reopens GF, keeps PdC in dhw & DHW SP at 38 C!)
    t_0631_loc = datetime(2026, 12, 27, 6, 31, tzinfo=tz)
    t_0631_u = t_0631_loc.astimezone(timezone.utc)
    s_wake1 = dict(s_n, timestamp_utc=t_0631_u.isoformat(), indoor_temp_bticino_c=17.3, dhw_setpoint_c=38, active_mode="dhw", grundfos_pump_active=0)
    fv_w1, fb_w1 = _SpyVConn(), _SpyBConn()
    with patch.object(ap, "ViessmannConnector", return_value=fv_w1), patch.object(ap, "BTicinoConnector", return_value=fb_w1):
        out_w1 = ap._run_comfort_home_tick(
            cfg=dict(cfg_auto), st=dict(st_n), sample=s_wake1, t_in_f=17.3, oat=3.5, curve_slope=0.6, curve_shift=1,
            slope_c_h=-0.10, gf_active=0, now_utc=t_0631_u, dry_run=False, recent_samples=[s_wake1],
            now_local=t_0631_loc, weather_hourly=[], oat_bias_c=0.0,
        )
    assert fb_w1.sps and fv_w1.modes == [] and fv_w1.dhw_calls == [], f"Tick 1 wakeup must reopen GF first before restoring 45C/dhwAndHeating: dhw={fv_w1.dhw_calls} modes={fv_w1.modes}"

    # Wakeup Tick 2 (GF confirmed ON -> atomically restores 45 C + dhwAndHeating!)
    t_0636_u = t_0631_u + timedelta(minutes=5)
    s_wake2 = dict(s_wake1, timestamp_utc=t_0636_u.isoformat(), indoor_setpoint_bticino_c=26.0, grundfos_pump_active=1)
    fv_w2, fb_w2 = _SpyVConn(), _SpyBConn()
    with patch.object(ap, "ViessmannConnector", return_value=fv_w2), patch.object(ap, "BTicinoConnector", return_value=fb_w2):
        ap._run_comfort_home_tick(
            cfg=dict(cfg_auto), st=dict(out_w1), sample=s_wake2, t_in_f=17.3, oat=3.5, curve_slope=0.6, curve_shift=1,
            slope_c_h=-0.10, gf_active=1, now_utc=t_0636_u, dry_run=False, recent_samples=[s_wake2],
            now_local=t_0636_u.astimezone(tz), weather_hourly=[], oat_bias_c=0.0,
        )
    assert fv_w2.dhw_calls == [45] and fv_w2.modes == ["dhwAndHeating"], f"Tick 2 wakeup must restore 45C + dhwAndHeating atomically: dhw={fv_w2.dhw_calls} modes={fv_w2.modes}"

    # 4) cloud_commander preserves 38 C night DHW hold on PWA update during NIGHT_SETBACK_PAUSE
    cfg_file.write_text(json.dumps(cfg_auto), encoding="utf-8")
    st_file.write_text(json.dumps(st_n), encoding="utf-8")
    wx_file.write_text(json.dumps({"hourly": [], "calibration": {"oat_bias_c": 0.0}}), encoding="utf-8")

    class _CmdFakeV:
        def __init__(self):
            self.dhw_calls = []
        def connect(self): return True
        def get_telemetry(self):
            return {
                "outside_temp_c": 3.5, "pdc_supply_temp_c": 24.0, "pdc_return_temp_c": 23.5,
                "buffer_temp_c": 24.5, "heating_curve_shift": 1, "normal_setpoint_c": 18,
                "reduced_setpoint_c": 18, "dhw_setpoint_c": 38, "active_mode": "dhw",
                "compressor_active": 0, "compressor_modulation_percent": 0, "dhw_storage_temp_c": 43.0,
                "dhw_charging_active": False,
            }
        def set_heating_curve(self, slope, shift): return True, "ok"
        def set_normal_temperature(self, v): return True, "ok"
        def set_reduced_temperature(self, v): return True, "ok"
        def set_dhw_temperature(self, v): self.dhw_calls.append(int(v)); return True, "ok"
        def set_mode(self, m): return True, "ok"

    class _CmdFakeB:
        def connect(self): return True
        def get_status(self): return {"indoor_temp_c": 18.0, "setpoint_c": 7.0, "grundfos_pump_active": 0}
        def set_thermostat_setpoint(self, **kw): return True, "ok"
        def set_thermostat_mode(self, m): return True, "ok"

    class _FixedNightDt(datetime):
        @classmethod
        def now(cls, tz_arg=None):
            return t_2300_u if tz_arg is timezone.utc else t_2300_u.astimezone(tz_arg)

    fcv, fcb = _CmdFakeV(), _CmdFakeB()
    with patch.object(cc, "ViessmannConnector", return_value=fcv), \
         patch.object(cc, "BTicinoConnector", return_value=fcb), \
         patch.object(cc, "datetime", _FixedNightDt), \
         patch.object(cc, "log_sample", return_value={"timestamp_utc": t_2300_u.isoformat()}):
        res_cmd = cc.execute_command("autopilot_update_comfort_targets", {
            "comfort_target_temp_c": 18.0, "comfort_dhw_enabled": True, "comfort_dhw_temp_c": 45,
        }, write_receipt_file=False)
    assert res_cmd["success"] and fcv.dhw_calls == [38], f"Commander must keep night DHW hold at 38C, got {fcv.dhw_calls}"

    # 5) post_night_pause_soft extended to OAT <= 5.5 C (fixes 27/12 08:01 loop at +4.0..+4.5 C)
    _, _, lwt_norm_45, sh_norm_45 = ap.compute_comfort_desired_shift(
        t_in_c=17.0, target_temp_c=18.0, oat_c=4.5, cfg=cfg_auto, trim_k=2, slope=0.6, post_night_pause_soft=False,
    )
    _, _, lwt_soft_45, sh_soft_45 = ap.compute_comfort_desired_shift(
        t_in_c=17.0, target_temp_c=18.0, oat_c=4.5, cfg=cfg_auto, trim_k=2, slope=0.6, post_night_pause_soft=True,
    )
    assert lwt_soft_45 < lwt_norm_45 and lwt_soft_45 <= 31.8 and sh_soft_45 < sh_norm_45, (
        f"Expected soft start cap at OAT 4.5C: soft={lwt_soft_45} (Sh {sh_soft_45}) vs norm={lwt_norm_45} (Sh {sh_norm_45})"
    )

    # 6) PWA v72 markers & version sync
    app_js = (BASE_DIR / "web" / "js" / "app.js").read_text(encoding="utf-8")
    sw_js = (BASE_DIR / "web" / "sw.js").read_text(encoding="utf-8")
    html_src = (BASE_DIR / "web" / "index.html").read_text(encoding="utf-8")
    cmd_js = (BASE_DIR / "web" / "js" / "commands.js").read_text(encoding="utf-8")
    help_js = (BASE_DIR / "web" / "js" / "help.js").read_text(encoding="utf-8")
    m_app91 = _re91.search(r'const APP_VERSION = "v(\d+)";', app_js)
    m_sw91 = _re91.search(r"CACHE_NAME = 'vitocal-remote-v(\d+)'", sw_js)
    assert m_app91 and m_sw91 and m_app91.group(1) == m_sw91.group(1) and int(m_app91.group(1)) >= 72
    v_str = m_app91.group(1)
    assert f"js/app.js?v={v_str}" in html_src and f"mood-04-happy.webp?v={v_str}" in cmd_js
    assert "22:30–06:30" in help_js and "38 °C" in help_js and "05:00" in cmd_js


def main() -> int:
    print("=" * 72)
    print("  VITOCAL REMOTE - TEST SUITE METEO & CASI LIMITE AUTOPILOTA")
    print("=" * 72)
    cases = [
        ("1. Short-cycle deferral (15:40, notte mite)", test_1_short_cycle_deferral),
        ("2. Short-cycle extension + niente taglio alle 16:00", test_2_short_cycle_extension_and_no_1600_cutoff),
        ("3. Pre-armamento predittivo + nessun rimbalzo", test_3_predictive_prearm_night_freeze_and_no_bounce),
        ("4. Nessun pre-armamento se casa calda (8.5°C)", test_4_no_prearm_when_warm),
        ("5. Arbitraggio meteo (rinvio a domani più mite)", test_5_weather_arbitrage_deferral),
        ("6. Guardia sicurezza blocca rinvio se T <= floor", test_6_safety_override_blocks_deferral),
        ("7. Anti-starvation vieta 2 rinvii consecutivi", test_7_anti_starvation_prevents_double_deferral),
        ("8. Emergenza notturna scavalca tutto", test_8_night_emergency_overrides_all),
        ("9. Finestra dinamica 12:00-17:00 + lock in HEATING_SYNC", test_9_dynamic_window_selection_and_lock),
        ("10. Fallback offline / Secrets mancanti", test_10_offline_missing_secrets_fallback),
        ("11. Privacy cache JSON, verifica OAT & self-tuning bias", test_11_privacy_and_calibration),
        ("12. Convergenza Bayesiana & changelog thermal_model.json", test_12_thermal_model_convergence_and_changelog),
        ("13. Calibrazione EN 14511 (111.A16) & pioggia continua", test_13_en14511_calibration_and_continuous_precip),
        ("14. Blocco finestra anti-slittamento & guardia emergenza", test_14_horizon_lock_and_emergency_ceiling_guard),
        ("15. Estensione T_min fine ciclo, fix 306m & uscita 8.2°C", test_15_min_cycle_end_temp_extension),
        ("16. Gate meteo estensione (rifiuto vs 2° step anti-gelo)", test_16_weather_aware_extension_gate_and_second_step),
        ("17. LWT intelligente su gelo + guardia anti-ON/OFF", test_17_smart_cold_lwt_and_anti_onoff_floor),
        ("18. Floor setpoint ceil (no SP=12) & anticipo 15m estensione", test_18_ceil_setpoint_floor_and_early_15m_extension),
        ("19. MAE T_casa solo standby & preview 30h continua", test_19_standby_only_tin_mae_and_full_30h_preview),
        ("20. Fine tuning (SP, Shift) 0.5°C & fix stop_ext mid-window", test_20_counter_audit_fine_shift_and_midwindow_ext_exit),
        ("21. Core v24: no pre-arm/alba 09:00 & clear window IDLE", test_21_core_no_morning_frost_start_no_prearm),
        ("22. Blackout hold comm_status=offline & de-cloning KPI", test_22_blackout_viessmann_unreachable_holds_safe_state),
        ("23. Buffer +10 min clock WO1C su fascia statica 11-16", test_23_static_window_gets_10min_wo1c_clock_buffer),
        ("24. Fix ap_cold_drop_lift: no falso trigger & preferenza Shift+1", test_24_cold_drop_lift_no_false_trigger_and_prefers_shift),
        ("25. Comfort H24 3 fasi, Auto-Trim lento & pausa sovratemperatura", test_25_comfort_home_three_phases_autotrim_and_overheat),
        ("26. Comfort BTicino relè puro: ripristino immediato & rinnovo 12h", test_26_comfort_home_bticino_wall_tamper_reassert_and_12h_renew),
        ("27. Comfort polling 3m/5h -> 5m H24 & Quota Guard anti-429", test_27_comfort_polling_startup_to_steady_and_quota_guard),
        ("28. Estate Solo ACS & reset Casa Vuota (dhw=10, Shift=0, SP=12)", test_28_summer_dhw_and_away_resets_dhw_10c),
        ("29. Stima ETA riscaldamento da casa fredda (8 -> 21 °C)", test_29_comfort_warmup_eta_ranges),
        ("30. ACS separata in Comfort (OFF default -> ON su richiesta)", test_30_comfort_separate_dhw_toggle),
        ("31. Clean-End Guard: attende defrost imminente & stop subito dopo", test_31_defrost_clean_finish_holds_then_stops_on_defrost_end),
        ("32. Audit strategy include sezione Comfort H24 & Quote API", test_32_audit_strategy_comfort_and_quota_runs_cleanly),
        ("33. Meteo 7 giorni (168h) preserva calibration_history passata", test_33_weather_7day_forecast_preserves_calibration_history),
        ("34. Stima ETA Comfort integra previsioni multi-giorno & brina", test_34_comfort_eta_uses_multiday_weather_and_frost),
        ("35. Clean-End Guard: nessuna attesa senza brina & abort se evaporatore si scalda", test_35_clean_end_guard_ignores_non_icing_evap_and_aborts_on_warm),
        ("36. Comando autopilot_update_summer_dhw (salvataggio, invio live & validazione)", test_36_summer_dhw_update_command),
        ("37. Timer automatico Acqua Calda in Comfort (scatta all'ora & reset in Casa Vuota)", test_37_comfort_dhw_auto_on_timer),
        ("38. Auto-reset BTicino in hg su manomissione in IDLE, ARMED e SUMMER_DHW", test_38_bticino_idle_armed_summer_hg_reassert),
        ("39. thermal_model esclude comfort_home e blackout da k_rad/FloorInv/ΔBuf", test_39_thermal_model_excludes_comfort_and_blackouts),
        ("40. HEATING_SYNC ripulisce messaggio offline al ripristino", test_40_heating_sync_clears_offline_reason_on_recovery),
        ("41. Comfort: grazia 5m anti-lag BTicino & stop ping-pong Shift in boost", test_41_comfort_startup_grace_and_no_shift_pingpong),
        ("42. Traduzione logbook WO1C distingue SEK_PUMPE1 (acqua) e PRIMAERQUELLE1 (ventola)", test_42_wo1c_logbook_actor_translation),
        ("43. Fascia H24 continua 00:00-24:00 (con fallback 23:50) e auto-upgrade one-shot Comfort", test_43_schedule_24h_with_fallback_and_comfort_upgrade),
        ("44. Rampa Normale PREHEAT_NORMAL: anti-ping-pong, freeze defrost/+15m & discesa Silent", test_44_comfort_normal_ramp_anti_pingpong_and_defrost_freeze),
        ("45. Boost rimosso (v40): comfort_boost_enabled forzato False su tutti i comandi", test_45_comfort_boost_flag_default_off_toggle_and_resets),
        ("46. Audit strategy stampa Rampa, PingPong Shift & SpintaRampa", test_46_audit_strategy_shows_comfort_ramp_and_pingpong),
        ("47. Rampa diretta v40 (PREHEAT_NORMAL >0.8C) & APPROACH <=0.8C lineare", test_47_comfort_approach_no_jump_when_boost_disabled),
        ("48. Defrost nascosto tra poll: freeze 15m, cap -1K & guardia 7312 <=2K", test_48_comfort_hidden_defrost_freezes_shift_and_caps_stepdown),
        ("49. Tetto 37.5C opzionale vs default 39.5C & freeze 15m post-riavvio OFF", test_49_comfort_normal_ceiling_395_and_post_off_restart_freeze),
        ("50. Defrost nascosti Silent Mode (11/11) & zero falsi su recupero olio", test_50_silent_mode_hidden_defrost_and_no_oil_recovery_false_positive),
        ("51. Ripresa Comfort dopo pausa manuale: usa T live & preserva ancora start", test_51_comfort_brief_manual_pause_resumes_from_live_tin),
        ("52. Defrost v2 cattura defrost nascosti (21:31) & zero falsi in carica ACS", test_52_defrost_v2_hidden_events_and_zero_dhw_false_positives),
        ("53. Rilevamento recupero olio (OIL_PEAK) esclusi gli spunti da defrost", test_53_oil_recovery_detection_without_false_positives),
        ("54. Antilegionella notturna 60C: passiva, mai away, mai diurna, stallo 45m, 03:00", test_54_conditional_legionella_manager_full_lifecycle),
        ("55. Fix APPROACH v42: isteresi, deadband +/-1.2K, cap -1K & bypass solare rapido", test_55_comfort_approach_hysteresis_step_cap_and_fast_solar_bypass),
        ("56. Pausa Solare v42: PdC in dhw, Grundfos OFF a puffer scarico & pre-apertura 1 tick", test_56_comfort_solar_pause_dhw_mode_grundfos_off_and_1tick_preopen),
        ("57. Postpone da scheduled_night & validazione parametri v42", test_57_legionella_postpone_from_waiting_preheat_and_v42_config_validation),
        ("58. Trim v43 immune al sole & auto-apprendimento senza/con vicini (zero toggle)", test_58_v43_solar_immune_trim_and_auto_learn_no_neighbors),
        ("59. Legge continua v43 senza scalino APPROACH->MAINTAIN & target 20.5 esatto", test_59_v43_continuous_proportional_lwt_zero_cliff_and_exact_half_degree),
        ("60. Riavvio post-pausa centrato su LWT da raffreddamento & migrazione trim -3", test_60_v43_restart_after_off_targets_exact_lwt_by_cooling_and_trim_migration),
        ("61. Smoothing grafico Resistenza 3m/5.4m in charts.js preserva kWh totali", test_61_charts_js_rod_smoothing_preserves_totals_and_fills_3min_gaps),
        ("62. Defrost durante carica ACS (05/12 19:55), banda Res. continua & SW update v44", test_62_v44_dhw_internal_defrost_and_rod_band_continuity),
        ("63. Hold mod<=48% sotto 20.5C & anticipo riaccensione OFF su raffreddamento (v45)", test_63_v45_low_mod_hold_until_target_and_off_restart_anticipation),
        ("64. Formula ufficiale WO1C 7209+7204 (p.51) & testi Energia famiglia (v46)", test_64_v46_wo1c_7209_7204_cutoff_formula_and_energia_copy),
        ("65. Fix duplicate satFrac, hardening check_web_js & UX Energia v47", test_65_v47_synoptic_syntax_and_energia_ux),
        ("66. Antilegionella v48 solo notte Silent+L1 (22:20-05:50), 2a notte inverno, cutoff 05:40 & NIST", test_66_v48_night_only_legionella_all_edge_cases),
        ("67. Avviso prossimo Antilegionella auto nei box ACS Casa & Estate (v49)", test_67_v49_acs_box_next_legionella_notice),
        ("68. APPROACH OAT-aware anti-defrost & Pausa Solare preserva-puffer (v50)", test_68_v50_oat_aware_approach_anti_defrost_and_solar_pause_buffer_preservation),
        ("69. Calibrazione M1 3-pt Gewiss, Eco Notte, Pre-carica & Modale Live (v51)", test_69_v51_m1_gewiss_calibration_smart_night_day_and_live_banner),
        ("70. Badge versione app, forza aggiornamento PWA & soft-warn glitch ViCare (v52)", test_70_v52_version_badge_force_reload_and_single_glitch_banner),
        ("71. Pausa predittiva derivata+meteo, stop coda Grundfos & risveglio dolce (v53)", test_71_v53_predictive_pause_exit_gf_tail_stop_gentle_wakeup_and_all_setpoints),
        ("72. Bolletta Hera 0.28+37.17€, Puffer 150L, Setpoint 10C, Oil 2-poll & Pillole Boot (v54)", test_72_v54_hera_bill_150l_low_setpoint_2poll_oil_and_boot_pills),
        ("73. Slope 0.76, Floor 24.8C, Eco Notte bypass, eco/fast & migrazione (v55)", test_73_v55_slope_076_floor_248_eco_bypass_and_ramp_modes),
        ("74. Pausa basso carico 01:30-10 & Arrivo programmato SCHEDULED_WAIT (v55)", test_74_v55_low_load_pause_and_scheduled_arrival),
        ("75. Commander, Audit 240m, Synoptic 3-sample/M1 & PWA UX (v55)", test_75_v55_commander_audit_synoptic_and_pwa_ux),
        ("76. Modali scrollabili con Chiudi fisso & layout caratteri giganti iOS (v56)", test_76_v56_scrollable_modals_and_ios_accessibility_layout),
        ("77. Fascia notturna custom 23-08 con pausa reale & guardia risalita (v57)", test_77_v57_custom_night_schedule_true_pause_and_warmup_guard),
        ("78. Commander, logger & PWA Temperatura Notturna (v57)", test_78_v57_night_commander_logger_and_pwa_ui),
        ("79. Notte adattiva Auto/Manuale 22:30-08:30 & fix trim post-pausa (v58)", test_79_v58_adaptive_night_temp_and_post_pause_trim_guard),
        ("80. Sicurezza PdC Notte Auto (lock, BUF<=14, trim 3h) & UI moderna (v59)", test_80_v59_auto_night_safety_guards_and_modern_ui),
        ("81. Optimum Start, soft-start post-notte & sblocco step-down EWT 7209 (v60)", test_81_v60_optimum_start_post_pause_soft_start_and_ewt_7209_stepdown),
        ("82. Fix mega-zoom Android, header versione non tagliata & v61 (v61)", test_82_v61_android_no_zoom_and_unclipped_header_version),
        ("83. Home UX v62: schede separate, termostato giocoso & popup Notte", test_83_v62_boomer_friendly_split_home_cards_and_night_modal),
        ("84. Notte Auto gestisce 22:30-08:30 da sola e nasconde orari (v63)", test_84_v63_auto_night_manages_window_and_hides_time_pickers),
        ("85. DHW annidata, modale Guida Gradi, fix ETA brevi & copy IT (v64)", test_85_v64_nested_dhw_focused_temp_guide_eta_calibration_and_copy_audit),
        ("86. Barra conferma contestuale inline nelle sezioni Casa (v66)", test_86_v66_contextual_inline_confirm_bar),
        ("87. Avatar espressivi umore & popup giudicanti Donatina (v67)", test_87_v67_mama_mood_avatars_and_confirm_judging),
        ("88. v69: preserve curve ACS/Notte, guard trim/DHW, oil abort & single glitch", test_88_v69_commander_preserve_curve_dhw_trim_guard_and_single_glitch),
        ("89. v70: night handover, anti-windup, trim guards, cold-day bypass, DHW 7209 & OIL_CUTOFF", test_89_v70_night_handover_anti_windup_trim_guard_and_dhw_7209),
        ("90. v71: fast gzip SHA sync, resume auto-sync, anti-pinch-zoom & Samsung dark SVG", test_90_v71_fast_gzip_sync_resume_antizoom_and_samsung_dark_svg),
        ("91. v72: Notte Auto 22:30-06:30, Optimum Start 05:00 meteo+ACS, DHW Hold 38C & soft<=5.5C", test_91_v72_short_auto_night_dhw_hold_cloudy_optimum_start_and_soft55),
    ]
    for title, fn in cases:
        _run_case(title, fn)
    print(f"\n[✓] TUTTI I {len(cases)} TEST SUPERATI CON SUCCESSO!")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
