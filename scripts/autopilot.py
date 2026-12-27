"""
Full-Auto Mountain Custody Autopilot & Dynamic cron-job.org Scheduler.
Evaluates indoor temperature feedback, rate-of-change (derivative), optimal COP windows,
synchronized PdC + Grundfos cycles, puffer residual heat drain, and adaptive telemetry polling.
"""
import json
import logging
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import Config
from api.viessmann import (
    ViessmannConnector,
    compute_inverse_setpoint_for_target_lwt,
    compute_optimal_sp_and_shift_for_target_lwt,
    compute_wo1c_lwt,
)
from api.bticino import BTicinoConnector

logger = logging.getLogger("autopilot")

CONFIG_FILE = Config.DATA_DIR / "autopilot_config.json"
STATE_FILE = Config.DATA_DIR / "autopilot_state.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "mode": "away_antifrost",
    "t_min_c": 7.5,
    "t_max_c": 8.8,
    "t_emergency_c": 6.8,
    "rapid_drop_slope_c_per_h": -0.18,
    "debounce_minutes": 20,
    "cop_window_start": "11:00",
    "cop_window_end": "16:00",
    "target_lwt_delta_k": 17.0,
    "min_target_lwt_c": 24.5,
    "max_target_lwt_c": 26.5,
    "max_cycle_minutes": 300,
    "puffer_drain_minutes": 35,
    "puffer_drain_stop_temp_c": 13.8,
    "bticino_force_on_temp_c": 18.0,
    "bticino_idle_temp_c": 7.0,
    "antifrost_pdc_assist_buffer_c": 22.0,
    "dynamic_cron_enabled": True,
    "cron_idle_minutes": 15,
    "cron_armed_minutes": 5,
    "cron_active_minutes": 1,
    "soft_start_enabled": False,
    "soft_start_step_minutes": 25,
    "soft_start_min_lwt_c": 22.8,
    "defrost_guard_enabled": False,
    "defrost_trim_threshold_count": 2,
    "defrost_guard_oat_max_c": 5.5,
    "defrost_min_safe_lwt_c": 23.0,
    "defrost_min_delta_k": 13.5,
    "inverter_min_mod_pct": 38,
    "soft_curve_tuning_enabled": False,
    "soft_curve_max_shift_delta_k": 2,
    "soft_curve_cooldown_minutes": 45,
    "anti_seize_days": 4,
    "adaptive_model_enabled": True,
    "adaptive_model_apply_targets": False,
    "weather_planner_enabled": True,
    "weather_dynamic_window_enabled": True,
    "weather_search_start": "11:00",
    "weather_search_end": "17:00",
    "weather_window_hours": 5,
    "weather_refresh_hours": 3,
    "weather_min_cop_gain": 0.08,
    "anti_short_cycle_enabled": True,
    "min_cycle_minutes": 120,
    "max_window_extension_minutes": 120,
    "predictive_prearm_enabled": False,
    "prearm_max_above_tmin_c": 0.6,
    "prearm_emergency_margin_c": 0.4,
    "weather_defer_enabled": True,
    "weather_arbitrage_cop_delta": 0.25,
    "window_lock_before_start_minutes": 90,
    "min_cycle_end_temp_c": 8.2,
    "fine_shift_tuning_enabled": True,
    "comfort_target_temp_c": 21.0,
    "comfort_dhw_enabled": False,
    "comfort_dhw_temp_c": 45,
    "comfort_dhw_auto_on_utc": None,
    "comfort_boost_enabled": False,
    "comfort_normal_lead_k": 1.8,
    "comfort_normal_min_lwt_c": 24.8,
    "comfort_normal_max_lwt_c": 39.5,
    "comfort_boost_lwt_c": 39.5,
    "comfort_ramp_mode": "eco",
    "comfort_arrival_target_utc": None,
    "comfort_pre_arrival_hold_c": None,
    "comfort_low_load_night_pause_enabled": True,
    "comfort_night_sched_enabled": False,
    "comfort_night_sched_mode": "auto",
    "comfort_night_sched_temp_c": 17.0,
    "comfort_night_sched_start": "22:30",
    "comfort_night_sched_end": "06:30",
    "comfort_base_shift_k": -5,
    "comfort_trim_cooldown_minutes": 180,
    "comfort_bticino_force_on_temp_c": 26.0,
    "comfort_solar_pause_enabled": True,
    "comfort_solar_pause_delta_c": 0.5,
    "comfort_solar_pause_exit_delta_c": 0.1,
    "comfort_solar_pause_min_minutes": 45,
    "comfort_solar_gf_stop_delta_k": 8.5,
    "comfort_night_eco_enabled": True,
    "comfort_night_eco_delta_c": 0.8,
    "comfort_night_eco_start": "22:30",
    "comfort_night_eco_end": "06:30",
    "comfort_day_preheat_enabled": True,
    "comfort_day_preheat_delta_c": 0.3,
    "comfort_dhw_pre_evening_enabled": True,
    "cron_comfort_startup_minutes": 3,
    "comfort_startup_hours": 5,
    "cron_comfort_steady_minutes": 5,
    "cron_summer_minutes": 15,
    "summer_dhw_temp_c": 45,
    "legionella_enabled": True,
    "legionella_night_hour": 3,
    "legionella_window_start_hhmm": "22:30",
    "legionella_window_end_hhmm": "05:40",
    "legionella_start_window_minutes": 45,
    "legionella_comfort_first_night_delay_hours": 24,
    "legionella_interval_days": 7,
    "legionella_idle_days_trigger": 5,
    "legionella_trigger1_min_dhw_c": 44.0,
    "legionella_target_temp_c": 60,
    "legionella_max_runtime_min": 150,
    "legionella_stall_minutes": 45,
    "defrost_clean_finish_enabled": True,
    "defrost_clean_finish_min_age_min": 30,
    "defrost_clean_finish_max_wait_min": 20,
    "defrost_clean_finish_oat_max_c": 5.0,
}

DEFAULT_STATE: dict[str, Any] = {
    "state": "DISABLED",
    "active_mode_profile": "away_antifrost",
    "state_since_utc": None,
    "below_threshold_since_utc": None,
    "cycle_started_utc": None,
    "cycle_is_emergency": False,
    "drain_started_utc": None,
    "last_eval_utc": None,
    "last_action_utc": None,
    "last_action_reason": "In attesa di attivazione dalla PWA",
    "indoor_slope_c_per_h": 0.0,
    "calculated_target_lwt_c": 23.5,
    "calculated_pdc_setpoint_c": 13,
    "target_pdc_setpoint_c": 13,
    "calculated_curve_shift": 0,
    "base_window_end_local": None,
    "soft_start_last_step_utc": None,
    "current_cron_interval_min": 5,
    "defrost_detected_today": 0,
    "cycle_defrost_episodes": 0,
    "prev_phase_was_defrost": False,
    "last_defrost_ended_utc": None,
    "clean_finish_started_utc": None,
    "cold_evap_minutes_since_defrost": 0.0,
    "prev_heating_tick_utc": None,
    "heating_rod_delta_s": 0,
    "soft_curve_trim_k": 0,
    "soft_curve_last_trim_utc": None,
    "last_grundfos_run_utc": None,
    "last_anti_seize_utc": None,
    "bticino_allow_on_until_utc": None,
    "error_counter_d6": 0,
    "recent_wo1c_events": [],
    "active_window_start_local": None,
    "active_window_end_local": None,
    "weather_deferred_date": None,
    "armed_by_prearm": False,
    "committed_window_date": None,
    "committed_window_start": None,
    "committed_window_end": None,
    "window_postponed_date": None,
    "min_end_temp_extended": False,
    "min_end_ext_count": 0,
    "weather_plan": None,
    "comfort_started_utc": None,
    "comfort_start_temp_c": None,
    "comfort_phase": None,
    "comfort_trim_k": 0,
    "comfort_last_trim_utc": None,
    "comfort_last_curve_write_utc": None,
    "comfort_last_bticino_refresh_utc": None,
    "comfort_target_lwt_c": None,
    "comfort_applied_sp_c": None,
    "comfort_applied_shift_k": None,
    "comfort_last_defrost_utc": None,
    "comfort_last_off_utc": None,
    "comfort_last_shift_dir": 0,
    "comfort_solar_pause_since_utc": None,
    "comfort_solar_gf_paused": False,
    "comfort_solar_gf_reopened_utc": None,
    "comfort_last_pause_exit_utc": None,
    "comfort_last_night_pause_exit_utc": None,
    "comfort_last_day_preheat_utc": None,
    "comfort_v43_trim_migrated": False,
    "comfort_v55_slope_migrated": False,
    "comfort_scheduled_wait_active": False,
    "comfort_scheduled_start_est_utc": None,
    "comfort_low_load_pause_since_utc": None,
    "comfort_night_sched_latched": False,
    "comfort_night_pause_since_utc": None,
    "comfort_night_restarted_utc": None,
    "comfort_night_auto_locked_temp_c": None,
    "comfort_night_optimum_start_active": False,
    "comfort_smart_plan": None,
    "comfort_dhw_pre_evening_active": False,
    "comfort_dhw_pre_evening_date": None,
    "comfort_eta": None,
    "dhw_last_legionella_ok_utc": None,
    "dhw_idle_since_utc": None,
    "legionella_status": "idle",
    "legionella_started_utc": None,
    "legionella_trigger_reason": None,
    "legionella_max_temp_c": None,
    "legionella_last_rise_utc": None,
    "legionella_postponed_until_night_date": None,
    "legionella_scheduled_night_date": None,
    "legionella_last_attempt_date": None,
    "legionella_last_error": None,
    "quota_guard_active": False,
    "api_usage": {
        "date_utc": None,
        "viessmann_reads": 0,
        "viessmann_writes": 0,
        "bticino_reads": 0,
        "bticino_writes": 0,
        "cronjob_patches": 0,
        "github_runs": 0,
        "recent_events": [],
    },
}


def _get_rome_tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Rome")
    except Exception:
        return timezone(timedelta(hours=1))


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as e:
            logger.warning("Errore lettura autopilot_config.json: %s", e)
    return cfg


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return merged


def load_state() -> dict[str, Any]:
    st = dict(DEFAULT_STATE)
    if STATE_FILE.exists():
        try:
            loaded = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                st.update(loaded)
        except Exception as e:
            logger.warning("Errore lettura autopilot_state.json: %s", e)
    return st


def _default_api_usage(today_str: Optional[str] = None) -> dict[str, Any]:
    return {
        "date_utc": today_str or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "viessmann_reads": 0,
        "viessmann_writes": 0,
        "bticino_reads": 0,
        "bticino_writes": 0,
        "cronjob_patches": 0,
        "github_runs": 0,
        "recent_events": [],
    }


def record_api_usage(
    v_reads: int = 0,
    v_writes: int = 0,
    b_reads: int = 0,
    b_writes: int = 0,
    cron_patches: int = 0,
    gh_runs: int = 0,
    event_label: Optional[str] = None,
    state_dict: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Tracks cumulative daily & rolling-24h API reads/writes across Viessmann,
    BTicino/Netatmo, cron-job.org and GitHub Actions inside autopilot_state.json.
    """
    own_state = state_dict is None
    st = state_dict if state_dict is not None else load_state()
    now_utc = datetime.now(timezone.utc)
    today_utc = now_utc.strftime("%Y-%m-%d")

    usage = st.get("api_usage")
    if not isinstance(usage, dict):
        usage = _default_api_usage(today_utc)
    elif usage.get("date_utc") != today_utc:
        prev_events = usage.get("recent_events") if isinstance(usage.get("recent_events"), list) else []
        usage = _default_api_usage(today_utc)
        usage["recent_events"] = prev_events

    usage["viessmann_reads"] = int(usage.get("viessmann_reads") or 0) + int(v_reads)
    usage["viessmann_writes"] = int(usage.get("viessmann_writes") or 0) + int(v_writes)
    usage["bticino_reads"] = int(usage.get("bticino_reads") or 0) + int(b_reads)
    usage["bticino_writes"] = int(usage.get("bticino_writes") or 0) + int(b_writes)
    usage["cronjob_patches"] = int(usage.get("cronjob_patches") or 0) + int(cron_patches)
    usage["github_runs"] = int(usage.get("github_runs") or 0) + int(gh_runs)

    cutoff_24h = now_utc - timedelta(hours=24)
    cleaned_events: list[dict[str, Any]] = []
    for ev in usage.get("recent_events") or []:
        if not isinstance(ev, dict):
            continue
        dt = _parse_iso(ev.get("ts"))
        if dt is not None and dt >= cutoff_24h:
            cleaned_events.append(ev)

    if any((v_reads, v_writes, b_reads, b_writes, cron_patches, gh_runs)):
        evt: dict[str, Any] = {"ts": now_utc.isoformat(), "lbl": event_label or "api"}
        if v_reads:
            evt["vr"] = int(v_reads)
        if v_writes:
            evt["vw"] = int(v_writes)
        if b_reads:
            evt["br"] = int(b_reads)
        if b_writes:
            evt["bw"] = int(b_writes)
        if cron_patches:
            evt["cp"] = int(cron_patches)
        if gh_runs:
            evt["gh"] = int(gh_runs)
        cleaned_events.append(evt)

    if len(cleaned_events) > 1600:
        cleaned_events = cleaned_events[-1600:]
    usage["recent_events"] = cleaned_events
    st["api_usage"] = usage

    if own_state:
        return save_state(st)
    return st


def save_state(st: dict[str, Any]) -> dict[str, Any]:
    merged = dict(DEFAULT_STATE)
    merged.update(st)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return merged


def _parse_iso(ts_str: Optional[str]) -> Optional[datetime]:
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(ts_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _load_recent_samples(limit: int = 80) -> list[dict[str, Any]]:
    cloud_file = Config.DATA_DIR / "cloud_telemetry.jsonl"
    if not cloud_file.exists():
        return []
    try:
        lines = [ln.strip() for ln in cloud_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        out = []
        for ln in lines[-limit:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
        return out
    except Exception:
        return []


def compute_indoor_derivative(samples: list[dict[str, Any]], window_hours: float = 3.0) -> float:
    """Computes least-squares linear slope (degC/h) of indoor temperature over the last window_hours."""
    pts: list[tuple[float, float]] = []
    now_ref: Optional[datetime] = None
    parsed = []
    for s in samples:
        dt = _parse_iso(s.get("timestamp_utc"))
        t_in = s.get("indoor_temp_bticino_c")
        if dt is not None and t_in is not None:
            parsed.append((dt, float(t_in)))

    if len(parsed) < 2:
        return 0.0

    parsed.sort(key=lambda x: x[0])
    now_ref = parsed[-1][0]
    cutoff = now_ref - timedelta(hours=window_hours)
    window_pts = [(dt, val) for dt, val in parsed if dt >= cutoff]
    if len(window_pts) < 2:
        window_pts = parsed[-2:]

    t0 = window_pts[0][0]
    xs = [(dt - t0).total_seconds() / 3600.0 for dt, _ in window_pts]
    ys = [val for _, val in window_pts]
    if xs[-1] - xs[0] < 0.25:
        return 0.0

    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom <= 1e-9:
        return 0.0
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom
    return round(slope, 3)


def _compute_daily_diagnostics(samples: list[dict[str, Any]], rome_tz) -> tuple[int, int]:
    """Counts distinct defrost episodes and backup heatingRod delta seconds for the current local day."""
    if not samples:
        return 0, 0
    today_local = datetime.now(rome_tz).date()
    defrost_episodes = 0
    prev_was_defrost = False
    rod_vals: list[int] = []
    for s in samples:
        dt = _parse_iso(s.get("timestamp_utc"))
        if not dt or dt.astimezone(rome_tz).date() != today_local:
            continue
        phase = str(s.get("compressor_phase") or "").lower()
        is_def = "defrost" in phase
        if is_def and not prev_was_defrost:
            defrost_episodes += 1
        prev_was_defrost = is_def
        r1 = s.get("heating_rod_level1_s")
        r2 = s.get("heating_rod_level2_s")
        if r1 is not None or r2 is not None:
            rod_vals.append(int(r1 or 0) + int(r2 or 0))
    rod_delta = max(0, rod_vals[-1] - rod_vals[0]) if len(rod_vals) >= 2 else 0
    return defrost_episodes, rod_delta


def _decode_wo1c_logbook(entries: Any) -> list[dict[str, Any]]:
    """
    Translates Vitotronic WO1C internal actor state transitions into readable labels.
    Note: ViCare cloud maps numeric internal actor transition IDs to misleading inverter enum strings
    even on normal shutdowns/defrosts; hardware faults are tracked via error_counter_d6.
    """
    if not isinstance(entries, list):
        return []
    actor_map = {
        "VERDICHTER1": "Compressore",
        "SEK_PUMPE1": "Circolatore IDU (Acqua)",
        "PRIMAERQUELLE1": "Ventola ODU (Evaporatore)",
        "KAELTEKR_UMKEHR": "Valvola 4-Vie Defrost",
        "HEIZSTAB1": "Resistenza S1",
        "HEIZSTAB2": "Resistenza S2",
    }
    out: list[dict[str, Any]] = []
    for item in entries[:6]:
        if not isinstance(item, dict):
            continue
        actor_raw = str(item.get("actor") or "")
        status_val = item.get("status")
        actor_label = actor_map.get(actor_raw, actor_raw or "WO1C")
        if actor_raw == "KAELTEKR_UMKEHR":
            desc = "Inversione Defrost ON" if status_val else "Fine Defrost -> Riscald."
        elif actor_raw == "SEK_PUMPE1":
            desc = f"Pompa IDU -> {status_val}%" if status_val is not None else "Cambio stato Pompa IDU"
        elif actor_raw == "PRIMAERQUELLE1":
            desc = f"Ventola ODU -> {status_val}%" if status_val is not None else "Cambio stato Ventola ODU"
        elif actor_raw == "VERDICHTER1":
            desc = "Compressore ON" if status_val else "Arresto / Pausa Compressore"
        else:
            desc = f"Stato={status_val}"
        out.append({
            "ts": str(item.get("timestamp") or ""),
            "actor": actor_label,
            "desc": desc,
            "info_s": item.get("additionalInfo"),
        })
    return out


def _hhmm_to_minutes(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _round_hhmm_10m(hhmm: str, round_up: bool = False) -> str:
    m = _hhmm_to_minutes(hhmm)
    m = ((m + 9) // 10) * 10 if round_up else (m // 10) * 10
    m = max(0, min(23 * 60 + 50, m))
    return f"{m // 60:02d}:{m % 60:02d}"


def _is_in_cop_window(
    local_dt: datetime,
    cfg: dict[str, Any],
    start_override: Optional[str] = None,
    end_override: Optional[str] = None,
) -> bool:
    cur_min = local_dt.hour * 60 + local_dt.minute
    start_min = _hhmm_to_minutes(str(start_override or cfg.get("cop_window_start", "11:00")))
    end_min = _hhmm_to_minutes(str(end_override or cfg.get("cop_window_end", "16:00")))
    return start_min <= cur_min <= end_min


def _is_past_cop_window_end(
    local_dt: datetime,
    cfg: dict[str, Any],
    end_override: Optional[str] = None,
) -> bool:
    cur_min = local_dt.hour * 60 + local_dt.minute
    end_min = _hhmm_to_minutes(str(end_override or cfg.get("cop_window_end", "16:00")))
    return cur_min >= end_min


def update_cronjob_frequency(interval_min: int) -> tuple[bool, str]:
    """Updates cron-job.org polling interval dynamically via REST PATCH API."""
    api_key = os.environ.get("CRONJOB_API_KEY", "").strip()
    job_id = os.environ.get("CRONJOB_ID", "").strip()
    if not api_key or not job_id:
        return False, "CRONJOB_API_KEY o CRONJOB_ID non configurati nei secrets."

    step = max(1, min(60, int(interval_min)))
    if step == 1:
        minutes = [-1]
    elif step >= 60:
        minutes = [0]
    else:
        minutes = list(range(0, 60, step))
    url = f"https://api.cron-job.org/jobs/{job_id}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "job": {
            "schedule": {
                "timezone": "Europe/Rome",
                "expiresAt": 0,
                "hours": [-1],
                "minutes": minutes,
                "mdays": [-1],
                "months": [-1],
                "wdays": [-1],
            }
        }
    }
    try:
        resp = requests.patch(url, headers=headers, json=payload, timeout=15)
        if resp.status_code == 200:
            logger.info("Frequenza cron-job.org aggiornata dinamicamente a ogni %d minuti.", step)
            return True, f"cron-job.org aggiornato a ogni {step} min"
        return False, f"cron-job.org HTTP {resp.status_code}: {resp.text}"
    except Exception as exc:
        return False, str(exc)


def test_cronjob_secrets(verify_2m_roundtrip: bool = False) -> tuple[bool, str]:
    """
    Verifies CRONJOB_API_KEY and CRONJOB_ID against cron-job.org REST API.
    When verify_2m_roundtrip=True, writes 2-minute intervals ([0,2,4...58]),
    reads back to confirm all 30 slots, and ALWAYS restores the original
    schedule inside a finally block.
    """
    api_key = os.environ.get("CRONJOB_API_KEY", "").strip()
    job_id = os.environ.get("CRONJOB_ID", "").strip()
    if not api_key and not job_id:
        return False, "Mancano entrambi i GitHub Secrets: CRONJOB_API_KEY e CRONJOB_ID."
    if not api_key:
        return False, "Manca il GitHub Secret CRONJOB_API_KEY (o è vuoto)."
    if not job_id:
        return False, "Manca il GitHub Secret CRONJOB_ID (o è vuoto)."
    if not job_id.isdigit():
        return False, f"CRONJOB_ID non è numerico (lunghezza {len(job_id)}): inserire solo le cifre dell'ID job."

    url = f"https://api.cron-job.org/jobs/{job_id}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    def _extract_details(payload: dict[str, Any]) -> dict[str, Any]:
        det = payload.get("jobDetails", {}) if isinstance(payload, dict) else {}
        if isinstance(det, list):
            det = det[0] if det else {}
        return det if isinstance(det, dict) else {}

    def _fmt_mins(mins: list[Any]) -> str:
        return ",".join(str(m) for m in mins[:6]) + ("..." if len(mins) > 6 else "")

    try:
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code == 401:
            return False, "CRONJOB_API_KEY non valida (HTTP 401 Unauthorized)."
        if resp.status_code == 404:
            return False, f"CRONJOB_ID #{job_id} non trovato su questo account (HTTP 404)."
        if resp.status_code != 200:
            return False, f"Errore cron-job.org HTTP {resp.status_code}: {resp.text[:180]}"

        data = resp.json() if resp.text else {}
        details = _extract_details(data)
        enabled = details.get("enabled")
        orig_schedule = dict(details.get("schedule") or {})
        mins = list(orig_schedule.get("minutes") or [])
        mins_txt = _fmt_mins(mins)
        status_txt = "ATTIVO" if enabled else "DISABILITATO"

        if not verify_2m_roundtrip:
            return True, f"Secrets cron-job.org OK! Job #{job_id} ({status_txt}), minuti=[{mins_txt}]"

        restore_schedule = {
            "timezone": orig_schedule.get("timezone", "Europe/Rome"),
            "expiresAt": orig_schedule.get("expiresAt", 0),
            "hours": orig_schedule.get("hours", [-1]),
            "minutes": mins if mins else [0, 15, 30, 45],
            "mdays": orig_schedule.get("mdays", [-1]),
            "months": orig_schedule.get("months", [-1]),
            "wdays": orig_schedule.get("wdays", [-1]),
        }
        test_schedule = dict(restore_schedule)
        test_schedule["minutes"] = list(range(0, 60, 2))

        patched_ok = False
        readback_err: Optional[str] = None
        restore_ok = False
        try:
            p_resp = requests.patch(url, headers=headers, json={"job": {"schedule": test_schedule}}, timeout=15)
            if p_resp.status_code != 200:
                return False, f"Test 2m fallito su PATCH (HTTP {p_resp.status_code}): {p_resp.text[:160]}"
            patched_ok = True

            v_resp = requests.get(url, headers=headers, timeout=15)
            if v_resp.status_code != 200:
                readback_err = f"Read-back GET fallito (HTTP {v_resp.status_code})"
            else:
                v_data = v_resp.json() if v_resp.text else {}
                v_mins = list((_extract_details(v_data).get("schedule") or {}).get("minutes") or [])
                if len(v_mins) != 30 or v_mins[:4] != [0, 2, 4, 6]:
                    readback_err = f"Read-back 2m inatteso: len={len(v_mins)}, primi={v_mins[:6]}"
        finally:
            if patched_ok:
                try:
                    r_resp = requests.patch(url, headers=headers, json={"job": {"schedule": restore_schedule}}, timeout=15)
                    restore_ok = (r_resp.status_code == 200)
                except Exception as rest_exc:
                    logger.error("Errore ripristino schedule originale cron-job.org: %s", rest_exc)

        if readback_err:
            return False, f"{readback_err} (ripristino=[{mins_txt}] {'OK' if restore_ok else 'FALLITO'})"
        if not restore_ok:
            return False, "Scrittura/verifica 2m riuscita, ma ripristino schedule originale fallito!"
        return True, (
            f"Test cambio timer 2m OK! Scritto [0,2,4...58] (30 slot/h), "
            f"letto e verificato OK, ripristinato schedule originale ([{mins_txt}])."
        )
    except Exception as exc:
        return False, f"Errore connessione cron-job.org: {exc}"


def _weekday_code(local_dt: datetime) -> str:
    return ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[local_dt.weekday()]


def _apply_start_heating(
    cfg: dict[str, Any],
    pdc_setpoint: int,
    local_dt: datetime,
    is_emergency: bool,
    active_start_hhmm: Optional[str] = None,
    active_end_hhmm: Optional[str] = None,
    target_shift: Optional[int] = None,
    cur_slope: float = 0.6,
    cur_shift: float = 0.0,
) -> tuple[bool, str]:
    """Starts synchronized BTicino Grundfos + Viessmann PdC heating cycle with hardware fail-safes."""
    b_conn = BTicinoConnector()
    total_dur = int(cfg["max_cycle_minutes"]) + int(cfg["puffer_drain_minutes"])
    ok_b, msg_b = b_conn.set_thermostat_setpoint(
        temp=float(cfg["bticino_force_on_temp_c"]),
        mode="manual",
        duration_minutes=total_dur,
    )
    if not ok_b:
        return False, f"Errore avvio BTicino: {msg_b}"

    v_conn = ViessmannConnector()
    v_conn.connect()
    shift_msg = ""
    if target_shift is not None and int(target_shift) != int(round(float(cur_shift))):
        _, shift_msg = v_conn.set_heating_curve(slope=round(float(cur_slope), 1), shift=int(target_shift))
        shift_msg = f" | {shift_msg}"
    ok_r, msg_r = v_conn.set_reduced_temperature(float(pdc_setpoint))
    ok_n, msg_n = v_conn.set_normal_temperature(float(pdc_setpoint))

    # Align WO1C hardware schedule when emergency or dynamic/extended window differs from static window
    today_code = _weekday_code(local_dt)
    if is_emergency:
        v_conn.set_heating_schedule_simple(
            days=[today_code],
            start="00:00",
            end="24:00",
            mode="reduced",
            clear=False,
        )
    elif active_start_hhmm and active_end_hhmm:
        s10 = _round_hhmm_10m(active_start_hhmm, round_up=False)
        # Always add +10 min buffer on WO1C hardware schedule end (even on static 11:00-16:00)
        # to absorb ~3.5-5 min WO1C internal clock drift (Autopilot stops cleanly at eff_win_end).
        end_buf_min = min(23 * 60 + 50, _hhmm_to_minutes(active_end_hhmm) + 10)
        e10 = _round_hhmm_10m(f"{end_buf_min // 60:02d}:{end_buf_min % 60:02d}", round_up=True)
        if e10 > s10:
            v_conn.set_heating_schedule_simple(
                days=[today_code],
                start=s10,
                end=e10,
                mode="reduced",
                clear=False,
            )

    ok_m, msg_m = v_conn.set_mode("dhwAndHeating")
    return (ok_r and ok_n and ok_m), f"{msg_b} | {msg_r}{shift_msg} | {msg_m}"


def _apply_stop_pdc_keep_drain(cfg: dict[str, Any]) -> tuple[bool, str]:
    """Stops Viessmann compressor (standby) while keeping Grundfos running to drain buffer."""
    v_conn = ViessmannConnector()
    v_conn.connect()
    ok_m, msg_m = v_conn.set_mode("standby")

    b_conn = BTicinoConnector()
    ok_b, msg_b = b_conn.set_thermostat_setpoint(
        temp=float(cfg["bticino_force_on_temp_c"]),
        mode="manual",
        duration_minutes=int(cfg["puffer_drain_minutes"]) + 5,
    )
    return (ok_m and ok_b), f"{msg_m} | {msg_b}"


def _apply_full_idle_shutdown(cfg: dict[str, Any], cur_slope: float = 0.6, cur_shift: float = 0.0) -> tuple[bool, str]:
    """Returns BTicino to frost-guard (hg) and restores Viessmann standby + fail-safe schedule & shift=0."""
    b_conn = BTicinoConnector()
    ok_b, msg_b = b_conn.set_thermostat_mode("hg")

    v_conn = ViessmannConnector()
    v_conn.connect()
    ok_m, msg_m = v_conn.set_mode("standby")
    if int(round(float(cur_shift))) != 0:
        v_conn.set_heating_curve(slope=round(float(cur_slope), 1), shift=0)
    v_conn.set_reduced_temperature(12.0)
    v_conn.set_normal_temperature(12.0)
    # Add +10 min buffer on static fail-safe schedule end to absorb WO1C ~3.5m internal clock drift
    end_idle_min = min(23 * 60 + 50, _hhmm_to_minutes(str(cfg.get("cop_window_end") or "16:00")) + 10)
    end_idle_hhmm = _round_hhmm_10m(f"{end_idle_min // 60:02d}:{end_idle_min % 60:02d}", round_up=True)
    v_conn.set_heating_schedule_simple(
        days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
        start=str(cfg["cop_window_start"]),
        end=end_idle_hhmm,
        mode="reduced",
        clear=False,
    )
    return (ok_b and ok_m), f"{msg_b} | {msg_m}"


def _apply_antifrost_assist_grundfos(cfg: dict[str, Any]) -> tuple[bool, str]:
    """Opens Grundfos for 30 min if hardware frost protection overheated the 150L buffer."""
    b_conn = BTicinoConnector()
    return b_conn.set_thermostat_setpoint(
        temp=float(cfg["bticino_force_on_temp_c"]),
        mode="manual",
        duration_minutes=30,
    )


def _apply_anti_seize_grundfos(cfg: dict[str, Any], duration_minutes: int = 15) -> tuple[bool, str]:
    """Briefly spins Grundfos pump alone (PdC stays in standby) to prevent rotor seizure during long idle spells."""
    b_conn = BTicinoConnector()
    return b_conn.set_thermostat_setpoint(
        temp=float(cfg["bticino_force_on_temp_c"]),
        mode="manual",
        duration_minutes=duration_minutes,
    )


def _clamp_target_lwt(t_in: float, cfg: dict[str, Any], oat: float = 4.0, model: Optional[dict[str, Any]] = None) -> float:
    """
    Computes target buffer LWT. When adaptive_model_apply_targets is enabled (and model is available),
    uses the self-converging physical model instead of a fixed hardcoded T_in + delta_k offset,
    always bounded by user [min_target_lwt_c, max_target_lwt_c].
    """
    if cfg.get("adaptive_model_apply_targets") and model:
        try:
            from scripts.thermal_model import recommend_operating_targets
            rec = recommend_operating_targets(model, float(t_in), float(oat), cfg)
            return float(rec["recommended_target_lwt_c"])
        except Exception:
            pass
    raw = float(t_in) + float(cfg["target_lwt_delta_k"])
    return round(max(float(cfg["min_target_lwt_c"]), min(float(cfg["max_target_lwt_c"]), raw)), 1)


def compute_rolling_24h_viessmann_calls(st: dict[str, Any], now_utc: Optional[datetime] = None) -> int:
    """Sums Viessmann API read+write calls over the rolling 24h window from api_usage."""
    now_ref = now_utc or datetime.now(timezone.utc)
    cutoff = now_ref - timedelta(hours=24)
    usage = st.get("api_usage") if isinstance(st.get("api_usage"), dict) else {}
    events = usage.get("recent_events") if isinstance(usage.get("recent_events"), list) else []
    total_ev = 0
    matched_any = False
    for ev in events:
        if not isinstance(ev, dict):
            continue
        dt = _parse_iso(ev.get("ts"))
        if dt is not None and dt >= cutoff:
            total_ev += int(ev.get("vr") or 0) + int(ev.get("vw") or 0)
            matched_any = True
    if matched_any:
        return total_ev
    return int(usage.get("viessmann_reads") or 0) + int(usage.get("viessmann_writes") or 0)


def compute_recommended_night_temp_c(
    base_target_c: float,
    window_hours: float,
    oat_c: float,
    upcoming_night_min_oat_c: Optional[float] = None,
    next_day_max_oat_c: Optional[float] = None,
    next_day_max_solar_wm2: Optional[float] = None,
    prev_auto_locked_temp_c: Optional[float] = None,
    slope_c_h: Optional[float] = None,
    buf_temp_c: Optional[float] = None,
    next_2h_oat_c: Optional[float] = None,
    prev_optimum_start_active: bool = False,
) -> dict[str, Any]:
    """
    Computes the adaptive recommended night target temperature (v58 -> v70):
      - Clamped to a safe delta of [1.0, 1.5] C below daytime target so:
          * >= 1.0 C avoids short/useless pauses;
          * <= 1.5 C keeps morning gap < 1.6 C (always soft APPROACH, never abrupt PREHEAT_NORMAL).
      - Uses -1.5 C when tomorrow is mild/sunny (>= 4.0 C or >= 150 W/m2), night_min > -2.0 C,
        and estimated natural cooling over the night window is >= 1.15 C.
      - Uses -1.0 C otherwise (mild nights, cool days 2.5..4.0 C, night_min in (-4.0..-2.0], or base <= 15.5 C).
      - Cold-day / frost bypass (v70): returns daytime target (delta=0) when night_min <= -4.0 C,
        live OAT <= -4.0 C, or next_day_max < 2.5 C (avoids humid morning defrost marathons without daytime COP payback).
    """
    base_r = round(float(base_target_c), 1)
    w_h = max(1.0, min(16.0, float(window_hours)))
    night_min = float(upcoming_night_min_oat_c) if upcoming_night_min_oat_c is not None else float(oat_c)
    oat_avg_night = night_min + 1.0
    est_drop = (0.191 / 24.0) * max(2.0, base_r - oat_avg_night) * w_h

    if night_min <= -4.0 or float(oat_c) <= -4.0 or (next_day_max_oat_c is not None and float(next_day_max_oat_c) < 2.5):
        cold_ref = min(night_min, float(oat_c))
        max_part = f", max dom. {float(next_day_max_oat_c):+.1f}°C" if next_day_max_oat_c is not None else ""
        return {
            "target_c": base_r,
            "delta_c": 0.0,
            "est_drop_c": round(est_drop, 2),
            "bypassed_freeze": True,
            "reason": f"❄️ Gelo o giornata rigida (min {cold_ref:+.1f}°C{max_part}): pausa notturna sospesa per evitare defrost e proteggere massetto/tubi.",
        }

    day_mild_or_sunny = (
        (next_day_max_oat_c is not None and float(next_day_max_oat_c) >= 4.0)
        or (next_day_max_solar_wm2 is not None and float(next_day_max_solar_wm2) >= 150.0)
    )
    cold_caution = (night_min <= -2.0) or (next_day_max_oat_c is not None and float(next_day_max_oat_c) < 4.0)
    if base_r <= 15.5 or cold_caution:
        delta = 1.0
    elif day_mild_or_sunny and est_drop >= 1.15:
        delta = 1.5
    else:
        delta = 1.0

    rec_t = max(10.0, round((base_r - delta) * 2.0) / 2.0)
    actual_delta = round(base_r - rec_t, 1)
    if actual_delta >= 1.5:
        reason = f"🤖 Auto -{actual_delta:.1f}°C: domani mite/soleggiato, copre tutta la notte senza picchi al risveglio."
    else:
        reason = f"🤖 Auto -{actual_delta:.1f}°C: decumulo dolce ottimale con ripartenza morbida."
    return {
        "target_c": rec_t,
        "delta_c": actual_delta,
        "est_drop_c": round(est_drop, 2),
        "bypassed_freeze": False,
        "reason": reason,
    }


def compute_night_pause_dhw_target_c(dhw_target_c: int, delta_k: int = 7, floor_c: int = 38) -> int:
    """Lowers DHW setpoint gently during NIGHT_SETBACK_PAUSE (floor 38 C) to prevent empty nocturnal recharges."""
    t = int(round(float(dhw_target_c)))
    return min(t, max(int(floor_c), t - int(delta_k)))


def eval_comfort_custom_night_schedule(
    base_target_c: float,
    t_in_c: Optional[float],
    now_local: datetime,
    cfg: dict[str, Any],
    prev_latched: bool = False,
    prev_phase: Optional[str] = None,
    ramp_mode_eff: str = "eco",
    scheduled_wait_active: bool = False,
    arrival_active_ramp: bool = False,
    oat_c: float = 2.0,
    upcoming_night_min_oat_c: Optional[float] = None,
    next_day_max_oat_c: Optional[float] = None,
    next_day_max_solar_wm2: Optional[float] = None,
    prev_auto_locked_temp_c: Optional[float] = None,
    slope_c_h: Optional[float] = None,
    buf_temp_c: Optional[float] = None,
    next_2h_oat_c: Optional[float] = None,
    prev_optimum_start_active: bool = False,
    morning_solar_avg_wm2: Optional[float] = None,
    dhw_needs_topup: bool = False,
) -> dict[str, Any]:
    """
    Evaluates the user-configurable custom night temperature schedule (v58/v63/v72, default 22:30-06:30, Auto).
      - Opt-in (`comfort_night_sched_enabled`), modes:
          * 'auto': manages BOTH target temp (weather-adaptive -1.0/-1.5 C + freeze bypass) AND the
            optimal 22:30-06:30 window (+ Optimum Start 05:00-06:30 morning pre-start), ignoring stale manual hours.
          * 'manual': uses fixed `comfort_night_sched_temp_c` and custom start/end hours.
      - Never raises target above `base_target_c`.
      - Warm-up guard ("heating up spinto"): bypasses setback whenever the house is in cold recovery
        (scheduled wait, arrival ramp, fast ramp, PREHEAT_NORMAL, or unlatched T_in < base_target - 0.8 C).
      - Latch (`prev_latched`): once engaged while house is warm, stays latched through the night window
        so intentional night cooling never falsely triggers warm-up bypass.
    """
    enabled = bool(cfg.get("comfort_night_sched_enabled", False))
    sched_mode = "manual" if str(cfg.get("comfort_night_sched_mode") or "auto").strip().lower() == "manual" else "auto"
    if sched_mode == "auto":
        # v72: Auto mode owns the optimal night window (22:30-06:30 + Optimum Start 05:00-06:30) regardless of stale manual hours
        start_str = "22:30"
        end_str = "06:30"
    else:
        start_str = str(cfg.get("comfort_night_sched_start") or "22:30")
        end_str = str(cfg.get("comfort_night_sched_end") or "06:30")
    raw_nt = float(cfg.get("comfort_night_sched_temp_c") if cfg.get("comfort_night_sched_temp_c") is not None else 17.0)
    manual_night_t = round(max(10.0, min(23.0, raw_nt)) * 2.0) / 2.0
    base_r = round(float(base_target_c), 1)

    start_m = _safe_hhmm_to_minutes(start_str, 22 * 60 + 30)
    end_m = _safe_hhmm_to_minutes(end_str, 6 * 60 + 30)
    now_m = now_local.hour * 60 + now_local.minute
    if start_m == end_m:
        in_window = False
        window_hours = 0.0
    elif start_m > end_m:
        in_window = (now_m >= start_m) or (now_m < end_m)
        window_hours = ((1440 - start_m) + end_m) / 60.0
    else:
        in_window = (start_m <= now_m < end_m)
        window_hours = (end_m - start_m) / 60.0

    rec = compute_recommended_night_temp_c(
        base_target_c=base_r,
        window_hours=window_hours or 10.0,
        oat_c=oat_c,
        upcoming_night_min_oat_c=upcoming_night_min_oat_c,
        next_day_max_oat_c=next_day_max_oat_c,
        next_day_max_solar_wm2=next_day_max_solar_wm2,
    )

    if sched_mode == "auto":
        # Once latched mid-night, only break lock on real freeze (OAT/min <= -4.0 C or sub-zero day max < 0.0 C),
        # ignoring minor mid-night Open-Meteo daytime-max drift (e.g. +2.6 -> +2.0 C at 01:30).
        night_min_eff = float(upcoming_night_min_oat_c) if upcoming_night_min_oat_c is not None else float(oat_c)
        hard_freeze_break = (
            float(oat_c) <= -4.0
            or night_min_eff <= -4.0
            or (next_day_max_oat_c is not None and float(next_day_max_oat_c) < 0.0)
        )
        should_bypass_freeze = bool(rec["bypassed_freeze"]) and (not prev_latched or hard_freeze_break)
        if should_bypass_freeze:
            return {
                "active": False,
                "latched": False,
                "bypassed_warmup": False,
                "bypassed_freeze": bool(enabled and in_window),
                "optimum_start_active": False,
                "optimum_start_lead_min": 0,
                "in_window": in_window,
                "mode": sched_mode,
                "night_target_c": base_r,
                "auto_locked_temp_c": None,
                "recommended_temp_c": float(rec["target_c"]),
                "recommended_reason": rec["reason"],
                "start_hhmm": start_str,
                "end_hhmm": end_str,
                "reason": rec["reason"] if (enabled and in_window) else None,
            }
        if prev_latched and prev_auto_locked_temp_c is not None:
            locked_cand = min(base_r, max(10.0, round(float(prev_auto_locked_temp_c) * 2.0) / 2.0))
            if 0.1 <= (base_r - locked_cand) <= 1.55:
                eff_night_t = locked_cand
            else:
                eff_night_t = min(base_r, float(rec["target_c"]))
        else:
            eff_night_t = min(base_r, float(rec["target_c"]))
    else:
        eff_night_t = min(base_r, manual_night_t)

    if (not enabled) or (not in_window) or (eff_night_t >= base_r - 0.1):
        return {
            "active": False,
            "latched": False,
            "bypassed_warmup": False,
            "bypassed_freeze": False,
            "optimum_start_active": False,
            "optimum_start_lead_min": 0,
            "in_window": in_window,
            "mode": sched_mode,
            "night_target_c": eff_night_t,
            "auto_locked_temp_c": None,
            "recommended_temp_c": float(rec["target_c"]),
            "recommended_reason": rec["reason"],
            "start_hhmm": start_str,
            "end_hhmm": end_str,
            "reason": None,
        }

    # v72: Optimum Start (Auto mode only) — adaptive morning pre-start in the last 90 min before end_hhmm
    # (05:00-06:30, using Silent Mode tail <=06:00 for gentle slab recovery) based on indoor gap,
    # cooling slope (dT/dt), puffer lag, cloudy/cold morning forecast, and DHW top-up lead (+25m).
    if sched_mode == "auto":
        mins_to_end = (end_m - now_m) % 1440
        if prev_optimum_start_active and 0 < mins_to_end <= 95:
            return {
                "active": False,
                "latched": False,
                "bypassed_warmup": False,
                "bypassed_freeze": False,
                "optimum_start_active": True,
                "optimum_start_lead_min": int(mins_to_end),
                "in_window": True,
                "mode": sched_mode,
                "night_target_c": eff_night_t,
                "auto_locked_temp_c": None,
                "recommended_temp_c": float(rec["target_c"]),
                "recommended_reason": rec["reason"],
                "start_hhmm": start_str,
                "end_hhmm": end_str,
                "reason": f"🌅 Anticipo intelligente attivo (fine fascia {end_str}): preriscaldo dolce verso {base_r:.1f}°C.",
            }
        if prev_latched and (0 < mins_to_end <= 90) and (now_local.hour >= 5) and (t_in_c is not None):
            gap_day = max(0.0, base_r - float(t_in_c))
            drop_rate = max(0.0, -float(slope_c_h)) if slope_c_h is not None else 0.0
            buf_lag_min = (
                max(0.0, min(15.0, (24.0 - float(buf_temp_c)) * 3.0))
                if buf_temp_c is not None else 0.0
            )
            cloudy_morn_min = 20.0 if (morning_solar_avg_wm2 is not None and float(morning_solar_avg_wm2) < 90.0) else 0.0
            cold_morn_min = 15.0 if float(oat_c) <= 2.5 else 0.0
            dhw_lead_min = 25.0 if dhw_needs_topup else 0.0
            should_consider = (gap_day >= 0.65) or (drop_rate >= 0.13) or (dhw_needs_topup and gap_day >= 0.45)
            if should_consider:
                raw_lead = (
                    20.0
                    + 45.0 * max(0.0, gap_day - 0.5)
                    + 100.0 * max(0.0, drop_rate - 0.10)
                    + buf_lag_min
                    + cloudy_morn_min
                    + cold_morn_min
                    + dhw_lead_min
                )
                max_lead = 90.0
                if (
                    not dhw_needs_topup
                    and next_2h_oat_c is not None
                    and float(next_2h_oat_c) >= float(oat_c) + 2.0
                    and (morning_solar_avg_wm2 is None or float(morning_solar_avg_wm2) >= 120.0)
                    and drop_rate < 0.18
                    and gap_day < 1.3
                ):
                    max_lead = 35.0
                lead_min = max(0.0, min(max_lead, raw_lead))
                if lead_min > 0.0 and mins_to_end <= lead_min:
                    extra_tags = ""
                    if dhw_needs_topup:
                        extra_tags += ", +ACS"
                    if cloudy_morn_min > 0.0:
                        extra_tags += ", cielo coperto"
                    return {
                        "active": False,
                        "latched": False,
                        "bypassed_warmup": False,
                        "bypassed_freeze": False,
                        "optimum_start_active": True,
                        "optimum_start_lead_min": int(round(lead_min)),
                        "in_window": True,
                        "mode": sched_mode,
                        "night_target_c": eff_night_t,
                        "auto_locked_temp_c": None,
                        "recommended_temp_c": float(rec["target_c"]),
                        "recommended_reason": rec["reason"],
                        "start_hhmm": start_str,
                        "end_hhmm": end_str,
                        "reason": (
                            f"🌅 Anticipo intelligente (-{int(round(lead_min))}m prima delle {end_str}{extra_tags}): "
                            f"casa {float(t_in_c):.1f}°C (calo {drop_rate:.2f}°C/h), preriscaldo dolce verso {base_r:.1f}°C."
                        ),
                    }

    warmup_bypass = bool(
        scheduled_wait_active
        or arrival_active_ramp
        or ramp_mode_eff == "fast"
        or prev_phase == "PREHEAT_NORMAL"
        or ((not prev_latched) and (t_in_c is not None) and (float(t_in_c) < base_r - 0.8))
    )
    if warmup_bypass:
        t_txt = f"{float(t_in_c):.1f}°C → " if t_in_c is not None else ""
        return {
            "active": False,
            "latched": False,
            "bypassed_warmup": True,
            "bypassed_freeze": False,
            "optimum_start_active": False,
            "optimum_start_lead_min": 0,
            "in_window": True,
            "mode": sched_mode,
            "night_target_c": eff_night_t,
            "auto_locked_temp_c": None,
            "recommended_temp_c": float(rec["target_c"]),
            "recommended_reason": rec["reason"],
            "start_hhmm": start_str,
            "end_hhmm": end_str,
            "reason": f"🔥 Riscaldamento casa fredda in corso ({t_txt}{base_r:.1f}°C): riduzione notturna sospesa fino a regime.",
        }

    mode_lbl = "Auto" if sched_mode == "auto" else "Manuale"
    return {
        "active": True,
        "latched": True,
        "bypassed_warmup": False,
        "bypassed_freeze": False,
        "optimum_start_active": False,
        "optimum_start_lead_min": 0,
        "in_window": True,
        "mode": sched_mode,
        "night_target_c": eff_night_t,
        "auto_locked_temp_c": (eff_night_t if sched_mode == "auto" else None),
        "recommended_temp_c": float(rec["target_c"]),
        "recommended_reason": rec["reason"],
        "start_hhmm": start_str,
        "end_hhmm": end_str,
        "reason": f"🌙 Fascia Notturna {mode_lbl} ({start_str}–{end_str}): obiettivo {eff_night_t:.1f}°C (giorno {base_r:.1f}°C).",
    }


def compute_comfort_smart_target(
    base_target_c: float,
    oat_c: float,
    now_local: datetime,
    cfg: dict[str, Any],
    weather_hourly: Optional[list[dict[str, Any]]] = None,
    oat_bias_c: float = 0.0,
    t_in_c: Optional[float] = None,
    slope_c_h: Optional[float] = None,
) -> dict[str, Any]:
    """
    Computes dynamic weather-aware comfort target adjustments (v51-v53):
      - Night Eco (22:30-06:30 default): lowers target gently (-0.8 C if mild/sunny tomorrow,
        -0.4 C if cloudy/flat) ONLY when OAT > -3.0 C and tomorrow daytime max >= 1.5 C;
        in severe cold or missing weather automatically keeps full base_target_c H24.
      - Gentle Wakeup (first 60 min after comfort_night_eco_end): linearly ramps offset back
        to 0 so 06:35 compressor exit never spikes to 76-88%; auto-bypasses if cold/dropping.
      - Day Preheat (12:30-16:30): adds +0.3 C thermal shift into floor slab when afternoon is
        mild/sunny ahead of a colder night (>= 2 C drop).
      - Universal safety floor >= 10.0 C for any user/parent setpoint.
    """
    base_t = round(float(base_target_c), 1)
    oat_f = float(oat_c)
    rome_tz = now_local.tzinfo or _get_rome_tz()

    try:
        from scripts.weather_planner import _parse_local_hour
    except Exception:
        def _parse_local_hour(ts_local: str, tz) -> Optional[datetime]:
            dt = _parse_iso(ts_local)
            return dt.astimezone(tz) if dt else None

    day_temps: list[float] = []
    day_solars: list[float] = []
    morning_solars: list[float] = []
    night_temps: list[float] = []
    near_2h_temps: list[float] = []
    cur_solar = 0.0
    best_cur_diff = float("inf")
    valid_wx = 0

    for rec in (weather_hourly or []):
        if not isinstance(rec, dict):
            continue
        raw_t = rec.get("temp_raw_c")
        if raw_t is None:
            raw_t = rec.get("temp_c")
        if raw_t is None:
            continue
        dt_loc = _parse_local_hour(str(rec.get("time_local") or ""), rome_tz)
        if dt_loc is None:
            continue
        valid_wx += 1
        t_corr = float(raw_t) + float(oat_bias_c)
        sol = float(rec.get("solar_wm2") or 0.0)
        diff_h = (dt_loc - now_local).total_seconds() / 3600.0
        if abs(diff_h) < best_cur_diff and abs(diff_h) <= 1.5:
            best_cur_diff = abs(diff_h)
            cur_solar = sol
        if 0.5 <= diff_h <= 3.0:
            near_2h_temps.append(t_corr)
        if -1.0 <= diff_h <= 14.0 and 8 <= dt_loc.hour <= 11:
            morning_solars.append(sol)
        if -1.0 <= diff_h <= 24.0 and 9 <= dt_loc.hour <= 17:
            day_temps.append(t_corr)
            day_solars.append(sol)
        if -1.0 <= diff_h <= 18.0 and (dt_loc.hour >= 20 or dt_loc.hour <= 7):
            night_temps.append(t_corr)

    weather_ok = valid_wx >= 6
    next_day_max_oat = round(max(day_temps), 1) if day_temps else None
    next_day_max_solar = round(max(day_solars), 0) if day_solars else None
    morning_solar_avg = round(sum(morning_solars) / len(morning_solars), 0) if morning_solars else None
    upcoming_night_min_oat = round(min(night_temps), 1) if night_temps else None
    next_2h_oat = round(min(near_2h_temps), 1) if near_2h_temps else None

    start_min = _safe_hhmm_to_minutes(str(cfg.get("comfort_night_eco_start") or "22:30"), 22 * 60 + 30)
    end_min = _safe_hhmm_to_minutes(str(cfg.get("comfort_night_eco_end") or "06:30"), 6 * 60 + 30)
    now_min = now_local.hour * 60 + now_local.minute
    if start_min <= end_min:
        in_night_win = (start_min <= now_min < end_min)
    else:
        in_night_win = (now_min >= start_min) or (now_min < end_min)
    in_day_preheat_win = (12 * 60 + 30 <= now_min < 16 * 60 + 30)
    mins_since_end = (now_min - end_min) % 1440

    night_eco_en = bool(cfg.get("comfort_night_eco_enabled", True))
    day_pre_en = bool(cfg.get("comfort_day_preheat_enabled", True))
    delta_eco_cfg = max(0.0, min(2.0, float(cfg.get("comfort_night_eco_delta_c") if cfg.get("comfort_night_eco_delta_c") is not None else 0.8)))
    delta_pre_cfg = max(0.0, min(1.0, float(cfg.get("comfort_day_preheat_delta_c") if cfg.get("comfort_day_preheat_delta_c") is not None else 0.3)))

    regime = "normal"
    offset = 0.0
    reason = "Target standard attivo."

    in_active_warmup = (t_in_c is not None and float(t_in_c) < base_t - 0.4)
    low_load_night_pause_bypass = (
        base_t <= 15.5
        and bool(cfg.get("comfort_low_load_night_pause_enabled", True))
        and oat_f > 0.5
    )

    if night_eco_en and in_night_win and delta_eco_cfg > 0.0:
        if in_active_warmup:
            regime = "normal"
            offset = 0.0
            reason = f"Riscaldamento attivo ({float(t_in_c):.1f}°C → {base_t:.1f}°C): Eco Notte sospeso."
        elif low_load_night_pause_bypass:
            regime = "normal"
            offset = 0.0
            reason = f"Target basso ({base_t:.1f}°C) con pausa notturna programmata: Eco Notte sospeso."
        elif not weather_ok or next_day_max_oat is None:
            regime = "normal"
            offset = 0.0
            reason = "Meteo non disponibile: target pieno mantenuto per sicurezza."
        elif oat_f <= -3.0 or next_day_max_oat < 1.5:
            regime = "night_cold_bypass"
            offset = 0.0
            reason = f"❄️ Gelo intenso / domani freddo ({next_day_max_oat:+.1f}°C): Eco Notte disattivato, casa tenuta piena."
        else:
            delta_day_night = next_day_max_oat - oat_f
            max_sol = float(next_day_max_solar or 0.0)
            if next_day_max_oat >= 2.5 and (delta_day_night >= 2.0 or max_sol >= 120.0):
                regime = "night_eco"
                offset = -delta_eco_cfg
                reason = f"🌙 Eco Notte pieno ({offset:+.1f}°C): domani attesi {next_day_max_oat:+.1f}°C / {max_sol:.0f} W/m²."
            else:
                regime = "night_eco_mild"
                offset = -round(delta_eco_cfg * 0.5, 1)
                reason = f"🌙 Eco Notte dolce ({offset:+.1f}°C): domani nuvoloso/fresco ({next_day_max_oat:+.1f}°C)."
    elif night_eco_en and (not in_night_win) and delta_eco_cfg > 0.0 and (0 <= mins_since_end < 60):
        cold_or_steep_bypass = (
            in_active_warmup
            or low_load_night_pause_bypass
            or (t_in_c is not None and float(t_in_c) <= base_t - 1.2)
            or (slope_c_h is not None and float(slope_c_h) <= -0.30)
        )
        if weather_ok and next_day_max_oat is not None and (oat_f > -3.0) and (next_day_max_oat >= 1.5) and not cold_or_steep_bypass:
            delta_day_night = next_day_max_oat - oat_f
            max_sol = float(next_day_max_solar or 0.0)
            night_off = -delta_eco_cfg if (next_day_max_oat >= 2.5 and (delta_day_night >= 2.0 or max_sol >= 120.0)) else -round(delta_eco_cfg * 0.5, 1)
            frac = max(0.0, 1.0 - (mins_since_end / 60.0))
            ramp_off = round(night_off * frac, 1)
            if ramp_off < 0.0:
                regime = "night_eco_wakeup"
                offset = ramp_off
                reason = f"🌅 Risveglio dolce da Eco Notte ({offset:+.1f}°C): rientro graduale verso {base_t:.1f}°C senza picchi compressore."
    elif day_pre_en and in_day_preheat_win and delta_pre_cfg > 0.0:
        if (
            weather_ok
            and (oat_f >= 3.0 or (cur_solar >= 150.0 and oat_f >= 1.5))
            and upcoming_night_min_oat is not None
            and upcoming_night_min_oat <= oat_f - 2.0
        ):
            regime = "day_preheat"
            offset = +round(delta_pre_cfg, 1)
            reason = f"☀️ Pre-carica diurna ({offset:+.1f}°C): accumulo calore al sole prima della notte ({upcoming_night_min_oat:+.1f}°C)."

    eff_t = round(base_t + offset, 1)
    if regime in ("night_eco", "night_eco_mild", "night_eco_wakeup"):
        eff_t = max(min(base_t, 10.0), eff_t)
    offset = round(eff_t - base_t, 1)

    return {
        "base_target_c": base_t,
        "effective_target_c": eff_t,
        "offset_c": offset,
        "regime": regime,
        "reason": reason,
        "weather_ok": weather_ok,
        "next_day_max_oat_c": next_day_max_oat,
        "next_day_max_solar_wm2": next_day_max_solar,
        "morning_solar_avg_wm2": morning_solar_avg,
        "upcoming_night_min_oat_c": upcoming_night_min_oat,
        "next_2h_oat_c": next_2h_oat,
        "cur_solar_wm2": round(cur_solar, 0),
        "in_night_window": in_night_win,
        "in_day_preheat_window": in_day_preheat_win,
    }


def compute_comfort_desired_shift(
    t_in_c: float,
    target_temp_c: float,
    oat_c: float,
    cfg: dict[str, Any],
    trim_k: int = 0,
    slope: float = 0.6,
    live_lwt_c: Optional[float] = None,
    live_buf_c: Optional[float] = None,
    current_shift: Optional[int] = None,
    prev_phase: Optional[str] = None,
    solar_pause_elapsed_min: Optional[float] = None,
    overheat_ref_target_c: Optional[float] = None,
    slope_c_h: Optional[float] = None,
    next_2h_oat_c: Optional[float] = None,
    post_night_pause_soft: bool = False,
) -> tuple[str, int, float, int]:
    """
    Computes the continuous physics-based Comfort H24 curve target (v55):
      - Equilibrium law (zero manual neighbors toggle, calibrated 06-20/12 without neighbors):
          LWT_eq(T_tgt, OAT) = T_tgt + 0.76 * max(0, T_tgt - OAT) - 0.45 + trim_k
        using exact decimal T_tgt (-0.45 K for WO1C BUF_top steady offset, plus self-learning trim_k).
      - PREHEAT_NORMAL (gap > 1.6 C, hysteresis 1.8 C from APPROACH):
          * ramp_mode='eco' (default): defrost-aware ceiling (~36.0-37.2 C in -2..+6 C wet zone), tapering up outside.
          * ramp_mode='fast': full ceiling up to comfort_normal_max_lwt_c (<= 40.0 C).
      - APPROACH & MAINTAIN (gap <= 1.6 C): OAT-aware continuous proportional law:
          gain = clamp(3.0 + 0.08 * max(0, 4.0 - OAT), 2.8, 3.4) K/C
          max_extra = +3.8 K in wet frost zone (-2.0..+3.5 C), or +4.8 K in fast mode when gap > 0.6 C,
                      tapering smoothly up to +4.8 K outside frost zone
          LWT_des = min(normal_max, LWT_eq + min(max_extra, gain * max(0.0, gap)))
      - OVERHEAT_PAUSE (Solar Pause, enter +0.5 C, exit +0.1 C or predictive / cold puffer after 45m):
        pauses floor heating (dhw if DHW ON, else standby) and stops Grundfos after puffer drain.
    Returns (phase, sp_int, actual_lwt_c, shift_int).
    """
    t_tgt = float(target_temp_c)
    t_in = float(t_in_c)
    sp_int = max(14, min(26, int(math.floor(t_tgt + 0.5))))
    normal_max = min(40.0, max(32.0, float(cfg.get("comfort_normal_max_lwt_c", 39.5))))
    min_floor = max(22.0, min(normal_max, float(cfg.get("comfort_normal_min_lwt_c", 24.8))))
    ramp_mode = str(cfg.get("comfort_ramp_mode") or "eco").lower()
    if ramp_mode not in ("eco", "fast"):
        ramp_mode = "eco"

    lwt_eq_raw = t_tgt + 0.76 * max(0.0, t_tgt - float(oat_c)) - 0.45 + float(trim_k)
    lwt_maint_des = max(min_floor, min(normal_max, lwt_eq_raw))

    def _solve_shift(desired_val: float, prefer_up: bool = False) -> tuple[int, float]:
        best_sh = None
        best_l = None
        best_err = float("inf")
        fallback_sh = None
        fallback_l = None
        for sh in range(-12, 10):
            cand_lwt = compute_wo1c_lwt(oat_c, float(sp_int), slope, float(sh))
            if cand_lwt > 40.05:
                continue
            if fallback_sh is None or cand_lwt > fallback_l:
                fallback_sh = sh
                fallback_l = cand_lwt
            if cand_lwt < min_floor - 0.05:
                continue
            err = abs(cand_lwt - desired_val)
            if prefer_up and current_shift is not None and sh > current_shift and cand_lwt >= desired_val - 0.3:
                err -= 0.05
            if err < best_err:
                best_err = err
                best_sh = sh
                best_l = cand_lwt
        if best_sh is None:
            if fallback_sh is not None:
                return int(fallback_sh), float(fallback_l)
            best_sh = -12
            best_l = compute_wo1c_lwt(oat_c, float(sp_int), slope, -12.0)
        return int(best_sh), float(best_l)

    gap = t_tgt - t_in
    maint_shift, lwt_maint = _solve_shift(lwt_maint_des)
    full_ceiling_lwt = min(normal_max, max(lwt_maint + 2.0, 34.0, t_in + 24.0))
    if ramp_mode == "fast":
        normal_ceiling_lwt = full_ceiling_lwt
    else:
        oat_f_cap = float(oat_c)
        eco_base = (
            min(36.5, max(lwt_maint_des + 5.5, 36.0))
            if gap <= 3.5
            else min(37.2, max(lwt_maint_des + 6.0, 36.2))
        )
        if -2.0 <= oat_f_cap <= 6.0:
            eco_cap = eco_base
        elif oat_f_cap > 6.0:
            eco_cap = eco_base + 0.5 * (oat_f_cap - 6.0)
        else:
            eco_cap = eco_base + 0.5 * (-2.0 - oat_f_cap)
        # Always guarantee >= +3.5 K headroom above equilibrium so eco ramp never stalls near target
        eco_cap = max(lwt_maint_des + 3.5, eco_cap)
        normal_ceiling_lwt = max(min_floor, min(full_ceiling_lwt, eco_cap))

    solar_en = bool(cfg.get("comfort_solar_pause_enabled", True))
    pause_enter_delta = (
        float(cfg.get("comfort_solar_pause_delta_c") if cfg.get("comfort_solar_pause_delta_c") is not None else 0.5)
        if solar_en else 1.8
    )
    pause_exit_delta = (
        float(cfg.get("comfort_solar_pause_exit_delta_c") if cfg.get("comfort_solar_pause_exit_delta_c") is not None else 0.1)
        if solar_en else 0.8
    )
    pause_min_min = float(cfg.get("comfort_solar_pause_min_minutes") if cfg.get("comfort_solar_pause_min_minutes") is not None else 45.0)

    ov_ref = max(t_tgt, float(overheat_ref_target_c)) if overheat_ref_target_c is not None else t_tgt
    if t_in >= ov_ref + pause_enter_delta:
        return "OVERHEAT_PAUSE", sp_int, round(lwt_maint, 1), maint_shift
    if prev_phase == "OVERHEAT_PAUSE":
        exit_ref = t_tgt
        min_hold_ok = (solar_pause_elapsed_min is None) or (float(solar_pause_elapsed_min) >= pause_min_min)
        slope_neg = min(0.0, float(slope_c_h)) if slope_c_h is not None else 0.0
        buf_def = max(0.0, (lwt_maint_des - 2.0) - float(live_buf_c)) if live_buf_c is not None else 0.0
        lead_h = 0.50 + min(0.50, 0.08 * buf_def)
        wx_cooling = (next_2h_oat_c is not None and float(next_2h_oat_c) <= float(oat_c) - 1.5)
        if wx_cooling or float(oat_c) <= 0.0:
            lead_h = min(1.25, lead_h + 0.25)
        t_proj = t_in + slope_neg * lead_h
        predictive_exit = (
            min_hold_ok
            and slope_c_h is not None
            and slope_neg <= -0.15
            and t_in <= exit_ref + 0.45
            and t_proj <= exit_ref + 0.05
        )
        if slope_c_h is None:
            cold_puffer_exit = (
                min_hold_ok
                and live_buf_c is not None
                and float(live_buf_c) <= lwt_maint_des - 5.5
                and t_in <= exit_ref + max(pause_exit_delta, 0.3)
            )
        else:
            cold_puffer_exit = (
                min_hold_ok
                and live_buf_c is not None
                and float(live_buf_c) <= lwt_maint_des - 5.5
                and t_in <= exit_ref + 0.25
                and (slope_neg <= -0.10 or t_in <= exit_ref + 0.15)
            )
        exit_pause = (
            (t_in <= exit_ref - 0.2)
            or (t_in <= exit_ref + pause_exit_delta and min_hold_ok)
            or predictive_exit
            or cold_puffer_exit
        )
        if not exit_pause:
            return "OVERHEAT_PAUSE", sp_int, round(lwt_maint, 1), maint_shift

    approach_enter_gap = 1.8 if prev_phase == "APPROACH" else 1.6
    if gap > approach_enter_gap:
        phase = "PREHEAT_NORMAL"
        desired_lwt = max(min_floor, normal_ceiling_lwt)
    else:
        maintain_exit_gap = 0.45 if prev_phase == "MAINTAIN" else 0.30
        phase = "MAINTAIN" if gap <= maintain_exit_gap else "APPROACH"
        if gap >= 0.0:
            oat_f = float(oat_c)
            approach_gain = min(3.4, max(2.8, 3.0 + 0.08 * max(0.0, 4.0 - oat_f)))
            if post_night_pause_soft and -2.0 <= oat_f <= 5.5 and ramp_mode != "fast":
                approach_max_extra = 1.5
            elif ramp_mode == "fast" and gap > 0.6:
                approach_max_extra = 4.8
            elif -2.0 <= oat_f <= 3.5:
                approach_max_extra = 3.8
            elif oat_f > 3.5:
                approach_max_extra = min(4.8, 3.8 + 0.4 * (oat_f - 3.5))
            else:
                approach_max_extra = min(4.8, 3.8 + 0.4 * (-2.0 - oat_f))
            extra_lwt = min(approach_max_extra, approach_gain * gap)
        else:
            extra_lwt = max(-2.0, 2.0 * gap)
        desired_lwt = max(min_floor, min(normal_max, lwt_maint_des + extra_lwt))

    best_shift, best_lwt = _solve_shift(desired_lwt, prefer_up=(phase == "PREHEAT_NORMAL"))

    if phase == "PREHEAT_NORMAL" and current_shift is not None:
        cur_sh = int(current_shift)
        cur_lwt_target = compute_wo1c_lwt(oat_c, float(sp_int), slope, float(cur_sh))
        if cur_lwt_target <= normal_ceiling_lwt + 0.55:
            if best_shift > cur_sh:
                if desired_lwt < cur_lwt_target + 0.6:
                    best_shift = cur_sh
                    best_lwt = cur_lwt_target
            elif best_shift < cur_sh:
                if desired_lwt > cur_lwt_target - 0.8:
                    best_shift = cur_sh
                    best_lwt = cur_lwt_target
    elif phase in ("APPROACH", "MAINTAIN") and current_shift is not None and prev_phase in ("APPROACH", "MAINTAIN"):
        cur_sh = int(current_shift)
        cur_lwt_target = compute_wo1c_lwt(oat_c, float(sp_int), slope, float(cur_sh))
        deadband = 1.1 if phase == "APPROACH" else 0.85
        if best_shift > cur_sh and desired_lwt < cur_lwt_target + deadband:
            best_shift = cur_sh
            best_lwt = cur_lwt_target
        elif best_shift < cur_sh and desired_lwt > cur_lwt_target - deadband:
            best_shift = cur_sh
            best_lwt = cur_lwt_target

    return phase, sp_int, round(best_lwt, 1), int(best_shift)


def compute_comfort_warmup_eta(
    t_in_c: Optional[float],
    target_temp_c: float,
    oat_c: float = 2.0,
    boost_lwt_c: float = 39.0,
    dhw_temp_c: Optional[float] = None,
    dhw_target_c: float = 45.0,
    started_utc: Optional[str] = None,
    now_utc: Optional[datetime] = None,
    start_temp_c: Optional[float] = None,
    dhw_enabled: bool = True,
    weather_hourly: Optional[list[dict[str, Any]]] = None,
    oat_bias_c: float = 0.0,
    frost_penalty_scale: float = 1.0,
    ramp_mode: str = "eco",
) -> dict[str, Any]:
    """
    Simulates continuous warm-up ETA and Hera electricity cost from current indoor temperature
    to target comfort temperature using calibrated building constants (v55: H_tot=0.265 kW/K,
    k_rad=0.35 kW/K, C_eff=25.0..30.0 kWh/K), Silent Mode 22:00-06:00 cap, eco/fast comparison,
    and optional multi-day hourly Open-Meteo forecast (bias-corrected OAT, wind & frost derating).
    """
    t_now = float(t_in_c) if t_in_c is not None else 8.0
    t_tgt = float(target_temp_c)
    arrival_t = t_tgt - 0.3
    now_ref = now_utc or datetime.now(timezone.utc)
    rome_tz = _get_rome_tz()
    now_local = now_ref.astimezone(rome_tz)
    ramp_mode_used = "fast" if str(ramp_mode or "eco").lower() == "fast" else "eco"
    eff_frost_scale = max(0.85, float(frost_penalty_scale or 1.0))
    hera_eur_per_kwh = 0.27973

    try:
        from scripts.weather_planner import _mixing_ratio_g_kg, _parse_local_hour, _wmo_icon
    except Exception:
        def _parse_local_hour(ts_local: str, tz) -> Optional[datetime]:
            dt = _parse_iso(ts_local)
            return dt.astimezone(tz) if dt else None

        def _wmo_icon(code: Optional[int], solar_wm2: float = 0.0) -> str:
            return "⛅" if solar_wm2 > 20 else "☁️"

        def _mixing_ratio_g_kg(temp_c: float, rh_pct: float, p_hpa: float = 900.0) -> float:
            e = (max(5.0, min(100.0, float(rh_pct))) / 100.0) * 6.112 * math.exp((17.67 * temp_c) / max(30.0, temp_c + 243.5))
            return 621.98 * e / max(100.0, p_hpa - e)

    def _frost_derate(oat_h: float, rh_h: float, precip_h: float, snow_h: float, f_scale: float) -> float:
        t_ev = oat_h - 6.5
        if t_ev < 0.0:
            dw = max(0.0, _mixing_ratio_g_kg(oat_h, rh_h) - _mixing_ratio_g_kg(t_ev, 100.0))
            if -2.0 <= oat_h <= 2.5:
                f_env = 1.25
            elif oat_h > 2.5:
                f_env = max(0.50, 1.25 - 0.25 * (oat_h - 2.5))
            else:
                f_env = max(0.75, 1.25 - 0.06 * (-2.0 - oat_h))
            frost_base = 0.082 * dw * f_env
        else:
            frost_base = 0.0
        if snow_h > 0.0 or (precip_h > 0.0 and oat_h <= 1.2):
            precip_loss = min(0.09, 0.05 * snow_h + 0.025 * min(3.0, precip_h))
        elif precip_h > 0.0 and 1.2 < oat_h <= 3.5:
            precip_loss = min(0.035, 0.012 * precip_h)
        else:
            precip_loss = 0.0
        return min(0.24, max(0.0, float(f_scale)) * (frost_base + precip_loss))

    # Build local hourly lookup and multi-day outlook summary
    hour_map: dict[str, tuple[float, float, float, float, float]] = {}
    daily_buckets: dict[str, list[dict[str, Any]]] = {}
    tail_slots: list[tuple[float, float, float, float, float]] = []
    today_date = now_local.date()

    for rec in (weather_hourly or []):
        if not isinstance(rec, dict):
            continue
        raw_t = rec.get("temp_raw_c")
        if raw_t is None:
            raw_t = rec.get("temp_c")
        if raw_t is None:
            continue
        dt_loc = _parse_local_hour(str(rec.get("time_local") or ""), rome_tz)
        if dt_loc is None:
            continue
        temp_c = float(raw_t) + float(oat_bias_c)
        rh_h = float(rec.get("rh_pct") if rec.get("rh_pct") is not None else 75.0)
        wind_h = float(rec.get("wind_kmh") or 0.0)
        precip_h = float(rec.get("precip_mm") or 0.0)
        snow_h = float(rec.get("snowfall_cm") or 0.0)
        key = dt_loc.strftime("%Y-%m-%d %H")
        tup = (temp_c, rh_h, wind_h, precip_h, snow_h)
        hour_map[key] = tup
        tail_slots.append(tup)
        if dt_loc.date() >= today_date:
            d_str = dt_loc.strftime("%Y-%m-%d")
            daily_buckets.setdefault(d_str, []).append({
                "dt": dt_loc,
                "temp_c": temp_c,
                "rh_pct": rh_h,
                "precip_mm": precip_h,
                "snowfall_cm": snow_h,
                "wmo_code": int(rec.get("wmo_code") or 0),
                "solar_wm2": float(rec.get("solar_wm2") or 0.0),
                "derate": _frost_derate(temp_c, rh_h, precip_h, snow_h, eff_frost_scale),
            })

    weather_used = len(hour_map) >= 6
    if tail_slots:
        tail_n = tail_slots[-24:]
        n_tail = float(len(tail_n))
        tail_fallback = (
            sum(x[0] for x in tail_n) / n_tail,
            sum(x[1] for x in tail_n) / n_tail,
            sum(x[2] for x in tail_n) / n_tail,
            sum(x[3] for x in tail_n) / n_tail,
            sum(x[4] for x in tail_n) / n_tail,
        )
    else:
        tail_fallback = (float(oat_c), 75.0, 0.0, 0.0, 0.0)

    day_names_it = ("Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom")
    daily_outlook: list[dict[str, Any]] = []
    for d_str in sorted(daily_buckets.keys())[:7]:
        items = daily_buckets[d_str]
        d_obj = items[0]["dt"].date()
        if d_obj == today_date:
            d_lbl = "Oggi"
        elif d_obj == today_date + timedelta(days=1):
            d_lbl = "Domani"
        else:
            d_lbl = f"{day_names_it[d_obj.weekday()]} {d_obj.day}/{d_obj.month}"
        mid_item = min(items, key=lambda x: abs(x["dt"].hour - 13))
        daily_outlook.append({
            "date": d_str,
            "day_label": d_lbl,
            "icon": _wmo_icon(mid_item["wmo_code"], mid_item["solar_wm2"]),
            "t_min_c": round(min(x["temp_c"] for x in items), 1),
            "t_max_c": round(max(x["temp_c"] for x in items), 1),
            "frost_hours": sum(1 for x in items if x["derate"] >= 0.08),
        })

    forecast_days_count = len(daily_outlook)

    if t_now >= arrival_t:
        now_lbl = now_local.strftime("%d/%m %H:%M")
        return {
            "at_target": True,
            "hours_min": 0.0,
            "hours_max": 0.0,
            "progress_pct": 100,
            "ready_min_local": now_lbl,
            "ready_max_local": now_lbl,
            "summary": "Casa già in temperatura di comfort",
            "ramp_mode_used": ramp_mode_used,
            "est_cost_eur": 0.0,
            "eco_hours_min": 0.0,
            "eco_hours_max": 0.0,
            "eco_ready_min_local": now_lbl,
            "eco_ready_max_local": now_lbl,
            "eco_cost_eur": 0.0,
            "fast_hours_min": 0.0,
            "fast_hours_max": 0.0,
            "fast_ready_min_local": now_lbl,
            "fast_ready_max_local": now_lbl,
            "fast_cost_eur": 0.0,
            "extra_fast_eur": 0.0,
            "weather_used": weather_used,
            "forecast_days_count": forecast_days_count,
            "oat_min_c": round(float(oat_c), 1),
            "oat_max_c": round(float(oat_c), 1),
            "oat_avg_c": round(float(oat_c), 1),
            "frost_hours": 0.0,
            "daily_outlook": daily_outlook,
        }

    h_tot = 0.265
    k_rad = 0.35
    p_init = max(5.2, min(10.5, 8.2 + 0.35 * float(oat_c)))
    dhw_rem_init = 9.0 if (dhw_enabled and dhw_temp_c is not None and float(dhw_temp_c) < float(dhw_target_c) - 10.0) else 0.0
    boost_cap = min(40.0, max(32.0, float(boost_lwt_c)))

    def _slot_at(h_offset: float) -> tuple[float, float, float, float, float]:
        if not weather_used:
            return (float(oat_c), 75.0, 0.0, 0.0, 0.0)
        key = (now_local + timedelta(hours=h_offset)).strftime("%Y-%m-%d %H")
        s_t, s_rh, s_wind, s_prec, s_snow = hour_map.get(key, tail_fallback)
        if h_offset < 2.0:
            w = max(0.0, min(1.0, h_offset / 2.0))
            s_t = (1.0 - w) * float(oat_c) + w * s_t
        return (s_t, s_rh, s_wind, s_prec, s_snow)

    def _sim(c_eff: float, mode_key: str) -> tuple[float, dict[str, Any]]:
        gap_init = max(0.2, t_tgt - t_now)
        swing_ratio = min(1.0, max(0.0, (gap_init - 0.35) / 2.45))
        c_eff_sim = c_eff * (0.30 + 0.70 * swing_ratio)
        min_app_frac = 0.36 * (1.0 - swing_ratio)
        t = t_now
        h = 0.0
        dt = 0.25
        dhw_rem = dhw_rem_init
        oat_seen: list[float] = []
        frost_steps = 0
        elec_kwh = 0.0
        while t < arrival_t and h < 168.0:
            oat_h, rh_h, wind_h, precip_h, snow_h = _slot_at(h)
            loc_dt = now_local + timedelta(hours=h)
            in_silent = (loc_dt.hour >= 22 or loc_dt.hour < 6)
            f_derate_raw = _frost_derate(oat_h, rh_h, precip_h, snow_h, eff_frost_scale) if weather_used else 0.0
            f_derate = (0.68 * f_derate_raw) if mode_key == "eco" else f_derate_raw
            p_dry = max(5.2, min(10.5, 8.2 + 0.35 * oat_h)) if weather_used else p_init
            p_max_net = p_dry * (1.0 - f_derate)
            if in_silent:
                p_silent = max(4.8, min(7.6, 6.4 + 0.22 * oat_h))
                p_max_net = min(p_max_net, p_silent)
            p_mode_cap = min(p_max_net, 7.2 + 0.18 * oat_h) if mode_key == "eco" else p_max_net
            wind_mult = (1.0 + min(0.15, max(0.0, wind_h - 15.0) * 0.008)) if weather_used else 1.0
            oat_seen.append(oat_h)
            if f_derate_raw >= 0.08:
                frost_steps += 1

            if dhw_rem > 0.0:
                q_dhw = min(dhw_rem, p_max_net * dt)
                dhw_rem -= q_dhw
                elec_kwh += q_dhw / 2.6
            else:
                lwt_maint = max(
                    t_tgt + (h_tot * wind_mult * max(0.0, t_tgt - oat_h)) / k_rad + 1.8,
                    t_tgt + 0.76 * max(0.0, t_tgt - oat_h) - 0.45,
                )
                if mode_key == "eco":
                    lwt_cap = min(boost_cap, max(lwt_maint + 3.0, 36.2 if (-2.0 <= oat_h <= 6.0) else 38.0))
                else:
                    lwt_cap = boost_cap
                gap = t_tgt - t
                if gap > 0.8:
                    lwt = max(lwt_maint, min(lwt_cap, max(34.0, t + 24.0)))
                else:
                    frac = max(min_app_frac, min(1.0, (gap - 0.3) / 0.5))
                    lwt = lwt_maint + frac * max(0.0, lwt_cap - lwt_maint)
                q_floor = max(0.0, k_rad * ((lwt - 1.8) - t))
                q_del = min(p_mode_cap, q_floor)
                q_loss = h_tot * wind_mult * (t - oat_h)
                t += ((q_del - q_loss) * dt) / c_eff_sim
                cop_base = 3.55 + 0.055 * (oat_h - 3.5) - 0.085 * max(0.0, lwt - 31.0)
                high_push = max(0.0, lwt - 36.5) / 3.0
                frost_cop_pen = (0.9 + 0.55 * high_push) * f_derate
                if (-2.0 <= oat_h <= 5.0) and lwt > 36.5:
                    frost_cop_pen += 0.22 * high_push
                cop_step = max(1.9, min(4.2, cop_base - frost_cop_pen))
                elec_kwh += (q_del * dt) / cop_step
            h += dt

        if not oat_seen:
            oat_seen = [float(oat_c)]
        stats = {
            "oat_min_c": round(min(oat_seen), 1),
            "oat_max_c": round(max(oat_seen), 1),
            "oat_avg_c": round(sum(oat_seen) / len(oat_seen), 1),
            "frost_hours": round(frost_steps * dt, 1),
            "cost_eur": round(elec_kwh * hera_eur_per_kwh, 2),
        }
        return round(h, 1), stats

    def _hold_cost_eur(h_start: float, h_end: float) -> float:
        if h_end <= h_start:
            return 0.0
        hh = float(h_start)
        dt_h = 0.25
        e_kwh = 0.0
        while hh < h_end:
            step = min(dt_h, h_end - hh)
            oat_h, rh_h, wind_h, precip_h, snow_h = _slot_at(hh)
            wind_mult = (1.0 + min(0.15, max(0.0, wind_h - 15.0) * 0.008)) if weather_used else 1.0
            f_der = (0.68 * _frost_derate(oat_h, rh_h, precip_h, snow_h, eff_frost_scale)) if weather_used else 0.0
            lwt_m = max(24.8, t_tgt + 0.76 * max(0.0, t_tgt - oat_h) - 0.45)
            q_hold = max(0.0, h_tot * wind_mult * (t_tgt - oat_h))
            cop_m = max(2.1, min(4.2, 3.55 + 0.055 * (oat_h - 3.5) - 0.085 * max(0.0, lwt_m - 31.0) - 0.9 * f_der))
            e_kwh += (q_hold * step) / cop_m
            hh += step
        return round(e_kwh * hera_eur_per_kwh, 2)

    eco_h_min, eco_stats_min = _sim(25.0, "eco")
    eco_h_max_raw, eco_stats_max = _sim(30.0, "eco")
    eco_h_max = max(eco_h_min, eco_h_max_raw)
    eco_ready_min = (now_ref + timedelta(hours=eco_h_min)).astimezone(rome_tz).strftime("%d/%m %H:%M")
    eco_ready_max = (now_ref + timedelta(hours=eco_h_max)).astimezone(rome_tz).strftime("%d/%m %H:%M")

    fast_h_min, fast_stats_min = _sim(25.0, "fast")
    fast_h_max_raw, fast_stats_max = _sim(30.0, "fast")
    fast_h_max = max(fast_h_min, fast_h_max_raw)
    fast_ready_min = (now_ref + timedelta(hours=fast_h_min)).astimezone(rome_tz).strftime("%d/%m %H:%M")
    fast_ready_max = (now_ref + timedelta(hours=fast_h_max)).astimezone(rome_tz).strftime("%d/%m %H:%M")

    # Compare eco vs fast over the common arrival horizon H_cmp = max(eco_h, fast_h)
    h_cmp_min = max(eco_h_min, fast_h_min)
    h_cmp_max = max(eco_h_max, fast_h_max)
    eco_cost_eur = round((
        (eco_stats_min["cost_eur"] + _hold_cost_eur(eco_h_min, h_cmp_min))
        + (eco_stats_max["cost_eur"] + _hold_cost_eur(eco_h_max, h_cmp_max))
    ) / 2.0, 2)
    fast_cost_eur = round((
        (fast_stats_min["cost_eur"] + _hold_cost_eur(fast_h_min, h_cmp_min))
        + (fast_stats_max["cost_eur"] + _hold_cost_eur(fast_h_max, h_cmp_max))
    ) / 2.0, 2)
    extra_fast_eur = round(max(0.0, fast_cost_eur - eco_cost_eur), 2)

    if ramp_mode_used == "fast":
        h_min, h_max, ready_min_loc, ready_max_loc, stats_max, est_cost_eur = (
            fast_h_min, fast_h_max, fast_ready_min, fast_ready_max, fast_stats_max, fast_cost_eur
        )
    else:
        h_min, h_max, ready_min_loc, ready_max_loc, stats_max, est_cost_eur = (
            eco_h_min, eco_h_max, eco_ready_min, eco_ready_max, eco_stats_max, eco_cost_eur
        )

    t_base = float(start_temp_c) if (start_temp_c is not None and float(start_temp_c) < t_now - 0.05) else t_now
    denom = max(0.5, arrival_t - t_base)
    prog = int(max(0, min(99, round(100.0 * (t_now - t_base) / denom))))

    return {
        "at_target": False,
        "hours_min": h_min,
        "hours_max": h_max,
        "progress_pct": prog,
        "ready_min_local": ready_min_loc,
        "ready_max_local": ready_max_loc,
        "summary": f"Circa {int(round(h_min))}–{int(round(h_max))} ore ({ready_min_loc} – {ready_max_loc})",
        "ramp_mode_used": ramp_mode_used,
        "est_cost_eur": est_cost_eur,
        "eco_hours_min": eco_h_min,
        "eco_hours_max": eco_h_max,
        "eco_ready_min_local": eco_ready_min,
        "eco_ready_max_local": eco_ready_max,
        "eco_cost_eur": eco_cost_eur,
        "fast_hours_min": fast_h_min,
        "fast_hours_max": fast_h_max,
        "fast_ready_min_local": fast_ready_min,
        "fast_ready_max_local": fast_ready_max,
        "fast_cost_eur": fast_cost_eur,
        "extra_fast_eur": extra_fast_eur,
        "weather_used": weather_used,
        "forecast_days_count": forecast_days_count,
        "oat_min_c": stats_max["oat_min_c"],
        "oat_max_c": stats_max["oat_max_c"],
        "oat_avg_c": stats_max["oat_avg_c"],
        "frost_hours": stats_max["frost_hours"],
        "daily_outlook": daily_outlook,
    }


def _is_dhw_charging_sample(sample: dict[str, Any]) -> bool:
    """Returns True when the heat pump is actively charging DHW (to avoid false defrost detection on DHW switchover/throttle)."""
    if sample.get("dhw_charging_active") is True:
        return True
    lwt = sample.get("pdc_supply_temp_c")
    ewt = sample.get("pdc_return_temp_c")
    buf = sample.get("buffer_temp_c")
    dhw = sample.get("dhw_storage_temp_c")
    dhw_sp = sample.get("dhw_setpoint_c")
    if lwt is not None and buf is not None and (float(lwt) - float(buf)) >= 8.0 and float(lwt) >= 42.0:
        return True
    if (
        lwt is not None
        and ewt is not None
        and buf is not None
        and (float(buf) - float(lwt)) >= 6.0
        and (float(lwt) - float(ewt)) >= 2.0
        and dhw is not None
        and dhw_sp is not None
        and (float(dhw_sp) - float(dhw)) >= 3.0
    ):
        return True
    return False


def _is_defrost_or_post_defrost_sample(
    sample: dict[str, Any],
    oat: float,
    now_utc: datetime,
    recent_samples: Optional[list[dict[str, Any]]] = None,
) -> bool:
    """
    Detects both explicit defrost (compressor_phase == 'defrost') and hidden/just-ended
    defrosts that fall between 5-min polls (including Silent Mode defrosts):
      1) Excludes active DHW charging / switchover samples so DHW throttling never fakes a defrost.
      2) Thermal inversion at BPHE while compressor runs (mod > 0, LWT < 45 C): LWT - EWT <= 0.5 K.
      3) Hot suction gas from 4-way valve reversal: T_suc - OAT >= 8.0 K while compressor runs.
      4) 4-way valve low-pressure drop while running in warm/steady state: P_hg <= 12.0 bar and LWT >= 18.0 C.
      5) Within <= 10 min vs previous valid non-DHW heating sample:
         a) sharp sudden LWT drop >= 3.0 K, or
         b) BUF drop >= 1.2 K AND T_suc jump >= 4.0 K, or
         c) BUF drop >= 1.5 K AND T_suc jump >= 2.5 K AND (LWT drop >= 0.8 K or mod >= 70%).
    """
    comp_phase_low = str(sample.get("compressor_phase") or "").lower()
    if "defrost" in comp_phase_low:
        return True

    comp_mod = sample.get("compressor_modulation_percent")
    mod_val = float(comp_mod) if comp_mod is not None else 0.0
    comp_active = sample.get("compressor_active")
    is_running = (comp_active == 1) or (mod_val > 0.0)
    if not is_running:
        return False
    is_dhw_cur = _is_dhw_charging_sample(sample)

    lwt = sample.get("pdc_supply_temp_c")
    ewt = sample.get("pdc_return_temp_c")
    tsuc = sample.get("suction_gas_temp_c")
    buf = sample.get("buffer_temp_c")
    phg = sample.get("hot_gas_pressure_bar")

    if mod_val > 0.0 and not is_dhw_cur and lwt is not None and ewt is not None and float(lwt) < 45.0 and (float(lwt) - float(ewt)) <= 0.5:
        return True
    if mod_val > 0.0 and is_dhw_cur and lwt is not None and ewt is not None and float(lwt) < 45.0 and (float(lwt) - float(ewt)) <= 0.0:
        return True
    if tsuc is not None and (float(tsuc) - float(oat)) >= 8.0:
        return True
    if phg is not None and float(phg) <= 12.0 and lwt is not None and float(lwt) >= 18.0:
        return True

    if recent_samples and (lwt is not None or (buf is not None and tsuc is not None)):
        cur_ts = sample.get("timestamp_utc")
        for prev in reversed(recent_samples[:-1] if recent_samples and recent_samples[-1].get("timestamp_utc") == cur_ts else recent_samples):
            if prev.get("viessmann_ok") is False or prev.get("stale_fallback"):
                continue
            p_dt = _parse_iso(prev.get("timestamp_utc"))
            if p_dt is None:
                continue
            age_s = (now_utc - p_dt).total_seconds()
            if age_s <= 0:
                continue
            if age_s > 630.0:
                break
            p_lwt = prev.get("pdc_supply_temp_c")
            p_ewt = prev.get("pdc_return_temp_c")
            p_buf = prev.get("buffer_temp_c")
            p_tsuc = prev.get("suction_gas_temp_c")
            p_ph = str(prev.get("compressor_phase") or "").lower()
            if p_ph == "heating":
                is_dhw_prev = _is_dhw_charging_sample(prev)
                if is_dhw_cur and is_dhw_prev and lwt is not None and buf is not None and (float(lwt) - float(buf)) >= 6.0:
                    if None not in (p_lwt, p_ewt, ewt, p_tsuc, tsuc):
                        dlwt = float(p_lwt) - float(lwt)
                        dewt = float(p_ewt) - float(ewt)
                        dtsuc = float(tsuc) - float(p_tsuc)
                        if 4.0 <= dlwt <= 14.0 and dewt >= 3.0 and dtsuc >= 5.0:
                            return True
                    break
                if is_dhw_cur or is_dhw_prev:
                    break
                if lwt is not None and p_lwt is not None and (float(p_lwt) - float(lwt)) >= 3.0:
                    return True
                if (
                    buf is not None and p_buf is not None
                    and tsuc is not None and p_tsuc is not None
                ):
                    dbuf = float(p_buf) - float(buf)
                    dtsuc = float(tsuc) - float(p_tsuc)
                    dlwt = (float(p_lwt) - float(lwt)) if (lwt is not None and p_lwt is not None) else 0.0
                    if dbuf >= 1.2 and dtsuc >= 4.0:
                        return True
                    if dbuf >= 1.5 and dtsuc >= 2.5 and (dlwt >= 0.8 or mod_val >= 70.0):
                        return True
                break
    return False


def _compute_recent_heating_duty(
    recent_samples: Optional[list[dict[str, Any]]],
    now_utc: datetime,
    window_hours: float = 2.5,
) -> dict[str, Any]:
    """Computes non-DHW compressor heating duty and DHW charge fraction over the trailing window."""
    if not recent_samples:
        return {"n_valid": 0, "heating_duty": None, "dhw_fraction": 0.0}
    cutoff = now_utc - timedelta(hours=window_hours)
    n_total = 0
    n_dhw = 0
    n_comp_heat = 0
    for s in recent_samples:
        if not isinstance(s, dict) or s.get("viessmann_ok") is False or s.get("stale_fallback"):
            continue
        dt = _parse_iso(s.get("timestamp_utc"))
        if dt is None or dt < cutoff or dt > now_utc:
            continue
        n_total += 1
        if _is_dhw_charging_sample(s):
            n_dhw += 1
        elif s.get("compressor_active") == 1:
            n_comp_heat += 1
    n_heat_eligible = n_total - n_dhw
    return {
        "n_valid": n_heat_eligible,
        "heating_duty": (n_comp_heat / float(n_heat_eligible)) if n_heat_eligible > 0 else None,
        "dhw_fraction": (n_dhw / float(n_total)) if n_total > 0 else 0.0,
    }


def _run_comfort_home_tick(
    cfg: dict[str, Any],
    st: dict[str, Any],
    sample: dict[str, Any],
    t_in_f: float,
    oat: float,
    curve_slope: float,
    curve_shift: float,
    slope_c_h: float,
    gf_active: Any,
    now_utc: datetime,
    dry_run: bool,
    recent_samples: Optional[list[dict[str, Any]]] = None,
    now_local: Optional[datetime] = None,
    weather_hourly: Optional[list[dict[str, Any]]] = None,
    oat_bias_c: float = 0.0,
) -> dict[str, Any]:
    """
    Executes one evaluation tick in H24 Comfort Home mode (v51):
      1) Computes weather-aware dynamic target (Night Eco, Day Preheat, Cold Bypass) & Pre-Evening DHW top-up.
      2) Ensures BTicino stays open as pure ON/OFF relay well above room target.
      3) Computes 3-phase climatic curve + Silent-guarded Auto-Trim (+/-1 K, 3h cooldown).
      4) Writes only changed parameters to Viessmann (anti-chatter 20 min cooldown on Shift changes).
    """
    now_iso = now_utc.isoformat()
    if now_local is None:
        now_local = now_utc.astimezone(_get_rome_tz())
    target_t = float(cfg.get("comfort_target_temp_c") or 21.0)
    ramp_mode_cfg = str(cfg.get("comfort_ramp_mode") or "eco").lower()
    if ramp_mode_cfg not in ("eco", "fast"):
        ramp_mode_cfg = "eco"
    cfg_dirty = False
    dhw_enabled = bool(cfg.get("comfort_dhw_enabled", False))
    dhw_target = int(cfg.get("comfort_dhw_temp_c") or 45)
    dhw_auto_triggered = False
    auto_on_raw = cfg.get("comfort_dhw_auto_on_utc")
    if not dhw_enabled and auto_on_raw:
        auto_on_dt = _parse_iso(str(auto_on_raw))
        if auto_on_dt is not None and now_utc >= auto_on_dt:
            dhw_enabled = True
            dhw_auto_triggered = True
            cfg["comfort_dhw_enabled"] = True
            cfg["comfort_dhw_auto_on_utc"] = None
            cfg_dirty = True
    elif dhw_enabled and auto_on_raw:
        cfg["comfort_dhw_auto_on_utc"] = None
        cfg_dirty = True

    # v55: auto-reset fast -> eco once near target
    if ramp_mode_cfg == "fast" and t_in_f >= target_t - 0.5:
        ramp_mode_cfg = "eco"
        cfg["comfort_ramp_mode"] = "eco"
        cfg_dirty = True

    # v55: Scheduled target-arrival orchestration
    arrival_raw = cfg.get("comfort_arrival_target_utc")
    arrival_dt = _parse_iso(str(arrival_raw)) if arrival_raw else None
    pre_hold_raw = cfg.get("comfort_pre_arrival_hold_c")
    pre_hold_c: Optional[float] = None
    if pre_hold_raw is not None:
        try:
            ph = float(pre_hold_raw)
            if 10.0 <= ph <= 25.0 and ph < target_t - 0.5:
                pre_hold_c = ph
        except Exception:
            pre_hold_c = None

    prev_wait_active = bool(st.get("comfort_scheduled_wait_active"))
    scheduled_wait_active = False
    scheduled_standby_pause = False
    scheduled_start_est_utc: Optional[str] = None
    ramp_mode_eff = ramp_mode_cfg
    base_target_eval = target_t
    arrival_active_ramp = False

    if arrival_dt is not None:
        if t_in_f >= target_t - 0.5 or now_utc >= arrival_dt:
            cfg["comfort_arrival_target_utc"] = None
            cfg["comfort_pre_arrival_hold_c"] = None
            if cfg.get("comfort_ramp_mode") == "fast":
                cfg["comfort_ramp_mode"] = "eco"
                ramp_mode_cfg = "eco"
            ramp_mode_eff = ramp_mode_cfg
            arrival_dt = None
            pre_hold_c = None
            cfg_dirty = True
        else:
            hours_left = (arrival_dt - now_utc).total_seconds() / 3600.0
            eta_arr = compute_comfort_warmup_eta(
                t_in_c=t_in_f,
                target_temp_c=target_t,
                oat_c=float(oat),
                boost_lwt_c=float(cfg.get("comfort_normal_max_lwt_c") or 39.5),
                dhw_temp_c=sample.get("dhw_storage_temp_c"),
                dhw_target_c=float(dhw_target),
                now_utc=now_utc,
                dhw_enabled=dhw_enabled,
                weather_hourly=weather_hourly,
                oat_bias_c=oat_bias_c,
                ramp_mode="eco",
            )
            eco_h_min = float(eta_arr.get("eco_hours_min") or eta_arr.get("hours_min") or 0.0)
            eco_h_max = float(eta_arr.get("eco_hours_max") or eta_arr.get("hours_max") or 0.0)
            needed_eco_h = eco_h_max + 2.0
            if hours_left > needed_eco_h and t_in_f > 7.2:
                scheduled_wait_active = True
                scheduled_start_est_utc = (arrival_dt - timedelta(hours=needed_eco_h)).isoformat()
                if pre_hold_c is not None:
                    base_target_eval = pre_hold_c
                else:
                    scheduled_standby_pause = True
            else:
                arrival_active_ramp = True
                if prev_wait_active:
                    st["comfort_start_temp_c"] = t_in_f
                if cfg.get("comfort_pre_arrival_hold_c") is not None:
                    cfg["comfort_pre_arrival_hold_c"] = None
                    cfg_dirty = True
                ramp_mode_eff = "fast" if (hours_left < eco_h_min + 0.5) else "eco"

    st["comfort_scheduled_wait_active"] = scheduled_wait_active
    st["comfort_scheduled_start_est_utc"] = scheduled_start_est_utc
    if cfg_dirty and (not dry_run or dhw_auto_triggered):
        save_config(cfg)

    cfg_eval = dict(cfg)
    cfg_eval["comfort_ramp_mode"] = ramp_mode_eff

    slope_1h = compute_indoor_derivative(recent_samples or [], window_hours=1.25) if recent_samples else float(slope_c_h)
    valid_1h = False
    if recent_samples:
        cutoff_1h = now_utc - timedelta(hours=1.25)
        n_1h = sum(
            1 for rs in recent_samples
            if isinstance(rs, dict)
            and rs.get("indoor_temp_bticino_c") is not None
            and (_parse_iso(rs.get("timestamp_utc")) or datetime.min.replace(tzinfo=timezone.utc)) >= cutoff_1h
        )
        valid_1h = n_1h >= 3
    slope_pause = min(float(slope_c_h), float(slope_1h)) if valid_1h else float(slope_c_h)
    if bool(cfg_eval.get("comfort_night_sched_enabled", False)):
        cfg_eval["comfort_night_eco_enabled"] = False
    smart_plan = compute_comfort_smart_target(
        base_target_c=base_target_eval,
        oat_c=float(oat),
        now_local=now_local,
        cfg=cfg_eval,
        weather_hourly=weather_hourly,
        oat_bias_c=oat_bias_c,
        t_in_c=t_in_f,
        slope_c_h=slope_pause,
    )
    dhw_live = sample.get("dhw_storage_temp_c")
    leg_running = (str(st.get("legionella_status") or "") == "running")
    dhw_needs_morning_topup = bool(
        dhw_enabled
        and not leg_running
        and dhw_live is not None
        and float(dhw_live) <= float(dhw_target) - 3.5
    )
    night_sched = eval_comfort_custom_night_schedule(
        base_target_c=base_target_eval,
        t_in_c=t_in_f,
        now_local=now_local,
        cfg=cfg_eval,
        prev_latched=bool(st.get("comfort_night_sched_latched")),
        prev_phase=st.get("comfort_phase"),
        ramp_mode_eff=ramp_mode_eff,
        scheduled_wait_active=scheduled_wait_active,
        arrival_active_ramp=arrival_active_ramp,
        oat_c=float(oat),
        upcoming_night_min_oat_c=smart_plan.get("upcoming_night_min_oat_c"),
        next_day_max_oat_c=smart_plan.get("next_day_max_oat_c"),
        next_day_max_solar_wm2=smart_plan.get("next_day_max_solar_wm2"),
        prev_auto_locked_temp_c=st.get("comfort_night_auto_locked_temp_c"),
        slope_c_h=slope_pause,
        buf_temp_c=sample.get("buffer_temp_c"),
        next_2h_oat_c=smart_plan.get("next_2h_oat_c"),
        prev_optimum_start_active=bool(st.get("comfort_night_optimum_start_active")),
        morning_solar_avg_wm2=smart_plan.get("morning_solar_avg_wm2"),
        dhw_needs_topup=dhw_needs_morning_topup,
    )
    st["comfort_night_sched_latched"] = bool(night_sched["latched"])
    st["comfort_night_auto_locked_temp_c"] = night_sched.get("auto_locked_temp_c")
    st["comfort_night_optimum_start_active"] = bool(night_sched.get("optimum_start_active"))
    eff_target_t = float(smart_plan["effective_target_c"])
    if night_sched["active"]:
        eff_target_t = float(night_sched["night_target_c"])
        smart_plan["effective_target_c"] = eff_target_t
        smart_plan["offset_c"] = round(eff_target_t - float(base_target_eval), 1)
        smart_plan["regime"] = "night_custom"
        smart_plan["reason"] = night_sched["reason"]
        smart_plan["in_night_window"] = True
    elif night_sched.get("optimum_start_active"):
        smart_plan["regime"] = "night_optimum_start"
        smart_plan["reason"] = night_sched["reason"]
    elif night_sched["bypassed_freeze"]:
        smart_plan["reason"] = night_sched["reason"]
    elif night_sched["bypassed_warmup"]:
        smart_plan["reason"] = night_sched["reason"]
    smart_plan["night_sched_enabled"] = bool(cfg.get("comfort_night_sched_enabled", False))
    smart_plan["night_sched_mode"] = str(night_sched["mode"])
    smart_plan["night_sched_active"] = bool(night_sched["active"])
    smart_plan["night_sched_bypassed_warmup"] = bool(night_sched["bypassed_warmup"])
    smart_plan["night_sched_bypassed_freeze"] = bool(night_sched["bypassed_freeze"])
    smart_plan["night_optimum_start_active"] = bool(night_sched.get("optimum_start_active"))
    smart_plan["night_optimum_start_lead_min"] = int(night_sched.get("optimum_start_lead_min") or 0)
    smart_plan["night_sched_temp_c"] = float(night_sched["night_target_c"])
    smart_plan["night_sched_auto_locked_c"] = night_sched.get("auto_locked_temp_c")
    smart_plan["night_sched_recommended_c"] = float(night_sched["recommended_temp_c"])
    smart_plan["night_sched_start"] = str(night_sched["start_hhmm"])
    smart_plan["night_sched_end"] = str(night_sched["end_hhmm"])

    now_min = now_local.hour * 60 + now_local.minute
    today_str = now_local.strftime("%Y-%m-%d")
    dhw_pre_en = bool(cfg.get("comfort_dhw_pre_evening_enabled", True))
    if dhw_pre_en and dhw_enabled and not leg_running and float(oat) >= 2.0:
        if (
            15 * 60 <= now_min < 16 * 60 + 30
            and st.get("comfort_dhw_pre_evening_date") != today_str
            and dhw_live is not None
            and float(dhw_live) <= float(dhw_target) - 2.5
        ):
            st["comfort_dhw_pre_evening_active"] = True
        if st.get("comfort_dhw_pre_evening_active") and (
            now_min >= 16 * 60 + 45
            or (dhw_live is not None and float(dhw_live) >= float(dhw_target) + 0.5)
        ):
            st["comfort_dhw_pre_evening_active"] = False
            st["comfort_dhw_pre_evening_date"] = today_str
    else:
        st["comfort_dhw_pre_evening_active"] = False

    if dhw_enabled:
        effective_dhw_target = min(50, dhw_target + 2) if st.get("comfort_dhw_pre_evening_active") else dhw_target
    else:
        effective_dhw_target = 10
    force_temp = min(30.0, max(float(cfg.get("comfort_bticino_force_on_temp_c") or 26.0), target_t + 4.0))

    if st.get("state") != "COMFORT_ACTIVE" or not st.get("comfort_started_utc"):
        prev_started = _parse_iso(st.get("comfort_started_utc"))
        prev_start_t = st.get("comfort_start_temp_c")
        keep_start = (
            prev_started is not None
            and (now_utc - prev_started).total_seconds() <= 96 * 3600
            and prev_start_t is not None
            and float(prev_start_t) < t_in_f - 1.0
        )
        st["state"] = "COMFORT_ACTIVE"
        st["state_since_utc"] = now_iso
        if not keep_start:
            st["comfort_started_utc"] = now_iso
            st["comfort_start_temp_c"] = t_in_f
    st["bticino_allow_on_until_utc"] = None

    # 1. One-shot v43 & v55 migrations + self-learning auto-trim
    if not st.get("comfort_v43_trim_migrated"):
        if int(st.get("comfort_trim_k") or 0) <= -2 and st.get("comfort_last_trim_utc") is not None:
            st["comfort_trim_k"] = 0
            st["comfort_last_trim_utc"] = None
        st["comfort_v43_trim_migrated"] = True
    if not st.get("comfort_v55_slope_migrated"):
        cur_trim_v55 = int(st.get("comfort_trim_k") or 0)
        if cur_trim_v55 >= 2:
            st["comfort_trim_k"] = max(0, cur_trim_v55 - 2)
        st["comfort_v55_slope_migrated"] = True

    started_dt = _parse_iso(st.get("comfort_started_utc")) or now_utc
    comfort_uptime_s = (now_utc - started_dt).total_seconds()
    prev_phase = st.get("comfort_phase")

    lwt_live = sample.get("pdc_supply_temp_c")
    buf_live = sample.get("buffer_temp_c")
    comp_active = sample.get("compressor_active")
    active_mode = str(sample.get("active_mode") or "")

    trim_k = int(st.get("comfort_trim_k") or 0)
    hours_running = comfort_uptime_s / 3600.0
    last_trim_dt = _parse_iso(st.get("comfort_last_trim_utc"))
    cooldown_min = float(cfg.get("comfort_trim_cooldown_minutes") or 180)
    trim_cd_ok = (last_trim_dt is None) or ((now_utc - last_trim_dt).total_seconds() / 60.0 >= cooldown_min)
    duty_info = _compute_recent_heating_duty(recent_samples, now_utc, window_hours=2.5)
    if duty_info["n_valid"] >= 4 and duty_info["heating_duty"] is not None:
        h_duty = float(duty_info["heating_duty"])
        comp_was_heating = (h_duty >= 0.40) or (comp_active == 1 and h_duty >= 0.25)
    else:
        comp_was_heating = (comp_active == 1)

    comp_mod_live = float(sample.get("compressor_modulation_percent") or 0.0)
    in_silent_hours = (now_local.hour >= 22 or now_local.hour < 6)
    silent_capped = in_silent_hours and (comp_active == 1) and (comp_mod_live >= 58.0)
    smart_plan["dhw_pre_evening_active"] = bool(st.get("comfort_dhw_pre_evening_active"))
    smart_plan["silent_trim_guard"] = bool(silent_capped)
    smart_plan["ramp_mode_active"] = ramp_mode_eff
    smart_plan["arrival_target_utc"] = arrival_dt.isoformat() if arrival_dt is not None else None
    smart_plan["scheduled_wait_active"] = bool(scheduled_wait_active)
    smart_plan["scheduled_start_est_utc"] = scheduled_start_est_utc
    st["comfort_smart_plan"] = smart_plan

    last_pause_exit_dt = _parse_iso(st.get("comfort_last_pause_exit_utc"))
    in_post_pause_recovery = (
        last_pause_exit_dt is not None
        and (now_utc - last_pause_exit_dt).total_seconds() < 3.0 * 3600.0
    )
    is_dhw_now = _is_dhw_charging_sample(sample)
    last_curve_dt = _parse_iso(st.get("comfort_last_curve_write_utc"))
    trim_ref_t = min(base_target_eval, eff_target_t)
    recent_shift_down = (
        int(st.get("comfort_last_shift_dir") or 0) < 0
        and last_curve_dt is not None
        and (now_utc - last_curve_dt).total_seconds() < 90.0 * 60.0
    )

    if smart_plan.get("regime") == "day_preheat":
        st["comfort_last_day_preheat_utc"] = now_iso
    last_dp_dt = _parse_iso(st.get("comfort_last_day_preheat_utc"))
    in_post_day_preheat = (
        smart_plan.get("regime") != "day_preheat"
        and last_dp_dt is not None
        and (now_utc - last_dp_dt).total_seconds() < 90.0 * 60.0
    )

    if prev_phase not in ("OVERHEAT_PAUSE", "LOW_LOAD_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT") and hours_running >= 1.0 and trim_cd_ok:
        if (
            t_in_f >= max(base_target_eval, eff_target_t) + 0.35
            and slope_c_h >= -0.05
            and comp_active == 1
            and comp_was_heating
            and not is_dhw_now
            and not in_post_day_preheat
            and trim_k > -4
        ):
            trim_k -= 1
            st["comfort_trim_k"] = trim_k
            st["comfort_last_trim_utc"] = now_iso
        elif (
            prev_phase in ("MAINTAIN", "APPROACH")
            and t_in_f <= trim_ref_t - 0.30
            and t_in_f >= trim_ref_t - 1.2
            and comp_was_heating
            and not is_dhw_now
            and not recent_shift_down
            and not silent_capped
            and not in_post_pause_recovery
            and (not valid_1h or slope_1h <= 0.05)
            and slope_c_h <= 0.02
            and active_mode == "dhwAndHeating"
            and duty_info["dhw_fraction"] <= 0.35
            and not (
                buf_live is not None
                and st.get("comfort_target_lwt_c") is not None
                and float(buf_live) < float(st["comfort_target_lwt_c"]) - 3.5
            )
            and trim_k < 4
        ):
            trim_k += 1
            st["comfort_trim_k"] = trim_k
            st["comfort_last_trim_utc"] = now_iso
    is_defrost_now = _is_defrost_or_post_defrost_sample(
        sample=sample,
        oat=float(oat),
        now_utc=now_utc,
        recent_samples=recent_samples,
    )
    if is_defrost_now:
        st["comfort_last_defrost_utc"] = now_iso
    if comp_active != 1:
        st["comfort_last_off_utc"] = now_iso
    last_def_dt = _parse_iso(st.get("comfort_last_defrost_utc"))
    last_off_dt = _parse_iso(st.get("comfort_last_off_utc"))
    in_defrost_or_recovery = is_defrost_now or (
        last_def_dt is not None and (now_utc - last_def_dt).total_seconds() < 15 * 60
    ) or (
        last_off_dt is not None and (now_utc - last_off_dt).total_seconds() < 15 * 60
    )

    solar_pause_dt = _parse_iso(st.get("comfort_solar_pause_since_utc"))
    solar_pause_elapsed_min = (
        (now_utc - solar_pause_dt).total_seconds() / 60.0
        if (prev_phase == "OVERHEAT_PAUSE" and solar_pause_dt is not None)
        else None
    )

    last_np_exit_dt = _parse_iso(st.get("comfort_last_night_pause_exit_utc"))
    post_night_pause_soft = (
        prev_phase in ("NIGHT_SETBACK_PAUSE", "LOW_LOAD_PAUSE")
        or (last_np_exit_dt is not None and (now_utc - last_np_exit_dt).total_seconds() < 90.0 * 60.0)
    )
    live_shift = int(round(float(curve_shift)))
    if scheduled_standby_pause:
        phase = "SCHEDULED_WAIT"
        sp_int = max(14, min(26, int(math.floor(base_target_eval + 0.5))))
        desired_shift = live_shift
        desired_lwt = round(compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)), 1)
    else:
        phase, sp_int, desired_lwt, desired_shift = compute_comfort_desired_shift(
            t_in_c=t_in_f,
            target_temp_c=eff_target_t,
            oat_c=float(oat),
            cfg=cfg_eval,
            trim_k=trim_k,
            slope=float(curve_slope),
            live_lwt_c=float(lwt_live) if lwt_live is not None else None,
            live_buf_c=float(buf_live) if buf_live is not None else None,
            current_shift=live_shift if prev_phase in ("PREHEAT_NORMAL", "APPROACH", "MAINTAIN") else None,
            prev_phase=prev_phase,
            solar_pause_elapsed_min=solar_pause_elapsed_min,
            overheat_ref_target_c=max(base_target_eval, eff_target_t),
            slope_c_h=slope_pause,
            next_2h_oat_c=smart_plan.get("next_2h_oat_c"),
            post_night_pause_soft=post_night_pause_soft,
        )

    # v57.1 + v59 + v70: NIGHT_SETBACK_PAUSE (wide anti-chatter hysteresis + 90m min run + BUF <= 14.0 C freeze guard + OVERHEAT_PAUSE handover)
    night_pause_active = False
    puffer_cold_guard = (buf_live is not None and float(buf_live) <= 14.0)
    night_pause_dt = _parse_iso(st.get("comfort_night_pause_since_utc"))
    handover_from_overheat = False
    if not night_sched["active"]:
        st["comfort_night_restarted_utc"] = None
    elif phase != "SCHEDULED_WAIT":
        if phase == "OVERHEAT_PAUSE":
            night_pause_active = (not puffer_cold_guard) and (t_in_f >= eff_target_t + 0.1)
            if night_pause_active:
                handover_from_overheat = True
                st["comfort_night_restarted_utc"] = None
        elif prev_phase == "NIGHT_SETBACK_PAUSE":
            elapsed_np_min = ((now_utc - night_pause_dt).total_seconds() / 60.0) if night_pause_dt is not None else None
            np_min_hold_ok = (elapsed_np_min is None) or (float(elapsed_np_min) >= 45.0)
            lwt_night_eq = eff_target_t + 0.76 * max(0.0, eff_target_t - float(oat)) - 0.45 + float(trim_k)
            np_buf_def = max(0.0, (lwt_night_eq - 2.0) - float(buf_live)) if buf_live is not None else 0.0
            np_lead_h = 0.50 + min(0.50, 0.08 * np_buf_def)
            np_nx2 = smart_plan.get("next_2h_oat_c")
            if (np_nx2 is not None and float(np_nx2) <= float(oat) - 1.5) or float(oat) <= 0.0:
                np_lead_h = min(1.25, np_lead_h + 0.25)
            np_slope_neg = min(0.0, float(slope_pause))
            np_t_proj = t_in_f + np_slope_neg * np_lead_h
            np_predictive_exit = (
                np_min_hold_ok
                and np_slope_neg <= -0.18
                and t_in_f <= eff_target_t + 0.20
                and np_t_proj <= eff_target_t - 0.05
            )
            np_exit = (
                puffer_cold_guard
                or (t_in_f <= eff_target_t - 0.3)
                or (t_in_f <= eff_target_t and np_min_hold_ok)
                or np_predictive_exit
            )
            night_pause_active = not np_exit
            if np_exit:
                st["comfort_night_restarted_utc"] = now_iso
        else:
            restarted_dt = _parse_iso(st.get("comfort_night_restarted_utc"))
            if restarted_dt is not None:
                run_elapsed_min = (now_utc - restarted_dt).total_seconds() / 60.0
                night_pause_active = (not puffer_cold_guard) and (run_elapsed_min >= 90.0) and (t_in_f >= eff_target_t + 0.5)
            else:
                night_pause_active = (not puffer_cold_guard) and (t_in_f >= eff_target_t + 0.3)
    smart_plan["night_puffer_cold_guard"] = bool(puffer_cold_guard)
    if night_pause_active:
        phase = "NIGHT_SETBACK_PAUSE"
        if prev_phase != "NIGHT_SETBACK_PAUSE" or not st.get("comfort_night_pause_since_utc"):
            st["comfort_night_pause_since_utc"] = (
                st.get("comfort_solar_pause_since_utc") or now_iso
                if handover_from_overheat
                else now_iso
            )
            st["comfort_night_restarted_utc"] = None
    else:
        st["comfort_night_pause_since_utc"] = None

    # v55: LOW_LOAD_PAUSE (01:30-10:00) for 10.0-15.5 C steady hold when OAT > 0.5 C
    low_load_pause_active = False
    low_load_en = bool(cfg.get("comfort_low_load_night_pause_enabled", True))
    if (
        phase not in ("OVERHEAT_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT")
        and not night_sched["active"]
        and not arrival_active_ramp
        and low_load_en
        and base_target_eval <= 15.5
        and (90 <= now_min < 600)
    ):
        if prev_phase == "LOW_LOAD_PAUSE":
            if t_in_f > base_target_eval - 0.8 and float(oat) > -0.5:
                low_load_pause_active = True
        else:
            if t_in_f >= base_target_eval - 0.2 and float(oat) > 0.5:
                low_load_pause_active = True
    if low_load_pause_active:
        phase = "LOW_LOAD_PAUSE"
        if prev_phase != "LOW_LOAD_PAUSE" or not st.get("comfort_low_load_pause_since_utc"):
            st["comfort_low_load_pause_since_utc"] = now_iso
    else:
        st["comfort_low_load_pause_since_utc"] = None

    lwt_eq_diag = eff_target_t + 0.76 * max(0.0, eff_target_t - float(oat)) - 0.45 + float(trim_k)
    buf_def_diag = max(0.0, (lwt_eq_diag - 2.0) - float(buf_live)) if buf_live is not None else 0.0
    lead_h_diag = 0.50 + min(0.50, 0.08 * buf_def_diag)
    nx2_diag = smart_plan.get("next_2h_oat_c")
    if (nx2_diag is not None and float(nx2_diag) <= float(oat) - 1.5) or float(oat) <= 0.0:
        lead_h_diag = min(1.25, lead_h_diag + 0.25)
    t_proj_diag = t_in_f + min(0.0, float(slope_pause)) * lead_h_diag
    smart_plan["slope_fast_c_per_h"] = round(slope_pause, 2)
    smart_plan["pause_lead_h"] = round(lead_h_diag, 2)
    smart_plan["pause_t_proj_c"] = round(t_proj_diag, 2)
    smart_plan["low_load_pause"] = bool(low_load_pause_active)
    smart_plan["night_setback_pause"] = bool(night_pause_active)
    night_dhw_hold_active = bool(
        phase == "NIGHT_SETBACK_PAUSE"
        and dhw_enabled
        and not leg_running
        and not st.get("comfort_dhw_pre_evening_active")
    )
    if night_dhw_hold_active:
        effective_dhw_target = compute_night_pause_dhw_target_c(dhw_target)
    smart_plan["night_dhw_hold_active"] = bool(night_dhw_hold_active)
    smart_plan["night_dhw_target_c"] = int(effective_dhw_target) if dhw_enabled else None
    st["comfort_smart_plan"] = smart_plan
    if phase == "OVERHEAT_PAUSE":
        if prev_phase != "OVERHEAT_PAUSE" or not st.get("comfort_solar_pause_since_utc"):
            st["comfort_solar_pause_since_utc"] = now_iso
    else:
        st["comfort_solar_pause_since_utc"] = None

    last_curve_dt = _parse_iso(st.get("comfort_last_curve_write_utc"))
    curve_elapsed_min = ((now_utc - last_curve_dt).total_seconds() / 60.0) if last_curve_dt else 9999.0
    is_mode_switch = (prev_phase != phase)
    fast_solar_rise = (
        (phase in ("APPROACH", "MAINTAIN"))
        and (desired_shift < live_shift)
        and ((slope_c_h >= 0.40) or (comp_active != 1 and t_in_f >= eff_target_t - 0.4))
    )
    from_solar_pause = (
        prev_phase in ("OVERHEAT_PAUSE", "LOW_LOAD_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT")
        and phase not in ("OVERHEAT_PAUSE", "LOW_LOAD_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT")
    )
    if from_solar_pause:
        st["comfort_last_pause_exit_utc"] = now_iso
        if prev_phase in ("NIGHT_SETBACK_PAUSE", "LOW_LOAD_PAUSE"):
            st["comfort_last_night_pause_exit_utc"] = now_iso

    if phase == "PREHEAT_NORMAL" and not is_mode_switch and desired_shift < live_shift:
        desired_shift = max(desired_shift, live_shift - 1)
        desired_lwt = round(compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)), 1)
    elif (
        phase in ("APPROACH", "MAINTAIN")
        and comp_active == 1
        and desired_shift > live_shift
        and not from_solar_pause
        and prev_phase != "PREHEAT_NORMAL"
        and (eff_target_t - t_in_f) <= 1.8
    ):
        desired_shift = min(live_shift + 1, desired_shift)
        desired_lwt = round(compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)), 1)
    elif (
        phase in ("APPROACH", "MAINTAIN")
        and comp_active == 1
        and desired_shift < live_shift
        and not fast_solar_rise
        and not from_solar_pause
    ):
        if t_in_f < eff_target_t and 0.0 < comp_mod_live <= 48.0:
            # Do not step Target down while room has not yet reached target_t and inverter is already near minimum floor
            desired_shift = live_shift
            desired_lwt = round(compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)), 1)
        else:
            max_step_down = 2 if prev_phase == "PREHEAT_NORMAL" else 1
            desired_shift = max(live_shift - max_step_down, desired_shift)
            ewt_live = sample.get("pdc_return_temp_c")
            if ewt_live is not None:
                # Official WO1C 7209=+2.0 K cutoff trips only when BUF > Tgt AND EWT > Tgt + 2.0 K;
                # keep >= +1.3 K safety margin below EWT cutoff while warming (ewt_margin=0.7),
                # and allow braking up to 7209 (+1.9 K) when room is already over target.
                ewt_margin = 1.9 if (t_in_f >= eff_target_t + 0.1) else 0.7
                while (
                    desired_shift < live_shift
                    and compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)) < float(ewt_live) - ewt_margin
                ):
                    desired_shift += 1
            elif buf_live is not None:
                buf_drop_guard = 3.0 if (t_in_f >= eff_target_t + 0.1) else 2.2
                while (
                    desired_shift < live_shift
                    and compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)) < float(buf_live) - buf_drop_guard
                ):
                    desired_shift += 1
            desired_lwt = round(compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(desired_shift)), 1)

    if fast_solar_rise or from_solar_pause:
        curve_cd_ok = True
    elif is_dhw_now and phase in ("PREHEAT_NORMAL", "APPROACH", "MAINTAIN") and not is_mode_switch:
        # Defer curve Shift writes until active DHW charge finishes (avoid mid-ACS LWT/EWT distortion)
        curve_cd_ok = False
    elif phase == "PREHEAT_NORMAL" and not is_mode_switch:
        if desired_shift > live_shift:
            if in_defrost_or_recovery or comp_active != 1:
                curve_cd_ok = False
            else:
                curve_cd_ok = (last_curve_dt is None) or (curve_elapsed_min >= 10.0)
        elif desired_shift < live_shift:
            if in_defrost_or_recovery or comp_active != 1:
                curve_cd_ok = False
            else:
                min_down_cd = 35.0 if int(st.get("comfort_last_shift_dir") or 0) > 0 else 25.0
                curve_cd_ok = (last_curve_dt is None) or (curve_elapsed_min >= min_down_cd)
        else:
            curve_cd_ok = False
    elif phase in ("APPROACH", "MAINTAIN"):
        if desired_shift != live_shift:
            if comp_active != 1:
                # Compressor OFF: prepare exact WO1C restart target immediately on large delta or after 20m cooldown
                curve_cd_ok = (
                    (last_curve_dt is None)
                    or is_mode_switch
                    or (abs(desired_shift - live_shift) >= 2)
                    or (curve_elapsed_min >= 20.0)
                )
            elif in_defrost_or_recovery:
                curve_cd_ok = False
            else:
                last_dir = int(st.get("comfort_last_shift_dir") or 0)
                cur_dir = 1 if desired_shift > live_shift else -1
                if prev_phase == "PREHEAT_NORMAL" and desired_shift < live_shift:
                    app_cd = 15.0
                elif last_dir != 0 and last_dir != cur_dir:
                    app_cd = 35.0
                elif live_shift - desired_shift >= 2:
                    app_cd = 15.0
                else:
                    app_cd = 20.0
                curve_cd_ok = (last_curve_dt is None) or (curve_elapsed_min >= app_cd)
        else:
            curve_cd_ok = False
    else:
        curve_cd_ok = (last_curve_dt is None) or (curve_elapsed_min >= 20.0) or is_mode_switch

    live_norm = sample.get("normal_setpoint_c")
    live_red = sample.get("reduced_setpoint_c")
    live_dhw = sample.get("dhw_setpoint_c")
    bt_sp_live = sample.get("indoor_setpoint_bticino_c")
    last_bt_dt = _parse_iso(st.get("comfort_last_bticino_refresh_utc"))
    bt_due_renew = (last_bt_dt is None) or ((now_utc - last_bt_dt).total_seconds() >= 12 * 3600)
    bt_note = ""

    v_reads = 0
    v_writes = 0
    v_ops: list[str] = []

    if phase in ("OVERHEAT_PAUSE", "LOW_LOAD_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT"):
        desired_pause_mode = "dhw" if dhw_enabled else "standby"
        pause_name = (
            "Attesa arrivo"
            if phase == "SCHEDULED_WAIT"
            else (
                "Pausa notturna"
                if phase == "NIGHT_SETBACK_PAUSE"
                else ("Pausa notturna basso carico" if phase == "LOW_LOAD_PAUSE" else "Pausa solare")
            )
        )
        pdc_confirmed_paused = (active_mode == desired_pause_mode)
        need_pause_dhw = bool(
            dhw_enabled
            and not leg_running
            and not is_dhw_now
            and live_dhw is not None
            and int(round(float(live_dhw))) != int(effective_dhw_target)
        )
        if active_mode != desired_pause_mode or dhw_auto_triggered or need_pause_dhw:
            if not dry_run:
                v_conn = ViessmannConnector()
                v_conn.connect()
                v_reads += 1
                if dhw_auto_triggered or need_pause_dhw:
                    v_conn.set_dhw_temperature(effective_dhw_target)
                    v_reads += 1
                    v_writes += 1
                    if night_dhw_hold_active:
                        v_ops.append(f"ACS={effective_dhw_target}°C (notte)")
                    elif dhw_auto_triggered:
                        v_ops.append(f"ACS={effective_dhw_target}°C (auto)")
                    else:
                        v_ops.append(f"ACS={effective_dhw_target}°C")
                if active_mode != desired_pause_mode:
                    ok_m, _ = v_conn.set_mode(desired_pause_mode)
                    v_reads += 1
                    v_writes += 1
                    if ok_m:
                        v_ops.append(f"{pause_name} ({desired_pause_mode})")
                        if comp_active != 1:
                            pdc_confirmed_paused = True
            else:
                if dhw_auto_triggered or need_pause_dhw:
                    if night_dhw_hold_active:
                        v_ops.append(f"[DRY] ACS={effective_dhw_target}°C (notte)")
                    elif dhw_auto_triggered:
                        v_ops.append(f"[DRY] ACS={effective_dhw_target}°C (auto)")
                    else:
                        v_ops.append(f"[DRY] ACS={effective_dhw_target}°C")
                if active_mode != desired_pause_mode:
                    v_ops.append(f"[DRY] {pause_name} ({desired_pause_mode})")
                    pdc_confirmed_paused = True

        gf_stop_delta = float(cfg.get("comfort_solar_gf_stop_delta_k") if cfg.get("comfort_solar_gf_stop_delta_k") is not None else 8.5)
        lwt_eq_ref = eff_target_t + 0.76 * max(0.0, eff_target_t - float(oat)) - 0.45 + float(trim_k)
        if phase == "SCHEDULED_WAIT":
            puffer_drained = True
            puffer_hot_again = False
        else:
            pause_since_dt = (
                _parse_iso(st.get("comfort_night_pause_since_utc"))
                if phase == "NIGHT_SETBACK_PAUSE"
                else (
                    _parse_iso(st.get("comfort_low_load_pause_since_utc"))
                    if phase == "LOW_LOAD_PAUSE"
                    else solar_pause_dt
                )
            )
            pause_elapsed_min = ((now_utc - pause_since_dt).total_seconds() / 60.0) if pause_since_dt is not None else None
            tail_done = (
                pause_elapsed_min is not None
                and float(pause_elapsed_min) >= 15.0
                and buf_live is not None
                and float(buf_live) <= lwt_eq_ref + 1.5
            )
            puffer_drained = (buf_live is None) or (float(buf_live) <= t_in_f + gf_stop_delta) or tail_done
            puffer_hot_again = (buf_live is not None) and (float(buf_live) >= t_in_f + gf_stop_delta + 3.0) and (not tail_done)
        if pdc_confirmed_paused and puffer_drained:
            need_gf_off = (not bool(st.get("comfort_solar_gf_paused"))) or (gf_active == 1) or (bt_sp_live is not None and float(bt_sp_live) > 10.0)
            if need_gf_off:
                if not dry_run:
                    b_conn = BTicinoConnector()
                    ok_b, _ = b_conn.set_thermostat_mode("hg")
                    record_api_usage(b_reads=1, b_writes=1, event_label="ap_comfort_solar_gf_off", state_dict=st)
                    if ok_b:
                        st["comfort_solar_gf_paused"] = True
                        st["comfort_solar_gf_reopened_utc"] = None
                else:
                    st["comfort_solar_gf_paused"] = True
                    st["comfort_solar_gf_reopened_utc"] = None
                bt_note = " · Grundfos spenta (puffer scarico)"
        elif st.get("comfort_solar_gf_paused") and puffer_hot_again:
            if not dry_run:
                b_conn = BTicinoConnector()
                ok_b, _ = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                record_api_usage(b_reads=1, b_writes=1, event_label="ap_comfort_solar_gf_reopen", state_dict=st)
                if ok_b:
                    st["comfort_solar_gf_paused"] = False
                    st["comfort_last_bticino_refresh_utc"] = now_iso
            else:
                st["comfort_solar_gf_paused"] = False
                st["comfort_last_bticino_refresh_utc"] = now_iso
            bt_note = " · Grundfos riaperta (scarico puffer)"
        elif not st.get("comfort_solar_gf_paused"):
            bt_tampered = (comfort_uptime_s >= 300.0) and ((bt_sp_live is None) or (float(bt_sp_live) < force_temp - 0.5) or (gf_active == 0))
            if bt_tampered or bt_due_renew:
                if not dry_run:
                    b_conn = BTicinoConnector()
                    ok_b, _ = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                    record_api_usage(
                        b_reads=1,
                        b_writes=1,
                        event_label="ap_comfort_bticino_reassert" if bt_tampered else "ap_comfort_bticino_renew",
                        state_dict=st,
                    )
                    if ok_b:
                        st["comfort_last_bticino_refresh_utc"] = now_iso
                else:
                    st["comfort_last_bticino_refresh_utc"] = now_iso
                bt_note = " · Ripristinato relè Grundfos BTicino" if bt_tampered else " · Rinnovo 24h BTicino"
    else:
        exiting_solar_gf = bool(st.get("comfort_solar_gf_paused")) or (
            prev_phase in ("OVERHEAT_PAUSE", "LOW_LOAD_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT")
            and ((gf_active == 0) or (bt_sp_live is not None and float(bt_sp_live) < force_temp - 0.5))
        )
        reopen_dt = _parse_iso(st.get("comfort_solar_gf_reopened_utc"))
        waiting_gf_confirm = (reopen_dt is not None) and (gf_active != 1) and ((now_utc - reopen_dt).total_seconds() < 180.0)
        hold_pdc_for_gf = False

        if exiting_solar_gf:
            if not dry_run:
                b_conn = BTicinoConnector()
                ok_b, _ = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                record_api_usage(b_reads=1, b_writes=1, event_label="ap_comfort_solar_gf_reopen", state_dict=st)
                if ok_b:
                    st["comfort_solar_gf_paused"] = False
                    st["comfort_solar_gf_reopened_utc"] = now_iso
                    st["comfort_last_bticino_refresh_utc"] = now_iso
            else:
                st["comfort_solar_gf_paused"] = False
                st["comfort_solar_gf_reopened_utc"] = now_iso
                st["comfort_last_bticino_refresh_utc"] = now_iso
            hold_pdc_for_gf = True
            bt_note = " · Riapro Grundfos (riavvio PdC al tick successivo)"
        elif waiting_gf_confirm:
            hold_pdc_for_gf = True
            bt_note = " · Attesa conferma Grundfos ON"
        else:
            st["comfort_solar_gf_paused"] = False
            st["comfort_solar_gf_reopened_utc"] = None
            bt_tampered = (comfort_uptime_s >= 300.0) and ((bt_sp_live is None) or (float(bt_sp_live) < force_temp - 0.5) or (gf_active == 0))
            if bt_tampered or bt_due_renew:
                if not dry_run:
                    b_conn = BTicinoConnector()
                    ok_b, _ = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                    record_api_usage(
                        b_reads=1,
                        b_writes=1,
                        event_label="ap_comfort_bticino_reassert" if bt_tampered else "ap_comfort_bticino_renew",
                        state_dict=st,
                    )
                    if ok_b:
                        st["comfort_last_bticino_refresh_utc"] = now_iso
                else:
                    st["comfort_last_bticino_refresh_utc"] = now_iso
                bt_note = " · Ripristinato relè Grundfos BTicino" if bt_tampered else " · Rinnovo 24h BTicino"

        need_mode = (active_mode != "dhwAndHeating") and (not hold_pdc_for_gf)
        need_sp = (live_norm is None or int(round(float(live_norm))) != sp_int) or (live_red is None or int(round(float(live_red))) != sp_int)
        need_dhw = (
            not leg_running
            and live_dhw is not None
            and int(round(float(live_dhw))) != int(effective_dhw_target)
            and not (hold_pdc_for_gf and active_mode == "dhw")
        )
        need_h24_sched = (not bool(st.get("comfort_schedule_24h_applied"))) and (prev_phase not in ("OVERHEAT_PAUSE", "LOW_LOAD_PAUSE", "NIGHT_SETBACK_PAUSE", "SCHEDULED_WAIT"))
        need_curve = (live_shift != desired_shift) and curve_cd_ok
        if need_curve and phase == "PREHEAT_NORMAL" and prev_phase == "PREHEAT_NORMAL" and desired_shift > live_shift and (desired_shift - live_shift) == 1:
            if curve_elapsed_min < 90.0 or (buf_live is not None and float(buf_live) < desired_lwt - 2.5):
                need_curve = False
        cur_live_lwt_tgt = compute_wo1c_lwt(float(oat), float(sp_int), float(curve_slope), float(live_shift))
        if (
            need_curve
            and phase == "APPROACH"
            and prev_phase == "APPROACH"
            and desired_shift > live_shift
            and comp_active == 1
            and comp_mod_live >= 75.0
            and buf_live is not None
            and float(buf_live) < cur_live_lwt_tgt - 2.0
        ):
            need_curve = False

        if (need_mode or need_sp or need_dhw or need_curve or need_h24_sched) and not dry_run:
            v_conn = ViessmannConnector()
            v_conn.connect()
            v_reads += 1
            if need_h24_sched:
                if hasattr(v_conn, "set_heating_schedule_simple"):
                    ok_s, _ = v_conn.set_heating_schedule_simple(
                        days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                        start="00:00",
                        end="24:00",
                        mode="normal",
                        clear=False,
                    )
                    v_reads += 1
                    v_writes += 1
                    if ok_s:
                        v_ops.append("Fascia H24 (00:00–24:00)")
                st["comfort_schedule_24h_applied"] = True
            if need_curve:
                ok_c, _ = v_conn.set_heating_curve(slope=0.6, shift=desired_shift)
                v_reads += 1
                v_writes += 1
                if ok_c:
                    st["comfort_last_curve_write_utc"] = now_iso
                    st["comfort_last_shift_dir"] = 1 if desired_shift > live_shift else (-1 if desired_shift < live_shift else 0)
                    v_ops.append(f"Curva Shift={desired_shift:+d}")
            if need_sp:
                v_conn.set_normal_temperature(float(sp_int))
                v_conn.set_reduced_temperature(float(sp_int))
                v_reads += 2
                v_writes += 2
                v_ops.append(f"SP={sp_int}°C")
            if need_dhw:
                v_conn.set_dhw_temperature(effective_dhw_target)
                v_reads += 1
                v_writes += 1
                v_ops.append(f"ACS={effective_dhw_target}°C")
            if need_mode:
                v_conn.set_mode("dhwAndHeating")
                v_reads += 1
                v_writes += 1
                v_ops.append("Modo dhwAndHeating")
        elif (need_mode or need_sp or need_dhw or need_curve or need_h24_sched) and dry_run:
            if need_h24_sched:
                st["comfort_schedule_24h_applied"] = True
                v_ops.append("Fascia H24")
            if need_curve:
                st["comfort_last_curve_write_utc"] = now_iso
                st["comfort_last_shift_dir"] = 1 if desired_shift > live_shift else (-1 if desired_shift < live_shift else 0)
                v_ops.append(f"Shift={desired_shift:+d}")
            if need_sp:
                v_ops.append(f"SP={sp_int}°C")
            if need_dhw:
                v_ops.append(f"ACS={effective_dhw_target}°C")
            if need_mode:
                v_ops.append("dhwAndHeating")

    if v_reads or v_writes:
        if not dry_run:
            record_api_usage(v_reads=v_reads, v_writes=v_writes, event_label="ap_comfort_adjust", state_dict=st)
        st["last_action_utc"] = now_iso

    st["comfort_phase"] = phase
    st["comfort_target_lwt_c"] = desired_lwt
    st["comfort_applied_sp_c"] = sp_int
    st["comfort_applied_shift_k"] = desired_shift
    st["calculated_target_lwt_c"] = desired_lwt
    st["calculated_pdc_setpoint_c"] = sp_int
    st["target_pdc_setpoint_c"] = sp_int
    st["calculated_curve_shift"] = desired_shift

    pause_mode_lbl = "Solo ACS" if dhw_enabled else "Standby"
    pause_gf_lbl = "Grundfos OFF" if st.get("comfort_solar_gf_paused") else "Scarico Puffer"
    ramp_tag = "Rapido" if ramp_mode_eff == "fast" else "Ottimizzato"
    phase_labels = {
        "PREHEAT_NORMAL": f"Rampa {ramp_tag} — No Resistenza (LWT {desired_lwt:.1f}°C)",
        "APPROACH": f"Avvicinamento Dolce (LWT {desired_lwt:.1f}°C, Trim {trim_k:+d}K)",
        "MAINTAIN": f"Mantenimento Efficiente (LWT {desired_lwt:.1f}°C, Trim {trim_k:+d}K)",
        "OVERHEAT_PAUSE": f"Pausa Solare (PdC {pause_mode_lbl} · {pause_gf_lbl})",
        "NIGHT_SETBACK_PAUSE": f"Pausa Notturna {eff_target_t:.1f}°C (PdC {pause_mode_lbl} · {pause_gf_lbl})",
        "LOW_LOAD_PAUSE": f"Pausa Notturna Basso Carico (PdC {pause_mode_lbl} · {pause_gf_lbl})",
        "SCHEDULED_WAIT": f"Attesa Arrivo Programmato (PdC {pause_mode_lbl} · Grundfos OFF)",
    }
    if not dhw_enabled:
        acs_tag = "ACS OFF (10°C)"
    elif night_dhw_hold_active:
        acs_tag = f"ACS Notte {effective_dhw_target}°C (giorno {dhw_target}°C)"
    else:
        acs_tag = f"ACS ON {effective_dhw_target}°C"
    regime_note = ""
    if smart_plan["regime"] == "night_custom":
        regime_note = f" [🌙 Notte {smart_plan['night_sched_start']}–{smart_plan['night_sched_end']} {eff_target_t:.1f}°C]"
    elif smart_plan.get("night_optimum_start_active"):
        regime_note = " [🌅 Anticipo intelligente]"
    elif smart_plan.get("night_sched_bypassed_freeze"):
        regime_note = " [❄️ Gelo intenso: notte sospesa]"
    elif smart_plan.get("night_sched_bypassed_warmup"):
        regime_note = " [🔥 Risalita in corso: notte sospesa]"
    elif smart_plan["regime"] in ("night_eco", "night_eco_mild"):
        regime_note = f" [🌙 Eco Notte {eff_target_t:.1f}°C]"
    elif smart_plan["regime"] == "night_eco_wakeup":
        regime_note = f" [🌅 Risveglio {eff_target_t:.1f}°C]"
    elif smart_plan["regime"] == "night_cold_bypass":
        regime_note = " [❄️ Bypass Gelo]"
    elif smart_plan["regime"] == "day_preheat":
        regime_note = f" [☀️ Pre-carica {eff_target_t:.1f}°C]"
    if st.get("comfort_dhw_pre_evening_active"):
        regime_note += " [🚿 ACS Pre-Sera]"
    if scheduled_wait_active and pre_hold_c is not None:
        regime_note += f" [🗓️ Attesa arrivo, mantengo {pre_hold_c:.1f}°C]"
    auto_dhw_note = f" · ⏰ Acqua Calda avviata automaticamente ({dhw_target}°C)" if dhw_auto_triggered else ""
    ops_txt = f" [{', '.join(v_ops)}]" if v_ops else ""
    display_tgt = base_target_eval if (scheduled_wait_active and pre_hold_c is not None) else eff_target_t
    st["last_action_reason"] = (
        f"🔥 Comfort Casa H24 ({t_in_f:.1f}°C → {display_tgt:.1f}°C, {acs_tag}): "
        f"{phase_labels.get(phase, phase)}{regime_note}{ops_txt}{bt_note}{auto_dhw_note}"
    )
    return st


def _enforce_bticino_idle_antifrost(
    cfg: dict[str, Any],
    st: dict[str, Any],
    sample: dict[str, Any],
    gf_active: Any,
    now_utc: datetime,
    event_label: str,
    dry_run: bool,
) -> str:
    """
    Re-asserts BTicino frost-guard mode ('hg') if manually raised via Home+Control or wall touch
    while the system is in IDLE, ARMED, or SUMMER_DHW, unless an authorized temporary pump run
    (anti-seize or PdC frost-assist) is currently active or BTicino telemetry is offline.
    """
    if sample.get("bticino_ok") is False or sample.get("indoor_temp_bticino_c") is None:
        return ""

    allow_dt = _parse_iso(st.get("bticino_allow_on_until_utc"))
    if allow_dt is not None:
        if now_utc < allow_dt:
            return ""
        st["bticino_allow_on_until_utc"] = None

    bt_sp_live = sample.get("indoor_setpoint_bticino_c")
    idle_sp = float(cfg.get("bticino_idle_temp_c") or 7.0)
    sp_tampered = (bt_sp_live is not None) and (float(bt_sp_live) > idle_sp + 0.5)
    gf_tampered = (gf_active == 1)
    if not (sp_tampered or gf_tampered):
        return ""

    sp_txt = f"{float(bt_sp_live):.1f}°C" if bt_sp_live is not None else "--"
    gf_txt = "ON" if gf_tampered else "OFF"
    if not dry_run:
        b_conn = BTicinoConnector()
        ok_b, msg_b = b_conn.set_thermostat_mode("hg")
        record_api_usage(b_reads=1, b_writes=1, event_label=event_label, state_dict=st)
        if ok_b:
            st["last_action_utc"] = now_utc.isoformat()
            return f" | 🛡️ BTicino ripristinato in antigelo (era SP={sp_txt}, GF={gf_txt})"
        return f" | ⚠️ Tentativo ripristino antigelo BTicino fallito ({msg_b})"
    return f" | [DRY-RUN] BTicino ripristinato in antigelo (era SP={sp_txt}, GF={gf_txt})"


def _run_summer_dhw_tick(
    cfg: dict[str, Any],
    st: dict[str, Any],
    sample: dict[str, Any],
    gf_active: Any,
    now_utc: datetime,
    now_local: datetime,
    dry_run: bool,
) -> dict[str, Any]:
    """Executes one evaluation tick in Summer DHW-only mode (PdC dhw, BTicino hg, periodic anti-seize)."""
    now_iso = now_utc.isoformat()
    dhw_target = int(cfg.get("summer_dhw_temp_c") or cfg.get("comfort_dhw_temp_c") or 45)
    if st.get("state") != "SUMMER_DHW":
        st["state"] = "SUMMER_DHW"
        st["state_since_utc"] = now_iso

    active_mode = str(sample.get("active_mode") or "")
    live_dhw = sample.get("dhw_setpoint_c")
    v_ops: list[str] = []
    if not dry_run and (active_mode != "dhw" or (live_dhw is not None and int(round(float(live_dhw))) != dhw_target)):
        v_conn = ViessmannConnector()
        v_conn.connect()
        v_r, v_w = 1, 0
        if active_mode != "dhw":
            v_conn.set_mode("dhw")
            v_r += 1
            v_w += 1
            v_ops.append("Modo dhw")
        if live_dhw is not None and int(round(float(live_dhw))) != dhw_target:
            v_conn.set_dhw_temperature(dhw_target)
            v_r += 1
            v_w += 1
            v_ops.append(f"ACS={dhw_target}°C")
        record_api_usage(v_reads=v_r, v_writes=v_w, event_label="ap_summer_dhw", state_dict=st)
        st["last_action_utc"] = now_iso

    # Periodic Grundfos anti-seize even in summer
    anti_seize_days = int(cfg.get("anti_seize_days") or 4)
    if anti_seize_days > 0 and gf_active == 0 and now_local.hour == 12 and now_local.minute < 45:
        last_gf_dt = _parse_iso(st.get("last_grundfos_run_utc")) or _parse_iso(st.get("state_since_utc"))
        last_as_dt = _parse_iso(st.get("last_anti_seize_utc"))
        days_idle = ((now_utc - last_gf_dt).total_seconds() / 86400.0) if last_gf_dt else 0.0
        as_cooldown_ok = last_as_dt is None or ((now_utc - last_as_dt).total_seconds() / 3600.0) >= 24.0
        if days_idle >= anti_seize_days and as_cooldown_ok and not dry_run:
            ok_as, _ = _apply_anti_seize_grundfos(cfg, duration_minutes=15)
            record_api_usage(b_reads=1, b_writes=1, event_label="ap_anti_seize", state_dict=st)
            if ok_as:
                st["last_anti_seize_utc"] = now_iso
                st["last_grundfos_run_utc"] = now_iso
                st["bticino_allow_on_until_utc"] = (now_utc + timedelta(minutes=17)).isoformat()
                v_ops.append("Anti-grippaggio GF 15m")

    bt_guard_note = _enforce_bticino_idle_antifrost(
        cfg=cfg,
        st=st,
        sample=sample,
        gf_active=gf_active,
        now_utc=now_utc,
        event_label="ap_summer_bticino_reassert",
        dry_run=dry_run,
    )
    ops_txt = f" [{', '.join(v_ops)}]" if v_ops else ""
    st["last_action_reason"] = f"☀️ Estate Solo Acqua Calda: bollitore ACS a {dhw_target}°C, riscaldamento spento.{ops_txt}{bt_guard_note}"
    return st


ALLOWED_LEGIONELLA_NIGHT_HOURS: tuple[int, ...] = (23, 0, 1, 2, 3)


def _safe_hhmm_to_minutes(hhmm: str, default_min: int) -> int:
    try:
        m = _hhmm_to_minutes(str(hhmm or ""))
        if 0 <= m < 1440:
            return m
    except Exception:
        pass
    return default_min


def is_in_legionella_window(now_local: datetime, cfg: dict[str, Any]) -> bool:
    """True when local time is strictly inside the hardware Silent + L1 window (default 22:30-05:40)."""
    start_m = _safe_hhmm_to_minutes(str(cfg.get("legionella_window_start_hhmm") or "22:30"), 22 * 60 + 30)
    end_m = _safe_hhmm_to_minutes(str(cfg.get("legionella_window_end_hhmm") or "05:40"), 5 * 60 + 40)
    now_m = now_local.hour * 60 + now_local.minute
    if start_m > end_m:
        return (now_m >= start_m) or (now_m < end_m)
    return start_m <= now_m < end_m


def _minutes_until_legionella_window_end(now_local: datetime, cfg: dict[str, Any]) -> int:
    """Minutes remaining until legionella_window_end_hhmm (0 if outside window)."""
    if not is_in_legionella_window(now_local, cfg):
        return 0
    start_m = _safe_hhmm_to_minutes(str(cfg.get("legionella_window_start_hhmm") or "22:30"), 22 * 60 + 30)
    end_m = _safe_hhmm_to_minutes(str(cfg.get("legionella_window_end_hhmm") or "05:40"), 5 * 60 + 40)
    now_m = now_local.hour * 60 + now_local.minute
    if start_m > end_m and now_m >= start_m:
        return (1440 - now_m) + end_m
    return max(0, end_m - now_m)


def compute_next_legionella_night_date(
    now_local: datetime,
    night_hour: int,
    start_window_min: int = 45,
    min_start_utc: Optional[datetime] = None,
) -> str:
    """Returns YYYY-MM-DD of the next valid night_hour slot not yet expired (and >= min_start_utc)."""
    nh = int(night_hour) % 24
    sw = max(1, int(start_window_min))
    d = now_local.date()
    if (now_local.hour > nh) or (now_local.hour == nh and now_local.minute >= sw):
        d = d + timedelta(days=1)
    if min_start_utc is not None:
        min_loc = min_start_utc.astimezone(now_local.tzinfo) if now_local.tzinfo else min_start_utc
        for _ in range(7):
            slot_dt = datetime(d.year, d.month, d.day, nh, 0, tzinfo=now_local.tzinfo)
            if slot_dt >= min_loc:
                break
            d = d + timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def _run_legionella_manager(
    cfg: dict[str, Any],
    st: dict[str, Any],
    sample: dict[str, Any],
    now_utc: datetime,
    now_local: datetime,
    dry_run: bool,
) -> dict[str, Any]:
    """
    Night-Only Conditional Anti-Legionella manager (60 C via ViCare temp2 + oneTimeCharge):
      1) Passive completion detection whenever DHW reaches >= 59.0 C (even manually).
      2) Tracks prolonged DHW idle periods (>= legionella_idle_days_trigger, default 5d).
      3) Strictly runs ONLY when house is occupied / DHW active (never in away_antifrost)
         AND exclusively inside the Silent + L1 night window (22:30-05:40, start slot default 03:00-03:44).
      4) First night after prolonged idle: runs on 1st night in summer_dhw (or warm house),
         and defers to 2nd night in winter comfort_home cold preheat (<24h & T_in < T_tgt - 3.0 C).
      5) Hard window cutoff at 05:40 + anti-stall guard (45m above 54 C or > 150m).
    """
    now_iso = now_utc.isoformat()
    today_loc = now_local.strftime("%Y-%m-%d")
    op_mode = str(cfg.get("mode") or "away_antifrost")
    dhw_temp_raw = sample.get("dhw_storage_temp_c")
    dhw_temp = float(dhw_temp_raw) if dhw_temp_raw is not None else None
    dhw_sp_raw = sample.get("dhw_setpoint_c")
    dhw_sp = float(dhw_sp_raw) if dhw_sp_raw is not None else None
    dhw_temp2_raw = sample.get("dhw_temp2_setpoint_c")
    dhw_temp2 = float(dhw_temp2_raw) if dhw_temp2_raw is not None else None
    otc_active = sample.get("dhw_onetime_charge_active")

    target_c = int(round(float(cfg.get("legionella_target_temp_c") or 60)))
    raw_nh = int(cfg.get("legionella_night_hour") if cfg.get("legionella_night_hour") is not None else 3) % 24
    night_hour = raw_nh if raw_nh in ALLOWED_LEGIONELLA_NIGHT_HOURS else 3
    start_window_min = int(cfg.get("legionella_start_window_minutes") if cfg.get("legionella_start_window_minutes") is not None else 45)
    win_end_str = str(cfg.get("legionella_window_end_hhmm") or "05:40")
    interval_days = float(cfg.get("legionella_interval_days") or 7)
    idle_trigger_days = float(cfg.get("legionella_idle_days_trigger") or 5)
    max_runtime_min = float(cfg.get("legionella_max_runtime_min") or 150)
    stall_min_limit = float(cfg.get("legionella_stall_minutes") or 45)
    leg_enabled = bool(cfg.get("legionella_enabled", True))

    cur_status = str(st.get("legionella_status") or "idle")

    # 1. Passive completion detection (>= 59.0 C reached)
    if dhw_temp is not None and dhw_temp >= 59.0:
        st["dhw_last_legionella_ok_utc"] = now_iso
        st["dhw_idle_since_utc"] = None
        st["legionella_postponed_until_night_date"] = None
        st["legionella_scheduled_night_date"] = None
        st["legionella_last_error"] = None
        st["legionella_max_temp_c"] = round(dhw_temp, 1)
        if cur_status in ("running", "pending_immediate", "postponed_tonight", "waiting_preheat", "scheduled_night"):
            st["legionella_status"] = "completed"
            st["legionella_started_utc"] = None
            st["legionella_last_rise_utc"] = None
        return st

    # 2. Track prolonged idle periods (away mode or DHW off/cold)
    is_dhw_idle_now = (op_mode == "away_antifrost") or (
        dhw_sp is not None and dhw_sp <= 15.0 and (dhw_temp is None or dhw_temp <= 20.0)
    )
    if is_dhw_idle_now:
        if not st.get("dhw_idle_since_utc"):
            st["dhw_idle_since_utc"] = now_iso

    # 3. Determine whether house is occupied / DHW actively desired
    is_occupied_dhw = (
        (op_mode == "comfort_home" and bool(cfg.get("comfort_dhw_enabled", False)))
        or (op_mode == "summer_dhw")
        or (dhw_sp is not None and dhw_sp >= 35.0 and op_mode != "away_antifrost")
    )

    def _stop_onetime_charge() -> None:
        if dry_run:
            return
        try:
            v_conn = ViessmannConnector()
            v_conn.connect()
            if hasattr(v_conn, "set_dhw_onetime_charge"):
                v_conn.set_dhw_onetime_charge(False)
                record_api_usage(v_reads=1, v_writes=1, event_label="ap_legionella_stop", state_dict=st)
        except Exception as exc:
            logger.warning("Errore stop oneTimeCharge antilegionella: %s", exc)

    def _start_onetime_charge(reason: str) -> bool:
        if not dry_run:
            try:
                v_conn = ViessmannConnector()
                v_conn.connect()
                vr, vw = 1, 0
                if dhw_temp2 is None or int(round(dhw_temp2)) != target_c:
                    if hasattr(v_conn, "set_dhw_temp2"):
                        v_conn.set_dhw_temp2(target_c)
                        vr += 1
                        vw += 1
                ok_otc = True
                if hasattr(v_conn, "set_dhw_onetime_charge"):
                    ok_otc, _ = v_conn.set_dhw_onetime_charge(True)
                    vw += 1
                record_api_usage(v_reads=vr, v_writes=vw, event_label="ap_legionella_start", state_dict=st)
                if not ok_otc:
                    return False
            except Exception as exc:
                logger.warning("Errore avvio oneTimeCharge antilegionella: %s", exc)
                st["legionella_last_error"] = str(exc)
                return False
        st["legionella_status"] = "running"
        st["legionella_trigger_reason"] = reason
        st["legionella_started_utc"] = now_iso
        st["legionella_max_temp_c"] = round(dhw_temp, 1) if dhw_temp is not None else None
        st["legionella_last_rise_utc"] = now_iso
        st["legionella_last_attempt_date"] = today_loc
        st["legionella_last_error"] = None
        st["dhw_idle_since_utc"] = None
        st["legionella_postponed_until_night_date"] = None
        st["legionella_scheduled_night_date"] = None
        st["last_action_utc"] = now_iso
        return True

    if not is_occupied_dhw:
        if cur_status == "running":
            _stop_onetime_charge()
        if cur_status in ("running", "waiting_preheat", "scheduled_night", "postponed_tonight"):
            st["legionella_status"] = "idle"
            st["legionella_scheduled_night_date"] = None
            st["legionella_started_utc"] = None
            st["legionella_last_rise_utc"] = None
        return st

    # 4. Monitor active cycle, hard window cutoff (05:40), & anti-stall / timeout guard
    if cur_status == "running":
        started_dt = _parse_iso(st.get("legionella_started_utc")) or now_utc
        elapsed_min = (now_utc - started_dt).total_seconds() / 60.0
        prev_max = st.get("legionella_max_temp_c")
        if dhw_temp is not None:
            if prev_max is None or dhw_temp >= float(prev_max) + 0.4:
                st["legionella_max_temp_c"] = round(dhw_temp, 1)
                st["legionella_last_rise_utc"] = now_iso
        last_rise_dt = _parse_iso(st.get("legionella_last_rise_utc")) or started_dt
        stall_min = (now_utc - last_rise_dt).total_seconds() / 60.0

        # Hard cutoff when leaving Silent + L1 window (default 05:40)
        if not is_in_legionella_window(now_local, cfg):
            _stop_onetime_charge()
            st["legionella_started_utc"] = None
            st["legionella_last_rise_utc"] = None
            st["legionella_scheduled_night_date"] = None
            if dhw_temp is not None and dhw_temp >= 58.0:
                st["dhw_last_legionella_ok_utc"] = now_iso
                st["legionella_status"] = "completed"
                st["legionella_last_error"] = None
            else:
                st["legionella_status"] = "stalled_timeout"
                temp_txt = f" a {dhw_temp:.1f}°C" if dhw_temp is not None else ""
                st["legionella_last_error"] = f"Fine finestra Silent/L1 ({win_end_str}): stop sicurezza{temp_txt}"
            st["last_action_utc"] = now_iso
            return st

        # If ViCare explicitly confirms oneTimeCharge stopped after >= 15 min without reaching target
        if otc_active is False and elapsed_min >= 15.0:
            if dhw_temp is not None and dhw_temp >= 58.0:
                st["dhw_last_legionella_ok_utc"] = now_iso
                st["legionella_status"] = "completed"
                st["legionella_last_error"] = None
            else:
                st["legionella_status"] = "stalled_timeout"
                st["legionella_last_error"] = "Ciclo antilegionella terminato prima dei 59 °C"
            st["legionella_started_utc"] = None
            st["legionella_last_rise_utc"] = None
            st["legionella_scheduled_night_date"] = None
            return st

        is_stalled_high = (dhw_temp is not None and dhw_temp >= 54.0 and stall_min >= stall_min_limit)
        if elapsed_min >= max_runtime_min or is_stalled_high:
            _stop_onetime_charge()
            st["legionella_status"] = "stalled_timeout"
            st["legionella_started_utc"] = None
            st["legionella_last_rise_utc"] = None
            st["legionella_scheduled_night_date"] = None
            st["legionella_last_error"] = (
                f"Stallo sopra 54°C ({stall_min:.0f}m senza salita)"
                if is_stalled_high
                else f"Timeout ciclo ({elapsed_min:.0f}m > {int(max_runtime_min)}m)"
            )
            st["last_action_utc"] = now_iso
        return st

    # 5. Evaluate night-only automatic triggers when enabled and not running
    if not leg_enabled:
        if cur_status in ("scheduled_night", "waiting_preheat"):
            st["legionella_status"] = "idle"
            st["legionella_scheduled_night_date"] = None
        return st

    idle_dt = _parse_iso(st.get("dhw_idle_since_utc"))
    idle_days = ((now_utc - idle_dt).total_seconds() / 86400.0) if idle_dt else 0.0
    last_ok_dt = _parse_iso(st.get("dhw_last_legionella_ok_utc"))
    days_since_ok = ((now_utc - last_ok_dt).total_seconds() / 86400.0) if last_ok_dt else None

    after_long_idle = bool(
        idle_dt is not None
        and idle_days >= idle_trigger_days
        and (last_ok_dt is None or last_ok_dt < idle_dt)
    )
    weekly_due = (days_since_ok is None) or (days_since_ok >= interval_days)
    needs_auto = after_long_idle or weekly_due

    in_window = is_in_legionella_window(now_local, cfg)
    in_start_slot = bool(in_window and (now_local.hour == night_hour) and (now_local.minute < start_window_min))

    postponed_date = st.get("legionella_postponed_until_night_date")
    postponed_due_now = bool(
        cur_status == "postponed_tonight"
        and postponed_date
        and today_loc >= str(postponed_date)
        and in_start_slot
    )
    is_postponed_waiting = bool(
        cur_status == "postponed_tonight"
        and postponed_date
        and not postponed_due_now
    )

    # Clear brief idle marker while house is occupied and not awaiting an immediate/postponed cycle
    if idle_dt and idle_days < idle_trigger_days and not is_postponed_waiting:
        st["dhw_idle_since_utc"] = None

    if not needs_auto and cur_status != "postponed_tonight":
        if cur_status in ("scheduled_night", "waiting_preheat"):
            st["legionella_status"] = "idle"
            st["legionella_scheduled_night_date"] = None
        return st

    # Winter cold 1st-night delay in comfort_home: let house warm up first, run 2nd night
    delay_h = float(
        cfg.get("legionella_comfort_first_night_delay_hours")
        if cfg.get("legionella_comfort_first_night_delay_hours") is not None
        else 24.0
    )
    t_in_raw = sample.get("indoor_temp_bticino_c")
    t_in_val = float(t_in_raw) if t_in_raw is not None else None
    t_tgt = float(cfg.get("comfort_target_temp_c") or 20.5)
    comf_started = _parse_iso(st.get("comfort_started_utc"))
    comf_uptime_h = ((now_utc - comf_started).total_seconds() / 3600.0) if comf_started else 999.0
    is_winter_cold_first_night = bool(
        op_mode == "comfort_home"
        and cur_status != "postponed_tonight"
        and delay_h > 0
        and comf_started is not None
        and comf_uptime_h < delay_h
        and t_in_val is not None
        and t_in_val < (t_tgt - 3.0)
    )

    # Guard against starting too close to 05:40 with a very cold tank
    rem_min = _minutes_until_legionella_window_end(now_local, cfg)
    enough_margin = (rem_min >= 135) if (dhw_temp is not None and dhw_temp < 30.0) else (rem_min >= 100)

    # Launch ONLY inside the night Silent + L1 start slot
    if (
        in_start_slot
        and enough_margin
        and not is_winter_cold_first_night
        and (postponed_due_now or needs_auto)
        and st.get("legionella_last_attempt_date") != today_loc
    ):
        reason = "postponed_night" if postponed_due_now else ("first_night_after_idle" if after_long_idle else "weekly_night")
        _start_onetime_charge(reason)
        return st

    # Outside night slot (or deferred to 2nd night in winter preheat): keep scheduled for next valid night
    if cur_status != "postponed_tonight":
        min_start_utc = (comf_started + timedelta(hours=delay_h)) if (is_winter_cold_first_night and comf_started) else None
        sched_date = compute_next_legionella_night_date(
            now_local,
            night_hour,
            start_window_min,
            min_start_utc=min_start_utc,
        )
        st["legionella_status"] = "scheduled_night"
        st["legionella_scheduled_night_date"] = sched_date
        st["legionella_trigger_reason"] = (
            "winter_second_night"
            if is_winter_cold_first_night
            else ("first_night_after_idle" if after_long_idle else "weekly_night")
        )
    return st


def run_autopilot_tick(
    latest_sample: dict[str, Any] | Any,
    dry_run: bool = False,
    extra_diagnostics: Optional[dict[str, Any]] = None,
    now_utc_override: Optional[datetime] = None,
    weather_cache_file: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Executes one evaluation tick of the Full-Auto Mountain Custody v2 state machine.
    Includes Weather-Aware dynamic COP window, Anti-Short-Cycle guard, Predictive Pre-Arming,
    Soft-Start anti-overshoot ramp, Defrost-Aware derating, smart Grundfos anti-seize,
    and adaptive telemetry polling.
    """
    if hasattr(latest_sample, "model_dump"):
        sample = latest_sample.model_dump()
    else:
        sample = dict(latest_sample or {})

    cfg = load_config()
    st = load_state()
    rome_tz = _get_rome_tz()
    now_utc = now_utc_override.astimezone(timezone.utc) if now_utc_override else datetime.now(timezone.utc)
    now_local = now_utc.astimezone(rome_tz)
    now_iso = now_utc.isoformat()

    recent = _load_recent_samples(limit=2500)
    if sample and (not recent or recent[-1].get("timestamp_utc") != sample.get("timestamp_utc")):
        recent.append(sample)

    slope_c_h = compute_indoor_derivative(recent, window_hours=3.0)
    defrost_cnt, rod_delta_s = _compute_daily_diagnostics(recent, rome_tz)

    t_in = sample.get("indoor_temp_bticino_c")
    oat = sample.get("external_temp_c") if sample.get("external_temp_c") is not None else 5.0
    curve_slope = sample.get("heating_curve_slope") if sample.get("heating_curve_slope") is not None else 0.6
    curve_shift = sample.get("heating_curve_shift") if sample.get("heating_curve_shift") is not None else 0.0
    buf_temp = sample.get("buffer_temp_c")
    ewt_temp = sample.get("pdc_return_temp_c")
    gf_active = sample.get("grundfos_pump_active")
    comp_active = sample.get("compressor_active")
    comp_mod = sample.get("compressor_modulation_percent")
    suction_temp = sample.get("suction_gas_temp_c")
    comp_phase = str(sample.get("compressor_phase") or "").lower()
    frost_status = str(sample.get("frost_protection_status") or "").lower()

    st["last_eval_utc"] = now_iso
    is_comm_blackout = (
        sample.get("viessmann_ok") is False
        or comp_phase == "unreachable"
        or (sample.get("stale_fallback") is True and t_in is None)
    )
    if is_comm_blackout:
        st["comm_status"] = "offline"
        st["last_action_reason"] = "📡 Comunicazione impianto assente (offline/gateway fermo): mantengo stato hardware sicuro senza inviare comandi."
        return save_state(st)
    st["comm_status"] = "partial_bticino" if sample.get("bticino_ok") is False else "online"
    if str(st.get("last_action_reason") or "").startswith("📡 Comunicazione impianto assente"):
        cur_st_lbl = str(st.get("state") or "")
        if cur_st_lbl == "HEATING_SYNC":
            st["last_action_reason"] = "🔥 Ciclo sincronizzato attivo (comunicazione ripristinata)."
        elif cur_st_lbl == "PUFFER_DRAIN":
            st["last_action_reason"] = "💧 Scarico puffer in corso (comunicazione ripristinata)."
        else:
            st["last_action_reason"] = "✅ Comunicazione impianto ripristinata."
    st["indoor_slope_c_per_h"] = slope_c_h
    st["defrost_detected_today"] = defrost_cnt
    st["heating_rod_delta_s"] = rod_delta_s
    if gf_active == 1:
        st["last_grundfos_run_utc"] = now_iso
    if sample.get("error_counter_d6") is not None:
        st["error_counter_d6"] = int(sample.get("error_counter_d6") or 0)
    if isinstance(extra_diagnostics, dict) and extra_diagnostics.get("logbook_entries"):
        st["recent_wo1c_events"] = _decode_wo1c_logbook(extra_diagnostics.get("logbook_entries"))

    # Load (or hydrate) self-converging physical model summary for target calculation & UI visibility
    tm_model: Optional[dict[str, Any]] = None
    if cfg.get("adaptive_model_enabled", True):
        try:
            from scripts.thermal_model import load_thermal_model, recommend_operating_targets
            tm_model = load_thermal_model()
            rec_now = recommend_operating_targets(tm_model, float(t_in) if t_in is not None else float(cfg["t_min_c"]), float(oat), cfg)
            st["thermal_model"] = {
                "cycles_observed": tm_model.get("cycles_observed", 0),
                "confidence_pct": tm_model.get("confidence_pct", 15),
                "k_rad_kw_per_k": tm_model.get("k_rad_kw_per_k"),
                "inverter_min_mod_pct": tm_model.get("inverter_min_mod_pct"),
                "defrost_lwt_drop_p90_k": tm_model.get("defrost_lwt_drop_p90_k"),
                "ua_building_c_24h_per_k": tm_model.get("ua_building_c_24h_per_k"),
                "recommended_target_lwt_c": rec_now.get("recommended_target_lwt_c"),
                "pred_autonomy_hours": rec_now.get("pred_autonomy_hours"),
                "updated_utc": tm_model.get("updated_utc"),
            }
        except Exception:
            tm_model = None

    mode = str(cfg.get("mode") or "away_antifrost")
    ref_tin = float(t_in) if t_in is not None else float(cfg["t_min_c"])
    if mode == "away_antifrost":
        if (
            cfg.get("enabled")
            and st.get("state") in ("HEATING_SYNC", "PUFFER_DRAIN")
            and st.get("calculated_target_lwt_c") is not None
            and st.get("calculated_pdc_setpoint_c") is not None
        ):
            # Keep active setpoint locked during HEATING_SYNC / PUFFER_DRAIN: NEVER lower mid-cycle when OAT warms.
            # Only step UP +1 K gently (preferring Shift +1 over +1.5 K SP jump) if genuine outdoor cooling
            # pushes live LWT curve >= 0.8 K below min_target_lwt_c.
            pdc_setpoint = int(st["calculated_pdc_setpoint_c"])
            regime_sp = int(st.get("target_pdc_setpoint_c") or pdc_setpoint)
            target_shift = int(st.get("calculated_curve_shift") if st.get("calculated_curve_shift") is not None else round(float(curve_shift)))
            min_lwt_floor = float(cfg.get("min_target_lwt_c") or 24.0)
            live_lwt_now = compute_wo1c_lwt(float(oat), float(pdc_setpoint), float(curve_slope), float(target_shift))
            if (
                st.get("state") == "HEATING_SYNC"
                and "defrost" not in comp_phase
                and live_lwt_now < (min_lwt_floor - 0.8)
                and pdc_setpoint < 22
            ):
                use_shift_step = bool(cfg.get("fine_shift_tuning_enabled", True)) and target_shift < 1
                if use_shift_step:
                    up_shift = target_shift + 1
                    if not dry_run:
                        v_conn = ViessmannConnector()
                        v_conn.connect()
                        ok_c, _ = v_conn.set_heating_curve(slope=round(float(curve_slope), 1), shift=up_shift)
                        record_api_usage(v_reads=2, v_writes=1, event_label="ap_cold_drop_lift", state_dict=st)
                        if ok_c:
                            target_shift = up_shift
                            live_lwt_now = compute_wo1c_lwt(float(oat), float(pdc_setpoint), float(curve_slope), float(target_shift))
                    else:
                        target_shift = up_shift
                        live_lwt_now = compute_wo1c_lwt(float(oat), float(pdc_setpoint), float(curve_slope), float(target_shift))
                    st["calculated_curve_shift"] = target_shift
                    st["calculated_target_lwt_c"] = round(live_lwt_now, 1)
                else:
                    up_sp = pdc_setpoint + 1
                    if not dry_run:
                        v_conn = ViessmannConnector()
                        v_conn.connect()
                        ok_r, _ = v_conn.set_reduced_temperature(float(up_sp))
                        ok_n, _ = v_conn.set_normal_temperature(float(up_sp))
                        record_api_usage(v_reads=3, v_writes=2, event_label="ap_cold_drop_lift", state_dict=st)
                        if ok_r or ok_n:
                            pdc_setpoint = up_sp
                            regime_sp = max(regime_sp, up_sp)
                            live_lwt_now = compute_wo1c_lwt(float(oat), float(pdc_setpoint), float(curve_slope), float(target_shift))
                    else:
                        pdc_setpoint = up_sp
                        regime_sp = max(regime_sp, up_sp)
                        live_lwt_now = compute_wo1c_lwt(float(oat), float(pdc_setpoint), float(curve_slope), float(target_shift))
                    st["calculated_pdc_setpoint_c"] = pdc_setpoint
                    st["target_pdc_setpoint_c"] = regime_sp
                    st["calculated_target_lwt_c"] = round(live_lwt_now, 1)
            target_lwt = float(st["calculated_target_lwt_c"])
        else:
            target_lwt = _clamp_target_lwt(ref_tin, cfg, oat=float(oat), model=tm_model)
            min_lwt_floor = float(cfg.get("min_target_lwt_c") or 24.0)
            if cfg.get("fine_shift_tuning_enabled", True):
                regime_sp, target_shift, actual_regime_lwt = compute_optimal_sp_and_shift_for_target_lwt(
                    target_lwt_c=target_lwt,
                    oat_c=float(oat),
                    slope=float(curve_slope),
                    base_shift=0,
                    allowed_shifts=(-1, 0, 1),
                    min_lwt_floor_c=min_lwt_floor,
                )
            else:
                target_shift = int(round(float(curve_shift)))
                regime_sp = compute_inverse_setpoint_for_target_lwt(
                    target_lwt_c=target_lwt,
                    oat_c=float(oat),
                    slope=float(curve_slope),
                    shift=float(target_shift),
                    min_lwt_floor_c=min_lwt_floor,
                )
                actual_regime_lwt = compute_wo1c_lwt(float(oat), float(regime_sp), float(curve_slope), float(target_shift))
            target_lwt = round(actual_regime_lwt, 1)
            pdc_setpoint = regime_sp
            st["calculated_target_lwt_c"] = target_lwt
            st["calculated_pdc_setpoint_c"] = pdc_setpoint
            st["target_pdc_setpoint_c"] = regime_sp
            st["calculated_curve_shift"] = target_shift
    else:
        target_lwt = float(st.get("calculated_target_lwt_c") or 32.0)
        target_shift = int(round(float(curve_shift)))
        pdc_setpoint = int(round(float(cfg.get("comfort_target_temp_c") or 21.0)))
        regime_sp = pdc_setpoint

    # Evaluate Weather-Aware Dynamic Window, Anti-Short-Cycle & Predictive Plan (fail-safe wrapped)
    weather_plan: dict[str, Any] = {
        "available": False,
        "effective_window_start": str(cfg.get("cop_window_start") or "11:00"),
        "effective_window_end": str(cfg.get("cop_window_end") or "16:00"),
        "in_window_now": _is_in_cop_window(now_local, cfg),
        "short_cycle_action": "normal",
        "prearm_recommended": False,
        "defer_recommended": False,
        "decision_summary": f"Finestra statica {cfg.get('cop_window_start', '11:00')}–{cfg.get('cop_window_end', '16:00')}",
        "decision_trace": [],
    }
    try:
        from scripts.weather_planner import evaluate_weather_plan
        eval_state = st.get("state") or "IDLE"
        weather_plan = evaluate_weather_plan(
            now_local=now_local,
            t_in_c=float(t_in) if t_in is not None else None,
            current_oat_c=float(oat),
            cur_state=eval_state,
            cfg=cfg,
            thermal_model=tm_model,
            recent_samples=recent,
            st=st,
            dry_run=dry_run,
            cache_file=weather_cache_file,
        )
        st["weather_plan"] = weather_plan
        today_str_loc = now_local.strftime("%Y-%m-%d")
        # Latch daily committed_window ONLY during active heating or inside lock horizon in ARMED
        # (never prematurely freeze a 05:00 draft window while house is still in IDLE).
        if mode == "away_antifrost" and (st.get("state") == "HEATING_SYNC" or (st.get("state") == "ARMED" and weather_plan.get("window_locked"))):
            st["committed_window_date"] = today_str_loc
            st["committed_window_start"] = weather_plan.get("committed_window_start") or weather_plan.get("effective_window_start")
            st["committed_window_end"] = weather_plan.get("committed_window_end") or weather_plan.get("effective_window_end")
        elif st.get("state") == "IDLE" and st.get("committed_window_date") == today_str_loc:
            st["committed_window_date"] = None
            st["committed_window_start"] = None
            st["committed_window_end"] = None
        if weather_plan.get("was_postponed_now"):
            st["window_postponed_date"] = today_str_loc
    except Exception as wp_err:
        logger.warning("Valutazione weather_planner fallita (fallback statico): %s", wp_err)

    wx_hourly: list[dict[str, Any]] = []
    wx_bias = 0.0
    wx_frost_scale = 1.0
    try:
        from scripts.weather_planner import load_weather_hourly_for_eta
        wx_hourly, wx_bias, wx_frost_scale = load_weather_hourly_for_eta(weather_cache_file)
    except Exception:
        wx_hourly, wx_bias, wx_frost_scale = [], 0.0, 1.0

    st["comfort_eta"] = compute_comfort_warmup_eta(
        t_in_c=float(t_in) if t_in is not None else None,
        target_temp_c=float(cfg.get("comfort_target_temp_c") or 21.0),
        oat_c=float(oat),
        boost_lwt_c=float(cfg.get("comfort_normal_max_lwt_c") or 39.5),
        dhw_temp_c=sample.get("dhw_storage_temp_c"),
        dhw_target_c=float(cfg.get("comfort_dhw_temp_c") or 45.0),
        started_utc=st.get("comfort_started_utc"),
        now_utc=now_utc,
        start_temp_c=st.get("comfort_start_temp_c"),
        dhw_enabled=bool(cfg.get("comfort_dhw_enabled", False)),
        weather_hourly=wx_hourly,
        oat_bias_c=wx_bias,
        frost_penalty_scale=wx_frost_scale,
        ramp_mode=str(cfg.get("comfort_ramp_mode") or "eco"),
    )

    if not cfg.get("enabled"):
        dhw_t_dis = sample.get("dhw_storage_temp_c")
        if dhw_t_dis is not None and float(dhw_t_dis) >= 59.0:
            st["dhw_last_legionella_ok_utc"] = now_iso
            st["dhw_idle_since_utc"] = None
            st["legionella_postponed_until_night_date"] = None
            st["legionella_scheduled_night_date"] = None
            st["legionella_last_error"] = None
            st["legionella_max_temp_c"] = round(float(dhw_t_dis), 1)
            if str(st.get("legionella_status") or "") in ("running", "pending_immediate", "postponed_tonight", "waiting_preheat", "scheduled_night"):
                st["legionella_status"] = "completed"
                st["legionella_started_utc"] = None
                st["legionella_last_rise_utc"] = None
        st["state"] = "DISABLED"
        st["active_mode_profile"] = "disabled"
        st["quota_guard_active"] = False
        st["below_threshold_since_utc"] = None
        return save_state(st)

    st["active_mode_profile"] = mode
    if mode == "away_antifrost" and st.get("state") in ("DISABLED", "COMFORT_ACTIVE", "SUMMER_DHW"):
        st["state"] = "IDLE"
        st["state_since_utc"] = now_iso
        st["last_action_reason"] = "Autopilota attivato: monitoraggio standby in corso."

    if t_in is None:
        st["last_action_reason"] = "Temperatura BTicino non disponibile; nessuna transizione."
        return save_state(st)

    t_in_f = float(t_in)

    if mode == "comfort_home":
        _run_comfort_home_tick(
            cfg=cfg,
            st=st,
            sample=sample,
            t_in_f=t_in_f,
            oat=float(oat),
            curve_slope=float(curve_slope),
            curve_shift=float(curve_shift),
            slope_c_h=slope_c_h,
            gf_active=gf_active,
            now_utc=now_utc,
            dry_run=dry_run,
            recent_samples=recent,
            now_local=now_local,
            weather_hourly=wx_hourly,
            oat_bias_c=wx_bias,
        )
    elif mode == "summer_dhw":
        _run_summer_dhw_tick(
            cfg=cfg,
            st=st,
            sample=sample,
            gf_active=gf_active,
            now_utc=now_utc,
            now_local=now_local,
            dry_run=dry_run,
        )
    else:
        cur_state = st["state"]
        eff_win_start = str(weather_plan.get("effective_window_start") or cfg.get("cop_window_start") or "11:00")
        eff_win_end = str(weather_plan.get("effective_window_end") or cfg.get("cop_window_end") or "16:00")

        # ---------------- STATE MACHINE ----------------
        if cur_state == "IDLE":
            # Edge case 1: autonomous PdC frost protection actively running compressor/P1 and overheating buffer
            prim_rot = float(sample.get("primary_pump_rotation_percent") or 0)
            if (comp_active == 1 or (frost_status == "on" and prim_rot > 0)) and buf_temp is not None and float(buf_temp) >= float(cfg["antifrost_pdc_assist_buffer_c"]) and gf_active == 0:
                if not dry_run:
                    ok, msg = _apply_antifrost_assist_grundfos(cfg)
                    record_api_usage(b_reads=1, b_writes=1, event_label="ap_antifrost_assist", state_dict=st)
                    if ok:
                        st["bticino_allow_on_until_utc"] = (now_utc + timedelta(minutes=32)).isoformat()
                    st["last_action_utc"] = now_iso
                    st["last_action_reason"] = f"Assist antigelo PdC (Puffer {buf_temp}°C): Grundfos aperta 30 min ({msg})"
                else:
                    st["bticino_allow_on_until_utc"] = (now_utc + timedelta(minutes=32)).isoformat()
                    st["last_action_reason"] = "[DRY-RUN] Assist antigelo PdC -> Grundfos 30 min"

            # Edge case 2: Smart Grundfos Anti-Seize during prolonged mild idle periods (replaces daily 08:00 BTicino schedule)
            anti_seize_days = int(cfg.get("anti_seize_days") or 0)
            if anti_seize_days > 0 and gf_active == 0 and 12 <= now_local.hour <= 12 and now_local.minute < 45:
                last_gf_dt = _parse_iso(st.get("last_grundfos_run_utc")) or _parse_iso(st.get("state_since_utc"))
                last_as_dt = _parse_iso(st.get("last_anti_seize_utc"))
                days_idle = ((now_utc - last_gf_dt).total_seconds() / 86400.0) if last_gf_dt else 0.0
                as_cooldown_ok = last_as_dt is None or ((now_utc - last_as_dt).total_seconds() / 3600.0) >= 24.0
                if days_idle >= anti_seize_days and as_cooldown_ok:
                    if not dry_run:
                        ok_as, msg_as = _apply_anti_seize_grundfos(cfg, duration_minutes=15)
                        record_api_usage(b_reads=1, b_writes=1, event_label="ap_anti_seize", state_dict=st)
                        if ok_as:
                            st["last_anti_seize_utc"] = now_iso
                            st["last_grundfos_run_utc"] = now_iso
                            st["bticino_allow_on_until_utc"] = (now_utc + timedelta(minutes=17)).isoformat()
                            st["last_action_utc"] = now_iso
                            st["last_action_reason"] = f"Anti-grippaggio Grundfos (ferma da {days_idle:.1f} gg): avvio 15 min a PdC spenta."
                    else:
                        st["bticino_allow_on_until_utc"] = (now_utc + timedelta(minutes=17)).isoformat()
                        st["last_action_reason"] = f"[DRY-RUN] Anti-grippaggio Grundfos ({days_idle:.1f} gg idle)"

            if t_in_f <= float(cfg["t_min_c"]):
                below_dt = _parse_iso(st.get("below_threshold_since_utc"))
                if below_dt is None:
                    st["below_threshold_since_utc"] = now_iso
                    st["last_action_reason"] = f"T interna {t_in_f:.1f}°C <= {cfg['t_min_c']}°C: inizio conferma ({cfg['debounce_minutes']} min)."
                else:
                    held_min = (now_utc - below_dt).total_seconds() / 60.0
                    if held_min >= float(cfg["debounce_minutes"]):
                        st["state"] = "ARMED"
                        st["state_since_utc"] = now_iso
                        st["armed_by_prearm"] = False
                        st["last_action_reason"] = f"Richiesta calore confermata da {held_min:.0f} min (T={t_in_f:.1f}°C). Attesa finestra COP ({eff_win_start}–{eff_win_end}) / emergenza."
            elif cfg.get("predictive_prearm_enabled", True) and weather_plan.get("prearm_recommended"):
                st["state"] = "ARMED"
                st["state_since_utc"] = now_iso
                st["below_threshold_since_utc"] = now_iso
                st["armed_by_prearm"] = True
                st["last_action_utc"] = now_iso
                st["last_action_reason"] = weather_plan.get("prearm_reason") or weather_plan.get("decision_summary")
            else:
                st["below_threshold_since_utc"] = None
                st["armed_by_prearm"] = False
                st["last_action_reason"] = f"Standby OK: T={t_in_f:.1f}°C > {cfg['t_min_c']}°C (pendenza {slope_c_h:+.2f}°C/h). {weather_plan.get('decision_summary', '')}".strip()

            bt_guard_note = _enforce_bticino_idle_antifrost(
                cfg=cfg,
                st=st,
                sample=sample,
                gf_active=gf_active,
                now_utc=now_utc,
                event_label="ap_idle_bticino_reassert",
                dry_run=dry_run,
            )
            if bt_guard_note:
                st["last_action_reason"] = f"{st.get('last_action_reason', '')}{bt_guard_note}"

        elif cur_state == "ARMED":
            prearm_hold = bool(
                cfg.get("predictive_prearm_enabled", True)
                and (weather_plan.get("prearm_recommended") or st.get("armed_by_prearm"))
                and weather_plan.get("in_window_now")
                and t_in_f <= float(cfg["t_min_c"]) + float(cfg.get("prearm_max_above_tmin_c") or 0.6) + 0.15
            )
            if t_in_f >= float(cfg["t_min_c"]) + 0.3 and not prearm_hold:
                st["state"] = "IDLE"
                st["state_since_utc"] = now_iso
                st["below_threshold_since_utc"] = None
                st["armed_by_prearm"] = False
                st["last_action_reason"] = f"Rientro termico spontaneo (T={t_in_f:.1f}°C): ritorno in IDLE."
            else:
                in_cop = _is_in_cop_window(now_local, cfg, start_override=eff_win_start, end_override=eff_win_end)
                is_emergency = t_in_f <= float(cfg["t_emergency_c"])
                projected_6h = t_in_f + (slope_c_h * 6.0)
                is_steep_drop = (
                    t_in_f <= float(cfg["t_min_c"]) - 0.2
                    and slope_c_h <= float(cfg["rapid_drop_slope_c_per_h"])
                    and projected_6h < float(cfg["t_emergency_c"])
                )

                short_cycle_action = str(weather_plan.get("short_cycle_action") or "normal")
                should_defer_sc = (not is_emergency and not is_steep_drop and in_cop and short_cycle_action == "defer_short_cycle")
                should_defer_wx = (not is_emergency and not is_steep_drop and in_cop and not should_defer_sc and bool(weather_plan.get("defer_recommended")))

                if should_defer_sc:
                    st["last_action_reason"] = weather_plan.get("decision_summary") or "Rinvio anti-micro-ciclo a domani."
                elif should_defer_wx:
                    st["weather_deferred_date"] = now_local.strftime("%Y-%m-%d")
                    st["last_action_utc"] = now_iso
                    st["last_action_reason"] = weather_plan.get("defer_reason") or weather_plan.get("decision_summary")
                elif in_cop or is_emergency or is_steep_drop:
                    trigger_why = "Emergenza Gelo" if is_emergency else ("Crollo Rapido Notturno" if is_steep_drop else ("Pre-Armamento Predittivo" if st.get("armed_by_prearm") else "Finestra Alto COP"))
                    run_win_start = eff_win_start
                    run_win_end = eff_win_end
                    if (not is_emergency and not is_steep_drop) and short_cycle_action == "extend_short_cycle" and weather_plan.get("extended_end_hhmm"):
                        run_win_end = str(weather_plan["extended_end_hhmm"])
                        trigger_why = f"{trigger_why} + Estensione Anti-Short-Cycle ({run_win_end})"

                    # Soft-Start Anti-Overshoot:
                    # Counter-audit verified on 21/11, 24/11 & 26/11 logs that lowering SP on cold starts does NOT
                    # reduce the 0-20m PI ramp (always 81-88%), and in cold/humid frosting weather (frost_risk MEDIO/ALTO)
                    # holding LWT lower before Defrost #1 (~min 35-40) reduces BPHE reserve. Therefore skip Soft-Start
                    # down-step when frosting risk is MEDIO/ALTO and regime_sp <= 14.
                    start_sp = regime_sp
                    start_lwt = target_lwt
                    today_frost_risk = str(((weather_plan.get("today_window") or {}).get("frost_risk")) or "").upper()
                    oat_frost_lim = float(cfg.get("defrost_guard_oat_max_c") or 5.5)
                    skip_ss_for_bphe = (float(oat) <= oat_frost_lim and today_frost_risk in ("MEDIO", "ALTO") and regime_sp <= 14)
                    if (
                        cfg.get("soft_start_enabled", True)
                        and not skip_ss_for_bphe
                        and buf_temp is not None
                        and float(buf_temp) < target_lwt - 5.0
                    ):
                        ss_floor = float(cfg.get("soft_start_min_lwt_c") or 22.8)
                        soft_lwt_cap = max(ss_floor, min(target_lwt, float(buf_temp) + 10.5))
                        soft_sp = compute_inverse_setpoint_for_target_lwt(
                            target_lwt_c=soft_lwt_cap,
                            oat_c=float(oat),
                            slope=float(curve_slope),
                            shift=float(target_shift),
                            min_lwt_floor_c=ss_floor,
                        )
                        max_drop = 1 if (regime_sp <= 13 and float(oat) <= oat_frost_lim) else 2
                        start_sp = max(soft_sp, max(regime_sp - max_drop, 12))
                        start_sp = min(regime_sp, start_sp)
                        start_lwt = compute_wo1c_lwt(float(oat), float(start_sp), float(curve_slope), float(target_shift))

                    if not dry_run:
                        ok, msg = _apply_start_heating(
                            cfg,
                            start_sp,
                            now_local,
                            is_emergency=(is_emergency or is_steep_drop),
                            active_start_hhmm=run_win_start,
                            active_end_hhmm=run_win_end,
                            target_shift=target_shift,
                            cur_slope=float(curve_slope),
                            cur_shift=float(curve_shift),
                        )
                        emerg_flag = bool(is_emergency or is_steep_drop)
                        sched_changed = emerg_flag or (
                            run_win_start != str(cfg.get("cop_window_start", "11:00"))
                            or run_win_end != str(cfg.get("cop_window_end", "16:00"))
                        )
                        shift_changed = int(target_shift) != int(round(float(curve_shift)))
                        record_api_usage(
                            v_reads=(6 if sched_changed else 4) + (2 if shift_changed else 0),
                            v_writes=(4 if sched_changed else 3) + (1 if shift_changed else 0),
                            b_reads=1,
                            b_writes=1,
                            event_label="ap_start_heating",
                            state_dict=st,
                        )
                        if ok:
                            st["state"] = "HEATING_SYNC"
                            st["bticino_allow_on_until_utc"] = None
                            st["state_since_utc"] = now_iso
                            st["cycle_started_utc"] = now_iso
                            st["cycle_is_emergency"] = emerg_flag
                            st["armed_by_prearm"] = False
                            st["active_window_start_local"] = run_win_start
                            st["active_window_end_local"] = run_win_end
                            st["base_window_end_local"] = run_win_end
                            st["weather_deferred_date"] = None
                            st["min_end_temp_extended"] = False
                            st["min_end_ext_count"] = 0
                            st["target_pdc_setpoint_c"] = regime_sp
                            st["calculated_pdc_setpoint_c"] = start_sp
                            st["calculated_target_lwt_c"] = start_lwt
                            st["calculated_curve_shift"] = target_shift
                            st["soft_start_last_step_utc"] = now_iso
                            st["cycle_defrost_episodes"] = 0
                            st["prev_phase_was_defrost"] = False
                            st["last_defrost_ended_utc"] = None
                            st["clean_finish_started_utc"] = None
                            st["cold_evap_minutes_since_defrost"] = 0.0
                            st["prev_heating_tick_utc"] = None
                            st["soft_curve_trim_k"] = 0
                            st["soft_curve_last_trim_utc"] = None
                            st["last_action_utc"] = now_iso
                            soft_note = f" (Soft-Start da {start_sp}°C -> regime {regime_sp}°C)" if start_sp < regime_sp else ""
                            sh_note = f", Shift={target_shift:+d}" if target_shift != 0 else ""
                            st["last_action_reason"] = f"Avvio ciclo ({trigger_why}): Target Acqua {start_lwt}°C (SP={start_sp}°C{sh_note}){soft_note}. {msg}"
                        else:
                            st["last_action_reason"] = f"Errore avvio ciclo ({trigger_why}): {msg}"
                    else:
                        st["state"] = "HEATING_SYNC"
                        st["bticino_allow_on_until_utc"] = None
                        st["state_since_utc"] = now_iso
                        st["cycle_started_utc"] = now_iso
                        st["cycle_is_emergency"] = bool(is_emergency or is_steep_drop)
                        st["armed_by_prearm"] = False
                        st["active_window_start_local"] = run_win_start
                        st["active_window_end_local"] = run_win_end
                        st["base_window_end_local"] = run_win_end
                        st["weather_deferred_date"] = None
                        st["min_end_temp_extended"] = False
                        st["min_end_ext_count"] = 0
                        st["target_pdc_setpoint_c"] = regime_sp
                        st["calculated_pdc_setpoint_c"] = start_sp
                        st["calculated_target_lwt_c"] = start_lwt
                        st["calculated_curve_shift"] = target_shift
                        st["soft_start_last_step_utc"] = now_iso
                        st["cycle_defrost_episodes"] = 0
                        st["prev_phase_was_defrost"] = False
                        st["last_defrost_ended_utc"] = None
                        st["clean_finish_started_utc"] = None
                        st["cold_evap_minutes_since_defrost"] = 0.0
                        st["prev_heating_tick_utc"] = None
                        st["soft_curve_trim_k"] = 0
                        sh_note = f",Sh={target_shift:+d}" if target_shift != 0 else ""
                        st["last_action_reason"] = f"[DRY-RUN] Avvio ({trigger_why}) LWT={start_lwt}°C (SP={start_sp}->{regime_sp}°C{sh_note})"

                if st["state"] == "ARMED":
                    bt_guard_note = _enforce_bticino_idle_antifrost(
                        cfg=cfg,
                        st=st,
                        sample=sample,
                        gf_active=gf_active,
                        now_utc=now_utc,
                        event_label="ap_idle_bticino_reassert",
                        dry_run=dry_run,
                    )
                    if bt_guard_note:
                        st["last_action_reason"] = f"{st.get('last_action_reason', '')}{bt_guard_note}"

        elif cur_state == "HEATING_SYNC":
            cycle_dt = _parse_iso(st.get("cycle_started_utc")) or now_utc
            elapsed_min = (now_utc - cycle_dt).total_seconds() / 60.0
            is_emerg_cycle = bool(st.get("cycle_is_emergency"))

            # Track distinct defrost episodes inside this cycle
            is_defrost_now = "defrost" in comp_phase
            if is_defrost_now and not bool(st.get("prev_phase_was_defrost")):
                st["cycle_defrost_episodes"] = int(st.get("cycle_defrost_episodes") or 0) + 1
            elif bool(st.get("prev_phase_was_defrost")) and not is_defrost_now:
                st["last_defrost_ended_utc"] = now_iso
                st["cold_evap_minutes_since_defrost"] = 0.0
            st["prev_phase_was_defrost"] = is_defrost_now

            # Evaporator icing accumulator: integrates ONLY compressor minutes with genuine rapid frosting
            # (T_suction <= -5.5 C, or OAT <= 2.5 C when suction sensor is missing). Nov 30 logs proved that
            # at T_suc = -2..-4 C the WO1C runs >85m without triggering defrost, so waiting at -1.5 C was ineffective.
            evap_icing_now = (
                (suction_temp is not None and float(suction_temp) <= -5.5)
                or (suction_temp is None and float(oat) <= 2.5)
            )
            prev_tick_dt = _parse_iso(st.get("prev_heating_tick_utc"))
            had_prev_icing_tick = prev_tick_dt is not None
            dt_tick_min = 0.0
            if prev_tick_dt is not None:
                dt_tick_min = max(0.0, min(15.0, (now_utc - prev_tick_dt).total_seconds() / 60.0))
            if comp_active == 1 and not is_defrost_now and evap_icing_now:
                st["cold_evap_minutes_since_defrost"] = round(float(st.get("cold_evap_minutes_since_defrost") or 0.0) + dt_tick_min, 1)
            st["prev_heating_tick_utc"] = now_iso

            # Re-assert Grundfos ON only if truly dropped (and setpoint actually fell below room + 2 C)
            bt_sp_live = sample.get("indoor_setpoint_bticino_c")
            if gf_active == 0 and elapsed_min >= 5 and (bt_sp_live is None or float(bt_sp_live) < t_in_f + 2.0) and not dry_run:
                b_conn = BTicinoConnector()
                rem_min = max(30, int(cfg["max_cycle_minutes"] - elapsed_min) + int(cfg["puffer_drain_minutes"]))
                b_conn.set_thermostat_setpoint(float(cfg["bticino_force_on_temp_c"]), mode="manual", duration_minutes=rem_min)
                record_api_usage(b_reads=1, b_writes=1, event_label="ap_reassert_grundfos", state_dict=st)

            # 1) Controlled Soft-Start Ramp-Up (+1 C setpoint step toward regime_sp if no defrost derating active)
            cur_trim = int(st.get("soft_curve_trim_k") or 0)
            soft_stepped_now = False
            if (
                cfg.get("soft_start_enabled", True)
                and cur_trim == 0
                and pdc_setpoint < regime_sp
                and not is_defrost_now
            ):
                last_step_dt = _parse_iso(st.get("soft_start_last_step_utc")) or cycle_dt
                step_elapsed = (now_utc - last_step_dt).total_seconds() / 60.0
                step_min = float(cfg.get("soft_start_step_minutes") or 25)
                buf_caught_up = buf_temp is not None and float(buf_temp) >= (target_lwt - 1.2)
                if step_elapsed >= step_min or (step_elapsed >= 12.0 and buf_caught_up):
                    next_sp = min(regime_sp, pdc_setpoint + 1)
                    next_lwt = compute_wo1c_lwt(float(oat), float(next_sp), float(curve_slope), float(target_shift))
                    if not dry_run:
                        v_conn = ViessmannConnector()
                        v_conn.connect()
                        ok_r, _ = v_conn.set_reduced_temperature(float(next_sp))
                        ok_n, _ = v_conn.set_normal_temperature(float(next_sp))
                        record_api_usage(v_reads=3, v_writes=2, event_label="ap_soft_start_step", state_dict=st)
                        if ok_r or ok_n:
                            pdc_setpoint = next_sp
                            target_lwt = next_lwt
                            st["calculated_pdc_setpoint_c"] = next_sp
                            st["calculated_target_lwt_c"] = next_lwt
                            st["soft_start_last_step_utc"] = now_iso
                            st["last_action_utc"] = now_iso
                            st["last_action_reason"] = f"Soft-Start step +1°C -> SP={next_sp}°C (Target Acqua {next_lwt}°C, Puffer {buf_temp}°C)."
                            soft_stepped_now = True
                    else:
                        pdc_setpoint = next_sp
                        target_lwt = next_lwt
                        st["calculated_pdc_setpoint_c"] = next_sp
                        st["calculated_target_lwt_c"] = next_lwt
                        st["soft_start_last_step_utc"] = now_iso
                        st["last_action_reason"] = f"[DRY-RUN] Soft-Start +1°C -> SP={next_sp}°C (LWT={next_lwt}°C)"
                        soft_stepped_now = True

            # 2) Defrost-Aware Derating & Anti-Overshoot Soft Curve Trim
            # CRITICAL HYSTERESIS SAFETY RULE: Never lower Target LWT while buffer_temp_c > new_lwt + 1.0 K,
            # otherwise WO1C trips its +2.5 K upper buffer cutoff immediately! Wait until buffer is near/below
            # new_lwt (e.g. right after a defrost or during steady modulation) before stepping down -1 C.
            soft_trimmed_now = False
            if not soft_stepped_now and elapsed_min >= 15:
                max_trim = int(cfg.get("soft_curve_max_shift_delta_k") or 2)
                last_trim_dt = _parse_iso(st.get("soft_curve_last_trim_utc"))
                cooldown_min = float(cfg.get("soft_curve_cooldown_minutes") or 45)
                cooldown_ok = last_trim_dt is None or ((now_utc - last_trim_dt).total_seconds() / 60.0) >= cooldown_min

                # Configurable Hydraulic & Defrost-BPHE safety floor (no hardcoded magic numbers):
                # Defaults (22.0 C / +13.5 K) keep BPHE outlet LWT >= 13-14 C during reverse-cycle defrost
                # and stay above the measured inverter minimum continuous floor (~38%).
                bphe_floor = float(cfg.get("defrost_min_safe_lwt_c") or 23.0)
                min_dt_rad = float(cfg.get("defrost_min_delta_k") or 13.5)
                min_safe_lwt = max(bphe_floor, t_in_f + min_dt_rad)
                candidate_sp = max(11, pdc_setpoint - 1)
                candidate_lwt = compute_wo1c_lwt(float(oat), float(candidate_sp), float(curve_slope), float(target_shift))
                # Dual WO1C full-buffer saturation guard (verified on Nov 21 & Nov 24 logs):
                # WO1C trips switch-off (param 7209) when BOTH buffer top exceeds target AND return (EWT / bottom) reaches target.
                buf_safe = (buf_temp is None) or (float(buf_temp) <= candidate_lwt + 1.0)
                ewt_safe = (ewt_temp is None) or (float(ewt_temp) <= candidate_lwt - 0.8)
                hysteresis_safe = buf_safe and ewt_safe
                floor_ok = candidate_lwt >= min_safe_lwt and candidate_sp < pdc_setpoint

                # Trigger A: Defrost Guard in humid cold air (breaks 88% <-> defrost resonance loop)
                defrost_thresh = int(cfg.get("defrost_trim_threshold_count") or 2)
                oat_frost_max = float(cfg.get("defrost_guard_oat_max_c") or 5.5)
                evap_dep = (float(oat) - float(suction_temp)) if suction_temp is not None else 0.0
                defrost_overload = (
                    bool(cfg.get("defrost_guard_enabled", True))
                    and float(oat) <= oat_frost_max
                    and (
                        int(st.get("cycle_defrost_episodes") or 0) >= defrost_thresh
                        or (evap_dep >= 13.0 and (comp_mod or 0) >= 75.0)
                    )
                )

                # Trigger B: Indoor temperature approaching T_max fast
                overshoot_risk = (
                    bool(cfg.get("soft_curve_tuning_enabled", True))
                    and (
                        (slope_c_h > 0.30 and t_in_f >= float(cfg["t_min_c"]) + 0.4)
                        or (t_in_f >= float(cfg["t_max_c"]) - 0.1)
                    )
                )

                if (defrost_overload or overshoot_risk) and cooldown_ok and hysteresis_safe and floor_ok and abs(cur_trim - 1) <= max_trim:
                    why_trim = (
                        f"Defrost Guard ({st.get('cycle_defrost_episodes', 0)} brin., ΔEvap={evap_dep:.0f}K)"
                        if defrost_overload
                        else "Self-tuning soft anti-overshoot"
                    )
                    if not dry_run:
                        v_conn = ViessmannConnector()
                        v_conn.connect()
                        ok_r, _ = v_conn.set_reduced_temperature(float(candidate_sp))
                        ok_n, _ = v_conn.set_normal_temperature(float(candidate_sp))
                        record_api_usage(v_reads=3, v_writes=2, event_label="ap_soft_curve_trim", state_dict=st)
                        if ok_r or ok_n:
                            st["soft_curve_trim_k"] = cur_trim - 1
                            st["soft_curve_last_trim_utc"] = now_iso
                            st["calculated_pdc_setpoint_c"] = candidate_sp
                            st["calculated_target_lwt_c"] = candidate_lwt
                            st["last_action_utc"] = now_iso
                            st["last_action_reason"] = f"{why_trim}: ridotto SP −1°C -> {candidate_sp}°C (Target Acqua {candidate_lwt}°C) per modulare dolce senza stacchi."
                            soft_trimmed_now = True
                    else:
                        st["soft_curve_trim_k"] = cur_trim - 1
                        st["soft_curve_last_trim_utc"] = now_iso
                        st["calculated_pdc_setpoint_c"] = candidate_sp
                        st["calculated_target_lwt_c"] = candidate_lwt
                        st["last_action_reason"] = f"[DRY-RUN] {why_trim} -> SP={candidate_sp}°C (LWT={candidate_lwt}°C)"
                        soft_trimmed_now = True

            ext_count = int(st.get("min_end_ext_count") or (1 if st.get("min_end_temp_extended") else 0))
            min_end_t = float(cfg.get("min_cycle_end_temp_c") or 0.0)
            base_max_min = float(cfg["max_cycle_minutes"])
            effective_max_min = base_max_min + (60.0 * ext_count)
            hard_cap_min = base_max_min + 120.0

            stop_target = (t_in_f >= float(cfg["t_max_c"])) and not soft_trimmed_now
            if cfg.get("soft_curve_tuning_enabled") and t_in_f < float(cfg["t_max_c"]) + 0.2:
                if abs(int(st.get("soft_curve_trim_k") or 0)) < int(cfg.get("soft_curve_max_shift_delta_k") or 2):
                    stop_target = False

            # Early clean exit while running inside a min-end-temp extension once min_end_t (e.g. 8.2 C) is reached.
            # Use base_window_end_local (original pre-extension end) because weather_planner locks eff_win_end
            # to the already-extended active_window_end_local during HEATING_SYNC!
            base_win_end = str(st.get("base_window_end_local") or cfg.get("cop_window_end") or "16:00")
            stop_ext_target = (
                ext_count > 0
                and min_end_t > 0.0
                and t_in_f >= min_end_t
                and (elapsed_min >= base_max_min or _is_past_cop_window_end(now_local, cfg, end_override=base_win_end))
            )
            if stop_ext_target:
                stop_target = True

            stop_max_dur = elapsed_min >= effective_max_min
            active_win_end = str(st.get("active_window_end_local") or eff_win_end)
            stop_window = (not is_emerg_cycle) and _is_past_cop_window_end(now_local, cfg, end_override=active_win_end)

            cur_local_min = now_local.hour * 60 + now_local.minute
            active_win_end_min = _hhmm_to_minutes(active_win_end)
            # Pre-trigger extension 15 min BEFORE schedule/duration expiry so WO1C internal clock drift
            # (~3-5 min ahead) never switches active_program -> standby and causes an avoidable stop/restart!
            ext_lead_min = 15
            near_window_end = (not is_emerg_cycle) and (cur_local_min >= active_win_end_min - ext_lead_min)
            near_max_dur = elapsed_min >= (effective_max_min - float(ext_lead_min))

            ext_refusal_note = None
            if (
                (stop_window or stop_max_dur or near_window_end or near_max_dur)
                and not stop_target
                and min_end_t > 0.0
                and t_in_f < min_end_t
                and ext_count < 2
                and elapsed_min < hard_cap_min
                and cur_local_min < _hhmm_to_minutes("18:30")
            ):
                # Weather-aware extension gate: extend +60 min (up to 2x, max 18:30 / +120m) ONLY IF:
                # (A) stopping now risks falling below safe_floor before tomorrow's window, OR
                # (B) the upcoming extra hour's COP is within arbitrage tolerance of tomorrow's COP
                # (fallback when weather unavailable: allow 1 unconditional +60 min step).
                wx_avail = bool(weather_plan.get("available"))
                safe_floor = float(cfg["t_emergency_c"]) + float(cfg.get("prearm_emergency_margin_c") or 0.4)
                proj_min = (weather_plan.get("projection_to_tomorrow") or {}).get("min_tin_c")
                next_h_cop = weather_plan.get("next_hour_cop_net")
                tom_cop = (weather_plan.get("tomorrow_window") or {}).get("avg_cop_net")
                arb_delta = float(cfg.get("weather_arbitrage_cop_delta") or 0.25)

                night_at_risk = (proj_min is not None and float(proj_min) < safe_floor)
                cop_extra_ok = (
                    next_h_cop is None
                    or tom_cop is None
                    or float(next_h_cop) >= (float(tom_cop) - arb_delta)
                )
                allow_ext = (night_at_risk or cop_extra_ok) if wx_avail else (ext_count == 0)

                if allow_ext:
                    if not st.get("base_window_end_local"):
                        st["base_window_end_local"] = active_win_end
                    ext_count += 1
                    ext_end_min = min(_hhmm_to_minutes("18:30"), max(active_win_end_min, cur_local_min) + 60)
                    new_end = f"{ext_end_min // 60:02d}:{ext_end_min % 60:02d}"
                    st["active_window_end_local"] = new_end
                    st["min_end_temp_extended"] = True
                    st["min_end_ext_count"] = ext_count
                    stop_window = False
                    stop_max_dur = False
                    why_ext = (
                        f"evita emergenza notte (min {float(proj_min):.1f}°C < {safe_floor:.1f}°C)"
                        if night_at_risk
                        else (
                            f"COP ora extra buono ({float(next_h_cop):.2f} vs dom {float(tom_cop):.2f})"
                            if (next_h_cop is not None and tom_cop is not None)
                            else "fallback meteo"
                        )
                    )
                    if not dry_run:
                        v_conn = ViessmannConnector()
                        v_conn.connect()
                        active_win_start = str(st.get("active_window_start_local") or eff_win_start)
                        hw_ext_end_min = min(23 * 60 + 50, ext_end_min + 10)
                        hw_ext_end = f"{hw_ext_end_min // 60:02d}:{hw_ext_end_min % 60:02d}"
                        v_conn.set_heating_schedule_simple(
                            days=[_weekday_code(now_local)],
                            start=_round_hhmm_10m(active_win_start, round_up=False),
                            end=_round_hhmm_10m(hw_ext_end, round_up=True),
                            mode="reduced",
                            clear=False,
                        )
                        # Also extend BTicino manual timer so Grundfos stays ON through extension + drain
                        b_conn = BTicinoConnector()
                        rem_bt_min = max(75, int((base_max_min + 60.0 * ext_count) - elapsed_min) + int(cfg["puffer_drain_minutes"]))
                        b_conn.set_thermostat_setpoint(
                            float(cfg["bticino_force_on_temp_c"]),
                            mode="manual",
                            duration_minutes=rem_bt_min,
                        )
                        record_api_usage(v_reads=2, v_writes=1, b_reads=1, b_writes=1, event_label="ap_min_end_ext", state_dict=st)
                        st["last_action_utc"] = now_iso
                    lead_tag = " (anticipo anti-stacco fascia)" if not (
                        _is_past_cop_window_end(now_local, cfg, end_override=active_win_end) or elapsed_min >= effective_max_min
                    ) else ""
                    st["last_action_reason"] = (
                        f"Estensione #{ext_count} T_min fine ciclo{lead_tag}: casa a {t_in_f:.1f}°C (<{min_end_t:.1f}°C), "
                        f"estendo fino alle {new_end} ({why_ext}; chiusura anticipata appena ≥{min_end_t:.1f}°C)."
                    )
                elif stop_window or stop_max_dur:
                    ext_refusal_note = (
                        f"stop preferito a estensione: notte sicura (min {float(proj_min):.1f}°C ≥ {safe_floor:.1f}°C) "
                        f"e domani COP migliore ({float(tom_cop):.2f} vs {float(next_h_cop):.2f})"
                    )

            # Defrost Clean-End Guard: avoid stopping right before WO1C's ~46m cumulative defrost timer,
            # which would leave a cold-start defrost pending for the next day. Hold up to +20m to finish
            # the impending defrost on a warm buffer (~25 C), then stop cleanly immediately after.
            # Evaporator-aware: holds ONLY if the evaporator is genuinely icing (T_suc <= -1.5 C) AND the
            # cumulative cold-evaporator timer is actually close to the ~46m trigger. Dry/mild air => no wait.
            clean_hold_active = False
            clean_done_note = None
            want_stop_now = bool(stop_target or stop_max_dur or stop_window)
            clean_cfg_on = bool(cfg.get("defrost_clean_finish_enabled", True)) and float(oat) <= float(cfg.get("defrost_clean_finish_oat_max_c", 5.0))
            if want_stop_now and clean_cfg_on and (comp_active == 1 or is_defrost_now):
                last_def_dt = _parse_iso(st.get("last_defrost_ended_utc")) or cycle_dt
                min_since_last_def = (now_utc - last_def_dt).total_seconds() / 60.0
                min_age = float(cfg.get("defrost_clean_finish_min_age_min", 30))
                max_wait = float(cfg.get("defrost_clean_finish_max_wait_min", 20))
                cf_start_dt = _parse_iso(st.get("clean_finish_started_utc"))
                cold_evap_min = float(st.get("cold_evap_minutes_since_defrost") or 0.0)
                had_cycle_defrost = st.get("last_defrost_ended_utc") is not None
                tsuc_txt = f"{float(suction_temp):.1f}°C" if suction_temp is not None else "n/d"
                wait_elapsed = 0.0

                if cf_start_dt is not None:
                    wait_elapsed = (now_utc - cf_start_dt).total_seconds() / 60.0
                    if (not is_defrost_now) and st.get("last_defrost_ended_utc") and min_since_last_def <= 3.5:
                        st["clean_finish_started_utc"] = None
                        clean_done_note = "Defrost finale completato a puffer caldo (timer WO1C azzerato)"
                    elif (not is_defrost_now) and suction_temp is not None and float(suction_temp) > 0.0:
                        st["clean_finish_started_utc"] = None
                        clean_done_note = f"Evaporatore non più in brina (T_suc {tsuc_txt} > 0°C): stop immediato"
                    elif is_defrost_now or wait_elapsed < max_wait:
                        clean_hold_active = True
                    else:
                        st["clean_finish_started_utc"] = None
                        clean_done_note = f"Attesa defrost terminata ({max_wait:.0f}m senza brina)"
                else:
                    legacy_time_match = (
                        had_cycle_defrost
                        and (min_age <= min_since_last_def <= 52.0)
                        and ((not had_prev_icing_tick) or (suction_temp is None) or cold_evap_min >= 15.0)
                    )
                    defrost_trigger_armed = evap_icing_now and (
                        legacy_time_match
                        or (min_age <= cold_evap_min <= 52.0)
                    )
                    if is_defrost_now or defrost_trigger_armed:
                        st["clean_finish_started_utc"] = now_iso
                        clean_hold_active = True
                        if (not is_emerg_cycle) and cur_local_min >= active_win_end_min - 25:
                            cf_end_min = min(_hhmm_to_minutes("23:50"), max(active_win_end_min, cur_local_min) + 30)
                            st["active_window_end_local"] = f"{cf_end_min // 60:02d}:{cf_end_min % 60:02d}"
                            if not dry_run:
                                v_conn = ViessmannConnector()
                                v_conn.connect()
                                active_win_start = str(st.get("active_window_start_local") or eff_win_start)
                                hw_cf_end_min = min(23 * 60 + 50, cf_end_min + 10)
                                hw_cf_end = f"{hw_cf_end_min // 60:02d}:{hw_cf_end_min % 60:02d}"
                                v_conn.set_heating_schedule_simple(
                                    days=[_weekday_code(now_local)],
                                    start=_round_hhmm_10m(active_win_start, round_up=False),
                                    end=_round_hhmm_10m(hw_cf_end, round_up=True),
                                    mode="reduced",
                                    clear=False,
                                )
                                b_conn = BTicinoConnector()
                                b_conn.set_thermostat_setpoint(
                                    float(cfg["bticino_force_on_temp_c"]),
                                    mode="manual",
                                    duration_minutes=int(max_wait) + int(cfg["puffer_drain_minutes"]) + 15,
                                )
                                record_api_usage(v_reads=2, v_writes=1, b_reads=1, b_writes=1, event_label="ap_clean_finish_ext", state_dict=st)
                                st["last_action_utc"] = now_iso
                        st["last_action_reason"] = (
                            f"❄️ Clean-End Guard: evaporatore in brina (T_suc {tsuc_txt}, {cold_evap_min:.0f}m freddi cumulati, "
                            f"{min_since_last_def:.0f}m dall'ultimo defrost) → rimando spegnimento max +{int(max_wait)}m "
                            f"per sbrinare a puffer caldo ed evitare defrost al prossimo avvio."
                        )
                if clean_hold_active and cf_start_dt is not None:
                    st["last_action_reason"] = (
                        f"❄️ Clean-End Guard attivo ({'sbrinamento in corso' if is_defrost_now else f'attesa brina {wait_elapsed:.0f}/{int(max_wait)}m, T_suc {tsuc_txt}'}): "
                        f"stop immediato appena terminato o se l'evaporatore esce dalla brina."
                    )

            if want_stop_now and not clean_hold_active:
                if stop_ext_target:
                    why = f"Target minimo fine ciclo raggiunto ({t_in_f:.1f}°C ≥ {min_end_t:.1f}°C in estensione)"
                elif stop_target:
                    why = "Target raggiunto"
                elif stop_max_dur:
                    why = f"Durata max raggiunta ({int(effective_max_min)}m)"
                else:
                    why = f"Fine finestra COP ({active_win_end})"
                if clean_done_note:
                    why = f"{why} — {clean_done_note}"
                if ext_refusal_note:
                    why = f"{why} — {ext_refusal_note}"
                if not dry_run:
                    ok, msg = _apply_stop_pdc_keep_drain(cfg)
                    record_api_usage(v_reads=2, v_writes=1, b_reads=1, b_writes=1, event_label="ap_stop_pdc_drain", state_dict=st)
                    st["last_action_utc"] = now_iso
                    st["last_action_reason"] = f"Stop PdC ({why}), avvio scarico puffer {cfg['puffer_drain_minutes']} min. {msg}"
                else:
                    st["last_action_reason"] = f"[DRY-RUN] Stop PdC ({why}) -> PUFFER_DRAIN"
                st["state"] = "PUFFER_DRAIN"
                st["state_since_utc"] = now_iso
                st["drain_started_utc"] = now_iso
                st["clean_finish_started_utc"] = None
                st["cold_evap_minutes_since_defrost"] = 0.0
                st["prev_heating_tick_utc"] = None

        elif cur_state == "PUFFER_DRAIN":
            drain_dt = _parse_iso(st.get("drain_started_utc")) or now_utc
            drain_min = (now_utc - drain_dt).total_seconds() / 60.0
            buf_cold = buf_temp is not None and float(buf_temp) <= float(cfg["puffer_drain_stop_temp_c"])
            if drain_min >= float(cfg["puffer_drain_minutes"]) or buf_cold:
                why = f"Puffer scarico ({buf_temp}°C)" if buf_cold else f"Timeout scarico ({drain_min:.0f} min)"
                if not dry_run:
                    ok, msg = _apply_full_idle_shutdown(cfg, cur_slope=float(curve_slope), cur_shift=float(curve_shift))
                    shift_rst = int(round(float(curve_shift))) != 0
                    record_api_usage(
                        v_reads=6 + (2 if shift_rst else 0),
                        v_writes=4 + (1 if shift_rst else 0),
                        b_reads=1,
                        b_writes=1,
                        event_label="ap_idle_shutdown",
                        state_dict=st,
                    )
                    st["last_action_utc"] = now_iso
                    st["last_action_reason"] = f"Ciclo completato ({why}) -> ritorno in IDLE. {msg}"
                else:
                    st["last_action_reason"] = f"[DRY-RUN] Fine ciclo ({why}) -> IDLE"
                st["state"] = "IDLE"
                st["bticino_allow_on_until_utc"] = None
                st["state_since_utc"] = now_iso
                st["below_threshold_since_utc"] = None
                st["cycle_started_utc"] = None
                st["drain_started_utc"] = None
                st["cycle_is_emergency"] = False
                st["armed_by_prearm"] = False
                st["active_window_start_local"] = None
                st["active_window_end_local"] = None
                st["base_window_end_local"] = None
                st["calculated_curve_shift"] = 0
                st["min_end_temp_extended"] = False
                st["min_end_ext_count"] = 0
                st["soft_curve_trim_k"] = 0
                st["soft_curve_last_trim_utc"] = None
                st["cycle_defrost_episodes"] = 0
                st["prev_phase_was_defrost"] = False
                st["last_defrost_ended_utc"] = None
                st["clean_finish_started_utc"] = None
                st["soft_start_last_step_utc"] = None
                # Auto-recalibrate physical mathematical model at end of every completed heating cycle
                if cfg.get("adaptive_model_enabled", True) and not dry_run:
                    try:
                        from scripts.thermal_model import update_model_from_log, recommend_operating_targets
                        new_m = update_model_from_log(write_file=True)
                        rec_post = recommend_operating_targets(new_m, t_in_f, float(oat), cfg)
                        st["thermal_model"] = {
                            "cycles_observed": new_m.get("cycles_observed", 0),
                            "confidence_pct": new_m.get("confidence_pct", 15),
                            "k_rad_kw_per_k": new_m.get("k_rad_kw_per_k"),
                            "inverter_min_mod_pct": new_m.get("inverter_min_mod_pct"),
                            "defrost_lwt_drop_p90_k": new_m.get("defrost_lwt_drop_p90_k"),
                            "ua_building_c_24h_per_k": new_m.get("ua_building_c_24h_per_k"),
                            "recommended_target_lwt_c": rec_post.get("recommended_target_lwt_c"),
                            "pred_autonomy_hours": rec_post.get("pred_autonomy_hours"),
                            "updated_utc": new_m.get("updated_utc"),
                        }
                    except Exception as me:
                        logger.warning("Aggiornamento thermal_model fallito: %s", me)

    # Evaluate Anti-Legionella conditional manager (passive detection, idle tracking, night/first-start trigger, anti-stall)
    _run_legionella_manager(
        cfg=cfg,
        st=st,
        sample=sample,
        now_utc=now_utc,
        now_local=now_local,
        dry_run=dry_run,
    )

    # ---------------- DYNAMIC CRON FREQUENCY + QUOTA GUARD ----------------
    next_state = st["state"]
    if st.get("legionella_status") == "running":
        desired_cron = int(cfg.get("cron_comfort_startup_minutes") or 3)
    elif mode == "comfort_home":
        started_dt = _parse_iso(st.get("comfort_started_utc")) or now_utc
        elapsed_h = (now_utc - started_dt).total_seconds() / 3600.0
        startup_h = float(cfg.get("comfort_startup_hours") or 5)
        if elapsed_h < startup_h:
            desired_cron = int(cfg.get("cron_comfort_startup_minutes") or 3)
        else:
            desired_cron = int(cfg.get("cron_comfort_steady_minutes") or 5)
    elif mode == "summer_dhw":
        desired_cron = int(cfg.get("cron_summer_minutes") or 15)
    else:
        if next_state in ("HEATING_SYNC", "PUFFER_DRAIN"):
            desired_cron = int(cfg["cron_active_minutes"])
        elif next_state == "ARMED":
            desired_cron = int(cfg["cron_armed_minutes"])
        else:
            desired_cron = int(cfg["cron_idle_minutes"])

    v_24h = compute_rolling_24h_viessmann_calls(st, now_utc)
    quota_guarded = False
    if v_24h >= 1300:
        if desired_cron < 10:
            quota_guarded = True
        desired_cron = max(desired_cron, 10)
    elif v_24h >= 1150:
        if desired_cron < 5:
            quota_guarded = True
        desired_cron = max(desired_cron, 5)
    st["quota_guard_active"] = quota_guarded

    if cfg.get("dynamic_cron_enabled") and st.get("current_cron_interval_min") != desired_cron:
        if not dry_run:
            ok_cron, msg_cron = update_cronjob_frequency(desired_cron)
            record_api_usage(cron_patches=1, event_label="ap_cron_adapt", state_dict=st)
            if ok_cron:
                st["current_cron_interval_min"] = desired_cron
            logger.info("Adattamento frequenza cron (%s/%s): %s", mode, next_state, msg_cron)
        else:
            st["current_cron_interval_min"] = desired_cron

    return save_state(st)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    recent = _load_recent_samples(limit=10)
    if recent:
        res = run_autopilot_tick(recent[-1], dry_run=True)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print("Nessun campione locale trovato per test.")
