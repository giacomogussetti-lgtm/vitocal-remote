"""
Cloud Command Executor for Vitocal 111-S & BTicino Smarther.
Executes validated bidirectional write commands (from GitHub Actions workflow_dispatch
or local Flask web_server), logs an updated telemetry snapshot, and writes a receipt
to data/last_command.json for PWA confirmation.
"""
import argparse
import json
import logging
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import Config
from api.viessmann import ViessmannConnector
from api.bticino import BTicinoConnector
from scripts.cloud_logger import log_sample

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("cloud_commander")

VALID_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _validate_hhmm(val: str, label: str) -> str:
    if not isinstance(val, str):
        raise ValueError(f"Orario {label} non valido.")
    parts = val.strip().split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Formato orario {label} non valido: {val}")
    hh, mm = int(parts[0]), int(parts[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and mm % 10 == 0):
        raise ValueError(f"Orario {label} deve essere multiplo di 10 min (es. 11:30): {val}")
    return f"{hh:02d}:{mm:02d}"


def _validate_schedule_params(params: dict[str, Any]) -> dict[str, Any]:
    raw_days = params.get("days", list(VALID_DAYS))
    if not isinstance(raw_days, list):
        raise ValueError("days deve essere una lista.")
    days = [str(d).strip().lower() for d in raw_days if str(d).strip().lower() in VALID_DAYS]
    if not days:
        raise ValueError("Selezionare almeno un giorno valido (mon..sun).")
    clear = bool(params.get("clear", False))
    if clear:
        return {"days": days, "clear": True}
    start = _validate_hhmm(str(params.get("start", "11:00")), "inizio")
    end = _validate_hhmm(str(params.get("end", "16:00")), "fine")
    if start >= end:
        raise ValueError(f"L'ora di fine ({end}) deve seguire l'inizio ({start}).")
    mode = str(params.get("mode", "reduced")).strip()
    if mode not in ("reduced", "normal", "fixed"):
        raise ValueError(f"Modo fascia non valido: {mode}")
    return {"days": days, "start": start, "end": end, "mode": mode, "clear": False}


def _validate_comfort_night_params(params: dict[str, Any], clean: dict[str, Any]) -> None:
    if "comfort_night_sched_enabled" in params:
        clean["comfort_night_sched_enabled"] = bool(params["comfort_night_sched_enabled"])
    if params.get("comfort_night_sched_mode") is not None:
        nm = str(params["comfort_night_sched_mode"]).strip().lower()
        if nm not in ("auto", "manual"):
            raise ValueError("comfort_night_sched_mode deve essere 'auto' o 'manual'.")
        clean["comfort_night_sched_mode"] = nm
    if params.get("comfort_night_sched_temp_c") is not None:
        nt = round(float(params["comfort_night_sched_temp_c"]) * 2) / 2.0
        if not (10.0 <= nt <= 23.0):
            raise ValueError("Temperatura Notturna fuori range (10.0 – 23.0 °C).")
        clean["comfort_night_sched_temp_c"] = nt
    if params.get("comfort_night_sched_start") is not None:
        clean["comfort_night_sched_start"] = _validate_hhmm(str(params["comfort_night_sched_start"]), "inizio notte")
    if params.get("comfort_night_sched_end") is not None:
        clean["comfort_night_sched_end"] = _validate_hhmm(str(params["comfort_night_sched_end"]), "fine notte")
    if (
        "comfort_night_sched_start" in clean
        and "comfort_night_sched_end" in clean
        and clean["comfort_night_sched_start"] == clean["comfort_night_sched_end"]
    ):
        raise ValueError("Orario inizio e fine notte non possono coincidere.")


def _validate_command(command: str, params: dict[str, Any]) -> dict[str, Any]:
    """Validates command name and strictly clamps/checks parameter ranges."""
    if not isinstance(params, dict):
        raise ValueError("I parametri devono essere un oggetto JSON.")

    if command == "viessmann_curve":
        slope = round(float(params["slope"]), 1)
        shift = int(round(float(params["shift"])))
        if not (0.0 <= slope <= 3.5):
            raise ValueError("Slope fuori range (0.0 – 3.5).")
        if not (-15 <= shift <= 40):
            raise ValueError("Shift fuori range (-15 – +40).")
        return {"slope": slope, "shift": shift}

    if command == "viessmann_temps":
        clean: dict[str, Any] = {}
        if params.get("normal") is not None:
            t_norm = int(round(float(params["normal"])))
            if not (10 <= t_norm <= 30):
                raise ValueError("Temperatura Normale fuori range (10 – 30 °C).")
            clean["normal"] = t_norm
        if params.get("reduced") is not None:
            t_red = int(round(float(params["reduced"])))
            if not (10 <= t_red <= 30):
                raise ValueError("Temperatura Ridotta fuori range (10 – 30 °C).")
            clean["reduced"] = t_red
        if params.get("dhw") is not None:
            t_dhw = int(round(float(params["dhw"])))
            if not (10 <= t_dhw <= 60):
                raise ValueError("Temperatura ACS fuori range (10 – 60 °C).")
            clean["dhw"] = t_dhw
        if not clean:
            raise ValueError("Specificare almeno una temperatura (normal, reduced o dhw).")
        return clean

    if command == "viessmann_mode":
        mode = str(params.get("mode", "")).strip()
        if mode not in ("standby", "dhw", "dhwAndHeating"):
            raise ValueError(f"Modalità PdC non valida: '{mode}'.")
        return {"mode": mode}

    if command == "viessmann_schedule":
        return _validate_schedule_params(params)

    if command == "viessmann_dhw_boost":
        return {"active": bool(params.get("active", True))}

    if command == "bticino_setpoint":
        mode = str(params.get("mode", "manual")).strip().lower()
        if mode not in ("manual", "home", "away", "hg"):
            raise ValueError(f"Modalità BTicino non valida: '{mode}'.")
        if mode == "manual":
            temp = round(float(params.get("temp", 12.0)) * 2) / 2.0
            if not (5.0 <= temp <= 30.0):
                raise ValueError("Setpoint BTicino fuori range (5.0 – 30.0 °C).")
            dur = int(params.get("duration_minutes", 180))
            if not (0 <= dur <= 1440):
                raise ValueError("Durata manuale fuori range (0 – 1440 min).")
            return {"mode": "manual", "temp": temp, "duration_minutes": dur}
        return {"mode": mode}

    if command == "bticino_switch_schedule":
        sid = str(params.get("schedule_id", "") or "").strip() or None
        sname = str(params.get("schedule_name", "") or "").strip() or None
        if not sid and not sname:
            raise ValueError("Specificare schedule_id o schedule_name per BTicino.")
        return {"schedule_id": sid, "schedule_name": sname}

    if command == "preset_stop_all":
        return {}

    if command == "preset_sync_pulse":
        temp = round(float(params.get("temp", 15.0)) * 2) / 2.0
        if not (7.0 <= temp <= 26.0):
            raise ValueError("Setpoint casa per ciclo sincronizzato fuori range (7.0 – 26.0 °C).")
        dur = int(params.get("duration_minutes", 180))
        if not (15 <= dur <= 720):
            raise ValueError("Durata ciclo sincronizzato fuori range (15 – 720 min).")
        clean: dict[str, Any] = {"temp": temp, "duration_minutes": dur}
        if params.get("pdc_reduced") is not None:
            pr = int(round(float(params["pdc_reduced"])))
            if not (10 <= pr <= 30):
                raise ValueError("Temperatura Ridotta PdC fuori range (10 – 30 °C).")
            clean["pdc_reduced"] = pr
        if params.get("pdc_normal") is not None:
            pn = int(round(float(params["pdc_normal"])))
            if not (10 <= pn <= 30):
                raise ValueError("Temperatura Normale PdC fuori range (10 – 30 °C).")
            clean["pdc_normal"] = pn
        return clean

    if command == "apply_full_profile":
        clean: dict[str, Any] = {}
        if params.get("profile_name") is not None:
            clean["profile_name"] = str(params["profile_name"]).strip()[:60]
        if params.get("autopilot_enabled") is not None:
            clean["autopilot_enabled"] = bool(params["autopilot_enabled"])
        if params.get("pdc_mode") is not None:
            mode = str(params["pdc_mode"]).strip()
            if mode not in ("standby", "dhw", "dhwAndHeating"):
                raise ValueError(f"Modalità PdC non valida: '{mode}'.")
            clean["pdc_mode"] = mode
        if params.get("pdc_normal") is not None:
            pn = int(round(float(params["pdc_normal"])))
            if not (10 <= pn <= 30):
                raise ValueError("Temperatura Normale PdC fuori range (10 – 30 °C).")
            clean["pdc_normal"] = pn
        if params.get("pdc_reduced") is not None:
            pr = int(round(float(params["pdc_reduced"])))
            if not (10 <= pr <= 30):
                raise ValueError("Temperatura Ridotta PdC fuori range (10 – 30 °C).")
            clean["pdc_reduced"] = pr
        if params.get("pdc_dhw") is not None:
            pd = int(round(float(params["pdc_dhw"])))
            if not (10 <= pd <= 60):
                raise ValueError("Temperatura ACS fuori range (10 – 60 °C).")
            clean["pdc_dhw"] = pd
        if params.get("curve_slope") is not None and params.get("curve_shift") is not None:
            slp = round(float(params["curve_slope"]), 1)
            shf = int(round(float(params["curve_shift"])))
            if not (0.0 <= slp <= 3.5) or not (-15 <= shf <= 40):
                raise ValueError("Curva climatica fuori range.")
            clean["curve_slope"] = slp
            clean["curve_shift"] = shf
        if isinstance(params.get("pdc_schedule"), dict):
            clean["pdc_schedule"] = _validate_schedule_params(params["pdc_schedule"])
        if params.get("bticino_mode") is not None:
            bm = str(params["bticino_mode"]).strip().lower()
            if bm not in ("manual", "home", "away", "hg"):
                raise ValueError(f"Modalità BTicino non valida: '{bm}'.")
            clean["bticino_mode"] = bm
            if bm == "manual":
                bt = round(float(params.get("bticino_temp", 18.0)) * 2) / 2.0
                if not (5.0 <= bt <= 30.0):
                    raise ValueError("Setpoint BTicino fuori range (5.0 – 30.0 °C).")
                bd = int(params.get("bticino_duration_minutes", 180))
                if not (0 <= bd <= 1440):
                    raise ValueError("Durata manuale BTicino fuori range (0 – 1440 min).")
                clean["bticino_temp"] = bt
                clean["bticino_duration_minutes"] = bd
        if params.get("bticino_schedule_name"):
            clean["bticino_schedule_name"] = str(params["bticino_schedule_name"]).strip()[:80]
        if not clean:
            raise ValueError("Il profilo non contiene impostazioni valide.")
        return clean

    if command in ("autopilot_configure", "autopilot_activate_away"):
        return _validate_autopilot_params(params, force_enable=(command == "autopilot_activate_away"))

    if command == "autopilot_activate_comfort":
        clean: dict[str, Any] = {}
        if params.get("comfort_target_temp_c") is not None:
            t_c = round(float(params["comfort_target_temp_c"]) * 2) / 2.0
            if not (10.0 <= t_c <= 25.0):
                raise ValueError("Temperatura casa Comfort fuori range (10.0 – 25.0 °C).")
            clean["comfort_target_temp_c"] = t_c
        if params.get("comfort_dhw_temp_c") is not None:
            d_c = int(round(float(params["comfort_dhw_temp_c"])))
            if not (35 <= d_c <= 58):
                raise ValueError("Temperatura acqua sanitaria fuori range (35 – 58 °C).")
            clean["comfort_dhw_temp_c"] = d_c
        clean["comfort_dhw_enabled"] = bool(params.get("comfort_dhw_enabled", False))
        clean["comfort_boost_enabled"] = False
        rm = str(params.get("comfort_ramp_mode") or "eco").strip().lower()
        if rm not in ("eco", "fast"):
            raise ValueError("comfort_ramp_mode deve essere 'eco' o 'fast'.")
        clean["comfort_ramp_mode"] = rm
        if "comfort_low_load_night_pause_enabled" in params:
            clean["comfort_low_load_night_pause_enabled"] = bool(params["comfort_low_load_night_pause_enabled"])
        _validate_comfort_night_params(params, clean)
        if "comfort_arrival_target_utc" in params:
            raw_arr = params.get("comfort_arrival_target_utc")
            if raw_arr is None or str(raw_arr).strip() == "":
                clean["comfort_arrival_target_utc"] = None
            else:
                dt_arr = datetime.fromisoformat(str(raw_arr).strip().replace("Z", "+00:00"))
                if dt_arr.tzinfo is None:
                    dt_arr = dt_arr.replace(tzinfo=timezone.utc)
                clean["comfort_arrival_target_utc"] = dt_arr.astimezone(timezone.utc).isoformat()
        if "comfort_pre_arrival_hold_c" in params:
            raw_ph = params.get("comfort_pre_arrival_hold_c")
            if raw_ph is None or str(raw_ph).strip() == "":
                clean["comfort_pre_arrival_hold_c"] = None
            else:
                ph_v = round(float(raw_ph) * 2) / 2.0
                if not (10.0 <= ph_v <= 25.0):
                    raise ValueError("comfort_pre_arrival_hold_c fuori range (10.0 – 25.0 °C).")
                clean["comfort_pre_arrival_hold_c"] = ph_v
        if "comfort_dhw_auto_on_utc" in params:
            raw_iso = params.get("comfort_dhw_auto_on_utc")
            if raw_iso is None or str(raw_iso).strip() == "" or clean["comfort_dhw_enabled"]:
                clean["comfort_dhw_auto_on_utc"] = None
            else:
                dt = datetime.fromisoformat(str(raw_iso).strip().replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                clean["comfort_dhw_auto_on_utc"] = dt.astimezone(timezone.utc).isoformat()
        elif clean["comfort_dhw_enabled"]:
            clean["comfort_dhw_auto_on_utc"] = None
        return clean

    if command == "autopilot_update_comfort_targets":
        clean = {}
        if params.get("comfort_target_temp_c") is not None:
            t_c = round(float(params["comfort_target_temp_c"]) * 2) / 2.0
            if not (10.0 <= t_c <= 25.0):
                raise ValueError("Temperatura casa Comfort fuori range (10.0 – 25.0 °C).")
            clean["comfort_target_temp_c"] = t_c
        if params.get("comfort_dhw_temp_c") is not None:
            d_c = int(round(float(params["comfort_dhw_temp_c"])))
            if not (35 <= d_c <= 58):
                raise ValueError("Temperatura acqua sanitaria fuori range (35 – 58 °C).")
            clean["comfort_dhw_temp_c"] = d_c
        if "comfort_dhw_enabled" in params:
            clean["comfort_dhw_enabled"] = bool(params["comfort_dhw_enabled"])
            if clean["comfort_dhw_enabled"]:
                clean["comfort_dhw_auto_on_utc"] = None
        if "comfort_boost_enabled" in params:
            clean["comfort_boost_enabled"] = False
        if "comfort_ramp_mode" in params and params.get("comfort_ramp_mode") is not None:
            rm = str(params["comfort_ramp_mode"]).strip().lower()
            if rm not in ("eco", "fast"):
                raise ValueError("comfort_ramp_mode deve essere 'eco' o 'fast'.")
            clean["comfort_ramp_mode"] = rm
        if "comfort_low_load_night_pause_enabled" in params:
            clean["comfort_low_load_night_pause_enabled"] = bool(params["comfort_low_load_night_pause_enabled"])
        _validate_comfort_night_params(params, clean)
        if "comfort_arrival_target_utc" in params:
            raw_arr = params.get("comfort_arrival_target_utc")
            if raw_arr is None or str(raw_arr).strip() == "":
                clean["comfort_arrival_target_utc"] = None
            else:
                dt_arr = datetime.fromisoformat(str(raw_arr).strip().replace("Z", "+00:00"))
                if dt_arr.tzinfo is None:
                    dt_arr = dt_arr.replace(tzinfo=timezone.utc)
                clean["comfort_arrival_target_utc"] = dt_arr.astimezone(timezone.utc).isoformat()
        if "comfort_pre_arrival_hold_c" in params:
            raw_ph = params.get("comfort_pre_arrival_hold_c")
            if raw_ph is None or str(raw_ph).strip() == "":
                clean["comfort_pre_arrival_hold_c"] = None
            else:
                ph_v = round(float(raw_ph) * 2) / 2.0
                if not (10.0 <= ph_v <= 25.0):
                    raise ValueError("comfort_pre_arrival_hold_c fuori range (10.0 – 25.0 °C).")
                clean["comfort_pre_arrival_hold_c"] = ph_v
        if params.get("comfort_normal_lead_k") is not None:
            lk = round(float(params["comfort_normal_lead_k"]), 1)
            if not (0.8 <= lk <= 3.5):
                raise ValueError("comfort_normal_lead_k fuori range (0.8 – 3.5 K).")
            clean["comfort_normal_lead_k"] = lk
        if params.get("comfort_normal_min_lwt_c") is not None:
            ml = round(float(params["comfort_normal_min_lwt_c"]), 1)
            if not (22.0 <= ml <= 32.0):
                raise ValueError("comfort_normal_min_lwt_c fuori range (22.0 – 32.0 °C).")
            clean["comfort_normal_min_lwt_c"] = ml
        if "comfort_dhw_auto_on_utc" in params and not clean.get("comfort_dhw_enabled"):
            raw_iso = params.get("comfort_dhw_auto_on_utc")
            if raw_iso is None or str(raw_iso).strip() == "":
                clean["comfort_dhw_auto_on_utc"] = None
            else:
                dt = datetime.fromisoformat(str(raw_iso).strip().replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                clean["comfort_dhw_auto_on_utc"] = dt.astimezone(timezone.utc).isoformat()
        if not clean:
            raise ValueError("Specificare almeno un parametro da aggiornare.")
        return clean

    if command == "autopilot_activate_summer":
        clean = {}
        if params.get("summer_dhw_temp_c") is not None:
            d_c = int(round(float(params["summer_dhw_temp_c"])))
            if not (35 <= d_c <= 58):
                raise ValueError("Temperatura acqua sanitaria Estate fuori range (35 – 58 °C).")
            clean["summer_dhw_temp_c"] = d_c
        return clean

    if command == "autopilot_update_summer_dhw":
        if params.get("summer_dhw_temp_c") is None:
            raise ValueError("Specificare 'summer_dhw_temp_c' (35 – 58 °C).")
        d_c = int(round(float(params["summer_dhw_temp_c"])))
        if not (35 <= d_c <= 58):
            raise ValueError("Temperatura acqua sanitaria Estate fuori range (35 – 58 °C).")
        return {"summer_dhw_temp_c": d_c}

    if command == "cronjob_test":
        return {"roundtrip_2m": bool(params.get("roundtrip_2m", False))}

    if command == "legionella_postpone_night":
        return {}

    if command == "legionella_trigger_now":
        return {}

    if command == "legionella_update_config":
        clean: dict[str, Any] = {}
        if "legionella_enabled" in params:
            clean["legionella_enabled"] = bool(params["legionella_enabled"])
        if params.get("legionella_night_hour") is not None:
            nh = int(params["legionella_night_hour"])
            if nh not in (23, 0, 1, 2, 3):
                raise ValueError("Ora antilegionella consentita solo nella fascia Silent + L1 (23, 0, 1, 2 o 3) per terminare prima delle 05:50.")
            clean["legionella_night_hour"] = nh
        if params.get("legionella_interval_days") is not None:
            iv = int(params["legionella_interval_days"])
            if not (3 <= iv <= 30):
                raise ValueError("Intervallo antilegionella fuori range (3 – 30 giorni).")
            clean["legionella_interval_days"] = iv
        if params.get("legionella_idle_days_trigger") is not None:
            idl = int(params["legionella_idle_days_trigger"])
            if not (1 <= idl <= 30):
                raise ValueError("Soglia fermo lungo fuori range (1 – 30 giorni).")
            clean["legionella_idle_days_trigger"] = idl
        if not clean:
            raise ValueError("Specificare almeno un parametro antilegionella.")
        return clean

    raise ValueError(f"Comando sconosciuto: '{command}'")


def _validate_autopilot_params(params: dict[str, Any], force_enable: bool = False) -> dict[str, Any]:
    """Validates tunable Full-Auto Mountain Custody parameters."""
    clean: dict[str, Any] = {}
    if force_enable:
        clean["enabled"] = True
        clean["mode"] = "away_antifrost"
    else:
        if "enabled" in params:
            clean["enabled"] = bool(params["enabled"])
        if params.get("mode") in ("away_antifrost", "comfort_home", "summer_dhw"):
            clean["mode"] = str(params["mode"])

    bounds = {
        "t_min_c": (5.0, 15.0, float),
        "t_max_c": (6.0, 18.0, float),
        "t_emergency_c": (4.5, 12.0, float),
        "target_lwt_delta_k": (10.0, 25.0, float),
        "min_target_lwt_c": (19.0, 32.0, float),
        "max_target_lwt_c": (22.0, 36.0, float),
        "max_cycle_minutes": (30, 360, int),
        "puffer_drain_minutes": (0, 60, int),
        "puffer_drain_stop_temp_c": (10.0, 20.0, float),
        "cron_idle_minutes": (1, 60, int),
        "cron_armed_minutes": (1, 30, int),
        "cron_active_minutes": (1, 15, int),
        "soft_start_step_minutes": (10, 60, int),
        "soft_start_min_lwt_c": (18.0, 27.0, float),
        "defrost_trim_threshold_count": (1, 5, int),
        "defrost_guard_oat_max_c": (0.0, 10.0, float),
        "defrost_min_safe_lwt_c": (18.0, 28.0, float),
        "defrost_min_delta_k": (10.0, 18.0, float),
        "inverter_min_mod_pct": (20, 55, int),
        "soft_curve_max_shift_delta_k": (1, 4, int),
        "soft_curve_cooldown_minutes": (15, 180, int),
        "anti_seize_days": (0, 30, int),
        "weather_window_hours": (2, 9, int),
        "weather_refresh_hours": (1, 12, int),
        "weather_min_cop_gain": (0.0, 1.0, float),
        "min_cycle_minutes": (45, 240, int),
        "max_window_extension_minutes": (0, 240, int),
        "prearm_max_above_tmin_c": (0.1, 2.0, float),
        "prearm_emergency_margin_c": (0.1, 1.5, float),
        "weather_arbitrage_cop_delta": (0.05, 1.5, float),
        "window_lock_before_start_minutes": (15, 240, int),
        "min_cycle_end_temp_c": (0.0, 15.0, float),
        "comfort_target_temp_c": (10.0, 25.0, float),
        "comfort_dhw_temp_c": (35, 58, int),
        "comfort_normal_lead_k": (0.8, 3.5, float),
        "comfort_normal_min_lwt_c": (22.0, 32.0, float),
        "comfort_normal_max_lwt_c": (32.0, 40.0, float),
        "comfort_boost_lwt_c": (32.0, 40.0, float),
        "comfort_base_shift_k": (-10, 5, int),
        "comfort_trim_cooldown_minutes": (60, 480, int),
        "comfort_bticino_force_on_temp_c": (22.0, 30.0, float),
        "comfort_solar_pause_delta_c": (0.2, 2.5, float),
        "comfort_solar_pause_exit_delta_c": (-0.3, 1.5, float),
        "comfort_solar_pause_min_minutes": (10, 180, int),
        "comfort_solar_gf_stop_delta_k": (0.5, 12.0, float),
        "comfort_night_eco_delta_c": (0.0, 2.0, float),
        "comfort_day_preheat_delta_c": (0.0, 1.0, float),
        "cron_comfort_startup_minutes": (1, 15, int),
        "comfort_startup_hours": (1, 12, int),
        "cron_comfort_steady_minutes": (2, 30, int),
        "cron_summer_minutes": (5, 60, int),
        "summer_dhw_temp_c": (35, 58, int),
        "legionella_interval_days": (3, 30, int),
        "legionella_idle_days_trigger": (1, 30, int),
        "legionella_trigger1_min_dhw_c": (30.0, 52.0, float),
        "legionella_comfort_first_night_delay_hours": (0, 48, int),
        "legionella_max_runtime_min": (60, 180, int),
        "legionella_start_window_minutes": (15, 60, int),
        "defrost_clean_finish_min_age_min": (20, 42, int),
        "defrost_clean_finish_max_wait_min": (5, 30, int),
        "defrost_clean_finish_oat_max_c": (0.0, 8.0, float),
    }
    for key, (lo, hi, caster) in bounds.items():
        if params.get(key) is not None:
            val = caster(params[key])
            if not (lo <= val <= hi):
                raise ValueError(f"{key} fuori range ({lo} – {hi}).")
            clean[key] = round(val, 2) if key in ("weather_min_cop_gain", "weather_arbitrage_cop_delta") else (round(val, 1) if caster is float else val)

    for bool_key in (
        "dynamic_cron_enabled",
        "soft_start_enabled",
        "defrost_guard_enabled",
        "soft_curve_tuning_enabled",
        "adaptive_model_enabled",
        "adaptive_model_apply_targets",
        "weather_planner_enabled",
        "weather_dynamic_window_enabled",
        "anti_short_cycle_enabled",
        "predictive_prearm_enabled",
        "weather_defer_enabled",
        "comfort_dhw_enabled",
        "comfort_solar_pause_enabled",
        "comfort_night_eco_enabled",
        "comfort_day_preheat_enabled",
        "comfort_dhw_pre_evening_enabled",
        "comfort_low_load_night_pause_enabled",
        "comfort_night_sched_enabled",
        "legionella_enabled",
        "defrost_clean_finish_enabled",
    ):
        if bool_key in params:
            clean[bool_key] = bool(params[bool_key])
    if "comfort_boost_enabled" in params:
        clean["comfort_boost_enabled"] = False
    if params.get("comfort_ramp_mode") is not None:
        rm = str(params["comfort_ramp_mode"]).strip().lower()
        if rm not in ("eco", "fast"):
            raise ValueError("comfort_ramp_mode deve essere 'eco' o 'fast'.")
        clean["comfort_ramp_mode"] = rm
    if "comfort_arrival_target_utc" in params:
        raw_arr = params.get("comfort_arrival_target_utc")
        if raw_arr is None or str(raw_arr).strip() == "":
            clean["comfort_arrival_target_utc"] = None
        else:
            dt_arr = datetime.fromisoformat(str(raw_arr).strip().replace("Z", "+00:00"))
            if dt_arr.tzinfo is None:
                dt_arr = dt_arr.replace(tzinfo=timezone.utc)
            clean["comfort_arrival_target_utc"] = dt_arr.astimezone(timezone.utc).isoformat()
    if "comfort_pre_arrival_hold_c" in params:
        raw_ph = params.get("comfort_pre_arrival_hold_c")
        if raw_ph is None or str(raw_ph).strip() == "":
            clean["comfort_pre_arrival_hold_c"] = None
        else:
            ph_v = round(float(raw_ph) * 2) / 2.0
            if not (10.0 <= ph_v <= 25.0):
                raise ValueError("comfort_pre_arrival_hold_c fuori range (10.0 – 25.0 °C).")
            clean["comfort_pre_arrival_hold_c"] = ph_v

    if params.get("legionella_night_hour") is not None:
        nh = int(params["legionella_night_hour"])
        if nh not in (23, 0, 1, 2, 3):
            raise ValueError("Ora antilegionella consentita solo nella fascia Silent + L1 (23, 0, 1, 2 o 3) per terminare prima delle 05:50.")
        clean["legionella_night_hour"] = nh

    for tkey in (
        "cop_window_start",
        "cop_window_end",
        "weather_search_start",
        "weather_search_end",
        "legionella_window_start_hhmm",
        "legionella_window_end_hhmm",
        "comfort_night_eco_start",
        "comfort_night_eco_end",
        "comfort_night_sched_start",
        "comfort_night_sched_end",
    ):
        if params.get(tkey) is not None:
            clean[tkey] = _validate_hhmm(str(params[tkey]), tkey)

    if params.get("comfort_night_sched_mode") is not None:
        nm = str(params["comfort_night_sched_mode"]).strip().lower()
        if nm not in ("auto", "manual"):
            raise ValueError("comfort_night_sched_mode deve essere 'auto' o 'manual'.")
        clean["comfort_night_sched_mode"] = nm
    if params.get("comfort_night_sched_temp_c") is not None:
        nt = round(float(params["comfort_night_sched_temp_c"]) * 2) / 2.0
        if not (10.0 <= nt <= 23.0):
            raise ValueError("Temperatura Notturna fuori range (10.0 – 23.0 °C).")
        clean["comfort_night_sched_temp_c"] = nt
    if (
        "comfort_night_sched_start" in clean
        and "comfort_night_sched_end" in clean
        and clean["comfort_night_sched_start"] == clean["comfort_night_sched_end"]
    ):
        raise ValueError("Orario inizio e fine notte non possono coincidere.")

    if "weather_search_start" in clean and "weather_search_end" in clean:
        if clean["weather_search_end"] <= clean["weather_search_start"]:
            raise ValueError("weather_search_end deve essere successivo a weather_search_start.")

    return clean


def _write_receipt(receipt: dict[str, Any]) -> None:
    receipt_file = Config.DATA_DIR / "last_command.json"
    receipt_file.parent.mkdir(parents=True, exist_ok=True)
    with open(receipt_file, "w", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2, ensure_ascii=False)


def execute_command(
    command: str,
    params: dict[str, Any] | None = None,
    dry_run: bool = False,
    write_receipt_file: bool = True,
) -> dict[str, Any]:
    """Validates and executes a hardware write command, returning structured receipt."""
    ts = datetime.now(timezone.utc).isoformat()
    raw_params = params or {}

    try:
        clean_params = _validate_command(command, raw_params)
    except Exception as ve:
        receipt = {
            "timestamp_utc": ts,
            "command": command,
            "params": raw_params,
            "success": False,
            "message": f"Validazione fallita: {ve}",
            "sample_logged": False,
        }
        if write_receipt_file and not dry_run:
            _write_receipt(receipt)
        return receipt

    if dry_run:
        return {
            "timestamp_utc": ts,
            "command": command,
            "params": clean_params,
            "success": True,
            "message": f"[DRY-RUN] Comando '{command}' validato correttamente.",
            "sample_logged": False,
        }

    success = False
    messages: list[str] = []
    v_reads = 0
    v_writes = 0
    b_reads = 0
    b_writes = 0
    cron_patches = 0
    state_already_recorded = False
    is_gha = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"

    try:
        ap_v_cmds = ("autopilot_activate_away", "autopilot_activate_comfort", "autopilot_update_comfort_targets", "autopilot_activate_summer", "autopilot_update_summer_dhw", "legionella_trigger_now")
        ap_b_cmds = ("autopilot_activate_away", "autopilot_activate_comfort", "autopilot_update_comfort_targets", "autopilot_activate_summer")
        needs_v = command.startswith("viessmann_") or command.startswith("preset_") or command in ap_v_cmds or (
            command == "apply_full_profile" and any(k in clean_params for k in ("pdc_mode", "pdc_normal", "pdc_reduced", "pdc_dhw", "curve_slope", "pdc_schedule"))
        )
        needs_b = command.startswith("bticino_") or command.startswith("preset_") or command in ap_b_cmds or (
            command == "apply_full_profile" and any(k in clean_params for k in ("bticino_mode", "bticino_schedule_name"))
        )

        if needs_v:
            v_conn = ViessmannConnector()
            v_conn.connect()
            v_reads += 1

        if needs_b:
            b_conn = BTicinoConnector()

        if command == "viessmann_curve":
            ok, msg = v_conn.set_heating_curve(clean_params["slope"], clean_params["shift"])
            v_writes += 1
            v_reads += 1
            success = ok
            messages.append(msg)

        elif command == "viessmann_temps":
            all_ok = True
            if "normal" in clean_params:
                ok, msg = v_conn.set_normal_temperature(clean_params["normal"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok
                messages.append(msg)
            if "reduced" in clean_params:
                ok, msg = v_conn.set_reduced_temperature(clean_params["reduced"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok
                messages.append(msg)
            if "dhw" in clean_params:
                ok, msg = v_conn.set_dhw_temperature(clean_params["dhw"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok
                messages.append(msg)
            success = all_ok

        elif command == "viessmann_mode":
            ok, msg = v_conn.set_mode(clean_params["mode"])
            v_writes += 1
            v_reads += 1
            success = ok
            messages.append(msg)

        elif command == "viessmann_schedule":
            ok, msg = v_conn.set_heating_schedule_simple(
                days=clean_params["days"],
                start=clean_params.get("start", "11:00"),
                end=clean_params.get("end", "16:00"),
                mode=clean_params.get("mode", "reduced"),
                clear=clean_params["clear"],
            )
            v_writes += 1
            v_reads += 2
            success = ok
            messages.append(msg)

        elif command == "viessmann_dhw_boost":
            ok, msg = v_conn.set_dhw_onetime_charge(clean_params["active"])
            v_writes += 1
            success = ok
            messages.append(msg)

        elif command == "bticino_setpoint":
            if clean_params["mode"] == "manual":
                ok, msg = b_conn.set_thermostat_setpoint(
                    temp=clean_params["temp"],
                    mode="manual",
                    duration_minutes=clean_params["duration_minutes"],
                )
            else:
                ok, msg = b_conn.set_thermostat_mode(clean_params["mode"])
            b_reads += 1
            b_writes += 1
            success = ok
            messages.append(msg)

        elif command == "bticino_switch_schedule":
            ok, msg = b_conn.switch_schedule(
                schedule_id=clean_params.get("schedule_id"),
                schedule_name=clean_params.get("schedule_name"),
            )
            b_reads += 1
            b_writes += 1
            success = ok
            messages.append(msg)

        elif command == "preset_stop_all":
            ok_v, msg_v = v_conn.set_mode("standby")
            ok_b, msg_b = b_conn.set_thermostat_mode("hg")
            v_writes += 1
            v_reads += 1
            b_reads += 1
            b_writes += 1
            success = ok_v and ok_b
            messages.extend([msg_v, msg_b])

        elif command == "preset_sync_pulse":
            all_ok = True
            if "pdc_normal" in clean_params:
                ok_n, msg_n = v_conn.set_normal_temperature(clean_params["pdc_normal"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_n
                messages.append(msg_n)
            if "pdc_reduced" in clean_params:
                ok_r, msg_r = v_conn.set_reduced_temperature(clean_params["pdc_reduced"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_r
                messages.append(msg_r)
            ok_v, msg_v = v_conn.set_mode("dhwAndHeating")
            ok_b, msg_b = b_conn.set_thermostat_setpoint(
                temp=clean_params["temp"],
                mode="manual",
                duration_minutes=clean_params["duration_minutes"],
            )
            v_writes += 1
            v_reads += 1
            b_reads += 1
            b_writes += 1
            success = all_ok and ok_v and ok_b
            messages.extend([msg_v, msg_b])

        elif command == "apply_full_profile":
            all_ok = True
            prof_name = clean_params.get("profile_name") or "Profilo Personalizzato"
            if clean_params.get("autopilot_enabled") is False:
                from scripts.autopilot import load_config, save_config, load_state, save_state
                cfg = load_config()
                if cfg.get("enabled"):
                    cfg["enabled"] = False
                    save_config(cfg)
                    st = load_state()
                    st["state"] = "DISABLED"
                    st["below_threshold_since_utc"] = None
                    st["last_action_utc"] = datetime.now(timezone.utc).isoformat()
                    st["last_action_reason"] = f"Autopilota messo in pausa da profilo '{prof_name}'."
                    save_state(st)
                    messages.append("Autopilota disattivato")

            if "curve_slope" in clean_params and "curve_shift" in clean_params:
                ok_c, msg_c = v_conn.set_heating_curve(clean_params["curve_slope"], clean_params["curve_shift"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_c
                messages.append(msg_c)
            if "pdc_normal" in clean_params:
                ok_n, msg_n = v_conn.set_normal_temperature(clean_params["pdc_normal"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_n
                messages.append(msg_n)
            if "pdc_reduced" in clean_params:
                ok_r, msg_r = v_conn.set_reduced_temperature(clean_params["pdc_reduced"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_r
                messages.append(msg_r)
            if "pdc_dhw" in clean_params:
                ok_d, msg_d = v_conn.set_dhw_temperature(clean_params["pdc_dhw"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_d
                messages.append(msg_d)
            if "pdc_schedule" in clean_params:
                sc = clean_params["pdc_schedule"]
                ok_s, msg_s = v_conn.set_heating_schedule_simple(
                    days=sc["days"],
                    start=sc.get("start", "11:00"),
                    end=sc.get("end", "16:00"),
                    mode=sc.get("mode", "reduced"),
                    clear=sc["clear"],
                )
                v_writes += 1
                v_reads += 2
                all_ok = all_ok and ok_s
                messages.append(msg_s)
            if "pdc_mode" in clean_params:
                ok_m, msg_m = v_conn.set_mode(clean_params["pdc_mode"])
                v_writes += 1
                v_reads += 1
                all_ok = all_ok and ok_m
                messages.append(msg_m)

            if clean_params.get("bticino_schedule_name"):
                ok_bs, msg_bs = b_conn.switch_schedule(schedule_name=clean_params["bticino_schedule_name"])
                b_reads += 1
                b_writes += 1
                all_ok = all_ok and ok_bs
                messages.append(msg_bs)
            if "bticino_mode" in clean_params:
                bm = clean_params["bticino_mode"]
                if bm == "manual":
                    ok_b, msg_b = b_conn.set_thermostat_setpoint(
                        temp=clean_params["bticino_temp"],
                        mode="manual",
                        duration_minutes=clean_params["bticino_duration_minutes"],
                    )
                else:
                    ok_b, msg_b = b_conn.set_thermostat_mode(bm)
                b_reads += 1
                b_writes += 1
                all_ok = all_ok and ok_b
                messages.append(msg_b)

            success = all_ok
            messages.insert(0, f"Profilo '{prof_name}' applicato")

        elif command == "autopilot_configure":
            from scripts.autopilot import (
                load_config,
                save_config,
                load_state,
                save_state,
                update_cronjob_frequency,
                record_api_usage,
            )
            cfg = load_config()
            cfg.update(clean_params)
            if float(cfg["t_max_c"]) <= float(cfg["t_min_c"]):
                raise ValueError("t_max_c deve essere maggiore di t_min_c.")
            cfg["comfort_dhw_enabled"] = False
            saved_cfg = save_config(cfg)
            st = load_state()
            if not saved_cfg.get("enabled"):
                st["state"] = "DISABLED"
                st["active_mode_profile"] = "disabled"
                st["below_threshold_since_utc"] = None
                st["last_action_utc"] = datetime.now(timezone.utc).isoformat()
                st["last_action_reason"] = "Autopilota disattivato manualmente dalla PWA."
                desired_cron = int(saved_cfg.get("cron_armed_minutes") or 5)
            else:
                cur_mode = str(saved_cfg.get("mode") or "away_antifrost")
                st["active_mode_profile"] = cur_mode
                if st.get("state") == "DISABLED":
                    st["state"] = "IDLE" if cur_mode == "away_antifrost" else ("COMFORT_ACTIVE" if cur_mode == "comfort_home" else "SUMMER_DHW")
                    st["state_since_utc"] = datetime.now(timezone.utc).isoformat()
                cur_st = st.get("state")
                if cur_mode == "comfort_home":
                    desired_cron = int(saved_cfg.get("cron_comfort_startup_minutes") or 3)
                elif cur_mode == "summer_dhw":
                    desired_cron = int(saved_cfg.get("cron_summer_minutes") or 15)
                elif cur_st in ("HEATING_SYNC", "PUFFER_DRAIN"):
                    desired_cron = int(saved_cfg["cron_active_minutes"])
                elif cur_st == "ARMED":
                    desired_cron = int(saved_cfg["cron_armed_minutes"])
                else:
                    desired_cron = int(saved_cfg["cron_idle_minutes"])
                st["last_action_utc"] = datetime.now(timezone.utc).isoformat()
                st["last_action_reason"] = (
                    f"Parametri autopilota aggiornati (T_min={saved_cfg['t_min_c']}°C, "
                    f"T_max={saved_cfg['t_max_c']}°C, poll={saved_cfg['cron_idle_minutes']}/"
                    f"{saved_cfg['cron_armed_minutes']}/{saved_cfg['cron_active_minutes']}m)."
                )

            if saved_cfg.get("dynamic_cron_enabled"):
                ok_c, msg_c = update_cronjob_frequency(desired_cron)
                cron_patches += 1
                if ok_c:
                    st["current_cron_interval_min"] = desired_cron
                messages.append(msg_c)

            record_api_usage(
                cron_patches=cron_patches,
                gh_runs=1 if is_gha else 0,
                event_label="cmd:autopilot_configure",
                state_dict=st,
            )
            state_already_recorded = True
            save_state(st)
            success = True
            messages.append(st["last_action_reason"])

        elif command == "cronjob_test":
            from scripts.autopilot import test_cronjob_secrets
            is_rt = bool(clean_params.get("roundtrip_2m", False))
            ok_c, msg_c = test_cronjob_secrets(verify_2m_roundtrip=is_rt)
            cron_patches += 2 if is_rt else 1
            success = ok_c
            messages.append(msg_c)

        elif command == "autopilot_activate_away":
            from scripts.autopilot import (
                load_config,
                save_config,
                load_state,
                save_state,
                update_cronjob_frequency,
                record_api_usage,
            )
            cfg = load_config()
            cfg.update(clean_params)
            if float(cfg["t_max_c"]) <= float(cfg["t_min_c"]):
                raise ValueError("t_max_c deve essere maggiore di t_min_c.")
            cfg["comfort_dhw_enabled"] = False
            cfg["comfort_dhw_auto_on_utc"] = None
            cfg["comfort_boost_enabled"] = False
            cfg["comfort_ramp_mode"] = "eco"
            cfg["comfort_arrival_target_utc"] = None
            cfg["comfort_pre_arrival_hold_c"] = None
            saved_cfg = save_config(cfg)

            # Configure hardware fail-safes immediately on both devices (include +10 min WO1C clock drift buffer)
            from scripts.autopilot import _hhmm_to_minutes, _round_hhmm_10m
            end_hw_min = min(23 * 60 + 50, _hhmm_to_minutes(str(saved_cfg["cop_window_end"])) + 10)
            end_hw_hhmm = _round_hhmm_10m(f"{end_hw_min // 60:02d}:{end_hw_min % 60:02d}", round_up=True)
            ok_s, msg_s = v_conn.set_heating_schedule_simple(
                days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                start=str(saved_cfg["cop_window_start"]),
                end=end_hw_hhmm,
                mode="reduced",
                clear=False,
            )
            ok_c, msg_c = v_conn.set_heating_curve(slope=0.6, shift=0)
            ok_n, msg_n = v_conn.set_normal_temperature(12.0)
            ok_r, msg_r = v_conn.set_reduced_temperature(12.0)
            ok_d, msg_d = v_conn.set_dhw_temperature(10)
            ok_v, msg_v = v_conn.set_mode("standby")
            ok_b, msg_b = b_conn.set_thermostat_mode("hg")
            v_writes += 6
            v_reads += 7
            b_reads += 1
            b_writes += 1

            now_iso = datetime.now(timezone.utc).isoformat()
            st = load_state()
            st["state"] = "IDLE"
            st["active_mode_profile"] = "away_antifrost"
            st["state_since_utc"] = now_iso
            st["below_threshold_since_utc"] = None
            st["cycle_started_utc"] = None
            st["drain_started_utc"] = None
            st["cycle_is_emergency"] = False
            st["soft_curve_trim_k"] = 0
            st["soft_curve_last_trim_utc"] = None
            st["comfort_started_utc"] = None
            st["comfort_start_temp_c"] = None
            st["comfort_phase"] = None
            st["comfort_trim_k"] = 0
            st["comfort_last_trim_utc"] = None
            st["comfort_last_defrost_utc"] = None
            st["comfort_last_shift_dir"] = 0
            st["comfort_solar_pause_since_utc"] = None
            st["comfort_solar_gf_paused"] = False
            st["comfort_solar_gf_reopened_utc"] = None
            st["comfort_last_pause_exit_utc"] = None
            st["comfort_last_night_pause_exit_utc"] = None
            st["comfort_schedule_24h_applied"] = False
            st["comfort_scheduled_wait_active"] = False
            st["comfort_scheduled_start_est_utc"] = None
            st["comfort_low_load_pause_since_utc"] = None
            st["comfort_night_sched_latched"] = False
            st["comfort_night_pause_since_utc"] = None
            st["comfort_night_restarted_utc"] = None
            st["comfort_night_auto_locked_temp_c"] = None
            st["comfort_night_optimum_start_active"] = False
            st["last_defrost_ended_utc"] = None
            st["clean_finish_started_utc"] = None
            st["last_action_utc"] = now_iso
            st["last_action_reason"] = f"Assenza Montagna Full-Auto ATTIVATA (T_min={saved_cfg['t_min_c']}°C, ACS 10°C, Standby+Antigelo)."
            if saved_cfg.get("dynamic_cron_enabled"):
                ok_cr, _ = update_cronjob_frequency(int(saved_cfg["cron_idle_minutes"]))
                cron_patches += 1
                if ok_cr:
                    st["current_cron_interval_min"] = int(saved_cfg["cron_idle_minutes"])
            record_api_usage(
                v_reads=v_reads,
                v_writes=v_writes,
                b_reads=b_reads,
                b_writes=b_writes,
                cron_patches=cron_patches,
                gh_runs=1 if is_gha else 0,
                event_label="cmd:autopilot_activate_away",
                state_dict=st,
            )
            state_already_recorded = True
            save_state(st)
            success = ok_s and ok_c and ok_n and ok_r and ok_d and ok_v and ok_b
            messages.extend([msg_s, msg_c, msg_d, msg_v, msg_b, st["last_action_reason"]])

        elif command == "autopilot_activate_comfort":
            from scripts.autopilot import (
                load_config,
                save_config,
                load_state,
                save_state,
                update_cronjob_frequency,
                record_api_usage,
                compute_comfort_desired_shift,
                compute_comfort_smart_target,
                compute_comfort_warmup_eta,
                compute_night_pause_dhw_target_c,
                eval_comfort_custom_night_schedule,
                _get_rome_tz,
                _load_recent_samples,
            )
            cfg = load_config()
            cfg.update(clean_params)
            cfg["enabled"] = True
            cfg["mode"] = "comfort_home"
            cfg["comfort_dhw_enabled"] = bool(clean_params.get("comfort_dhw_enabled", False))
            cfg["comfort_boost_enabled"] = False
            cfg["comfort_ramp_mode"] = str(clean_params.get("comfort_ramp_mode") or "eco").lower()
            cfg["comfort_arrival_target_utc"] = clean_params.get("comfort_arrival_target_utc")
            cfg["comfort_pre_arrival_hold_c"] = None
            if cfg["comfort_dhw_enabled"]:
                cfg["comfort_dhw_auto_on_utc"] = None
            elif "comfort_dhw_auto_on_utc" in clean_params:
                cfg["comfort_dhw_auto_on_utc"] = clean_params["comfort_dhw_auto_on_utc"]
            else:
                cfg["comfort_dhw_auto_on_utc"] = None
            saved_cfg = save_config(cfg)

            target_t = float(saved_cfg.get("comfort_target_temp_c") or 21.0)
            dhw_on = bool(saved_cfg.get("comfort_dhw_enabled", False))
            dhw_t = int(saved_cfg.get("comfort_dhw_temp_c") or 45)
            effective_dhw_t = dhw_t if dhw_on else 10
            force_temp = min(30.0, max(float(saved_cfg.get("comfort_bticino_force_on_temp_c") or 26.0), target_t + 4.0))

            v_tel = v_conn.get_telemetry() or {}
            v_reads += 1
            b_stat = b_conn.get_status() or {}
            b_reads += 1
            recent = _load_recent_samples(limit=5)
            last_rec = recent[-1] if recent else {}
            t_in_now = b_stat.get("indoor_temp_c")
            if t_in_now is None:
                t_in_now = last_rec.get("indoor_temp_bticino_c")
            t_in_f = float(t_in_now) if t_in_now is not None else 10.0
            oat_now = v_tel.get("outside_temp_c")
            if oat_now is None:
                oat_now = last_rec.get("external_temp_c")
            oat_f = float(oat_now) if oat_now is not None else 3.0
            lwt_now = v_tel.get("pdc_supply_temp_c")
            if lwt_now is None:
                lwt_now = last_rec.get("pdc_supply_temp_c")
            buf_now = v_tel.get("buffer_temp_c")
            if buf_now is None:
                buf_now = last_rec.get("buffer_temp_c")

            now_utc = datetime.now(timezone.utc)
            now_iso = now_utc.isoformat()
            wx_hourly, wx_bias, wx_frost_scale = [], 0.0, 1.0
            try:
                from scripts.weather_planner import load_weather_hourly_for_eta
                wx_hourly, wx_bias, wx_frost_scale = load_weather_hourly_for_eta(Config.DATA_DIR / "weather_forecast.json")
            except Exception:
                wx_hourly, wx_bias, wx_frost_scale = [], 0.0, 1.0

            eta_init = compute_comfort_warmup_eta(
                t_in_c=t_in_f,
                target_temp_c=target_t,
                oat_c=oat_f,
                boost_lwt_c=float(saved_cfg.get("comfort_normal_max_lwt_c") or 39.5),
                dhw_temp_c=v_tel.get("dhw_storage_temp_c"),
                dhw_target_c=float(dhw_t),
                started_utc=now_iso,
                now_utc=now_utc,
                start_temp_c=t_in_f,
                dhw_enabled=dhw_on,
                weather_hourly=wx_hourly,
                oat_bias_c=wx_bias,
                frost_penalty_scale=wx_frost_scale,
                ramp_mode=saved_cfg["comfort_ramp_mode"],
            )

            arr_raw = saved_cfg.get("comfort_arrival_target_utc")
            arr_dt = None
            if arr_raw:
                try:
                    arr_dt = datetime.fromisoformat(str(arr_raw).replace("Z", "+00:00"))
                    if arr_dt.tzinfo is None:
                        arr_dt = arr_dt.replace(tzinfo=timezone.utc)
                except Exception:
                    arr_dt = None

            scheduled_wait_active = False
            scheduled_start_est_utc = None
            cfg_eff = dict(saved_cfg)
            if arr_dt is not None and now_utc < arr_dt:
                hours_left = (arr_dt - now_utc).total_seconds() / 3600.0
                eco_h_min = float(eta_init.get("eco_hours_min") or eta_init.get("hours_min") or 0.0)
                eco_h_max = float(eta_init.get("eco_hours_max") or eta_init.get("hours_max") or 0.0)
                needed_eco_h = eco_h_max + 2.0
                if hours_left > needed_eco_h and t_in_f > 7.2:
                    scheduled_wait_active = True
                    scheduled_start_est_utc = (arr_dt - timedelta(hours=needed_eco_h)).isoformat()
                elif hours_left < eco_h_min + 0.5:
                    cfg_eff["comfort_ramp_mode"] = "fast"

            now_loc_act = now_utc.astimezone(_get_rome_tz())
            wx_sp_act = compute_comfort_smart_target(
                base_target_c=target_t,
                oat_c=oat_f,
                now_local=now_loc_act,
                cfg=dict(cfg_eff, comfort_night_eco_enabled=False),
                weather_hourly=wx_hourly,
                oat_bias_c=wx_bias,
                t_in_c=t_in_f,
            )
            night_sched_act = eval_comfort_custom_night_schedule(
                base_target_c=target_t,
                t_in_c=t_in_f,
                now_local=now_loc_act,
                cfg=cfg_eff,
                prev_latched=False,
                prev_phase=None,
                ramp_mode_eff=str(cfg_eff.get("comfort_ramp_mode") or "eco"),
                scheduled_wait_active=scheduled_wait_active,
                arrival_active_ramp=False,
                oat_c=oat_f,
                upcoming_night_min_oat_c=wx_sp_act.get("upcoming_night_min_oat_c"),
                next_day_max_oat_c=wx_sp_act.get("next_day_max_oat_c"),
                next_day_max_solar_wm2=wx_sp_act.get("next_day_max_solar_wm2"),
                prev_auto_locked_temp_c=None,
            )
            night_pause_act = (
                (not scheduled_wait_active)
                and bool(night_sched_act["active"])
                and (t_in_f >= float(night_sched_act["night_target_c"]) + 0.3)
                and (buf_now is None or float(buf_now) > 14.0)
            )
            eval_t_act = float(night_sched_act["night_target_c"]) if (not scheduled_wait_active and night_sched_act["active"]) else target_t

            phase, sp_int, desired_lwt, desired_shift = compute_comfort_desired_shift(
                t_in_c=t_in_f,
                target_temp_c=eval_t_act,
                oat_c=oat_f,
                cfg=cfg_eff,
                trim_k=0,
                slope=0.6,
                live_lwt_c=float(lwt_now) if lwt_now is not None else None,
                live_buf_c=float(buf_now) if buf_now is not None else None,
                current_shift=None,
            )

            ok_s, msg_s = v_conn.set_heating_schedule_simple(
                days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                start="00:00",
                end="24:00",
                mode="normal",
                clear=False,
            )
            ok_c, msg_c = v_conn.set_heating_curve(slope=0.6, shift=desired_shift)
            ok_n, msg_n = v_conn.set_normal_temperature(float(sp_int))
            ok_r, msg_r = v_conn.set_reduced_temperature(float(sp_int))
            ok_d, msg_d = v_conn.set_dhw_temperature(effective_dhw_t)
            act_gf_paused = False
            if scheduled_wait_active:
                wait_mode = "dhw" if dhw_on else "standby"
                ok_v, msg_v = v_conn.set_mode(wait_mode)
                ok_b, msg_b = b_conn.set_thermostat_mode("hg")
                phase = "SCHEDULED_WAIT"
                act_gf_paused = True
                b_reads += 1
            elif night_pause_act:
                wait_mode = "dhw" if dhw_on else "standby"
                ok_v, msg_v = v_conn.set_mode(wait_mode)
                if buf_now is None or float(buf_now) <= t_in_f + 8.5:
                    ok_b, msg_b = b_conn.set_thermostat_mode("hg")
                    act_gf_paused = True
                    b_reads += 1
                else:
                    ok_b, msg_b = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                    act_gf_paused = False
                phase = "NIGHT_SETBACK_PAUSE"
            else:
                ok_v, msg_v = v_conn.set_mode("dhwAndHeating")
                ok_b, msg_b = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
            v_writes += 6
            v_reads += 7
            b_writes += 1

            st = load_state()
            st["state"] = "COMFORT_ACTIVE"
            st["active_mode_profile"] = "comfort_home"
            st["state_since_utc"] = now_iso
            st["below_threshold_since_utc"] = None
            st["cycle_started_utc"] = None
            st["drain_started_utc"] = None
            st["comfort_started_utc"] = now_iso
            st["comfort_start_temp_c"] = t_in_f
            st["comfort_phase"] = phase
            st["comfort_trim_k"] = 0
            st["comfort_last_trim_utc"] = None
            st["comfort_last_defrost_utc"] = None
            st["comfort_last_shift_dir"] = 0
            st["comfort_solar_pause_since_utc"] = None
            st["comfort_low_load_pause_since_utc"] = None
            st["comfort_night_sched_latched"] = bool(night_sched_act["latched"])
            st["comfort_night_pause_since_utc"] = now_iso if night_pause_act else None
            st["comfort_night_restarted_utc"] = None
            st["comfort_night_auto_locked_temp_c"] = night_sched_act.get("auto_locked_temp_c")
            st["comfort_night_optimum_start_active"] = False
            st["comfort_solar_gf_paused"] = bool(act_gf_paused)
            st["comfort_solar_gf_reopened_utc"] = None
            st["comfort_last_pause_exit_utc"] = None
            st["comfort_last_night_pause_exit_utc"] = None
            st["comfort_scheduled_wait_active"] = bool(scheduled_wait_active)
            st["comfort_scheduled_start_est_utc"] = scheduled_start_est_utc
            st["comfort_schedule_24h_applied"] = False
            st["comfort_last_curve_write_utc"] = now_iso
            st["comfort_last_bticino_refresh_utc"] = now_iso
            st["comfort_target_lwt_c"] = desired_lwt
            st["comfort_schedule_24h_applied"] = bool(ok_s)
            st["comfort_applied_sp_c"] = sp_int
            st["comfort_applied_shift_k"] = desired_shift
            st["calculated_target_lwt_c"] = desired_lwt
            st["calculated_pdc_setpoint_c"] = sp_int
            st["target_pdc_setpoint_c"] = sp_int
            st["calculated_curve_shift"] = desired_shift
            st["comfort_eta"] = eta_init
            if night_sched_act["active"]:
                st["comfort_smart_plan"] = {
                    "base_target_c": round(target_t, 1),
                    "effective_target_c": round(eval_t_act, 1),
                    "offset_c": round(eval_t_act - target_t, 1),
                    "regime": "night_custom",
                    "reason": night_sched_act["reason"],
                    "in_night_window": True,
                    "night_sched_enabled": True,
                    "night_sched_mode": str(night_sched_act["mode"]),
                    "night_sched_active": True,
                    "night_sched_bypassed_warmup": False,
                    "night_sched_bypassed_freeze": False,
                    "night_sched_temp_c": round(eval_t_act, 1),
                    "night_sched_recommended_c": round(float(night_sched_act["recommended_temp_c"]), 1),
                    "night_sched_start": str(night_sched_act["start_hhmm"]),
                    "night_sched_end": str(night_sched_act["end_hhmm"]),
                    "night_setback_pause": bool(night_pause_act),
                }
            st["last_action_utc"] = now_iso
            auto_on_tag = f" + ⏰ Auto ON" if (not dhw_on and saved_cfg.get("comfort_dhw_auto_on_utc")) else ""
            acs_txt = f"ACS ON {dhw_t}°C" if dhw_on else f"ACS OFF (10°C{auto_on_tag})"
            if scheduled_wait_active and scheduled_start_est_utc:
                st["last_action_reason"] = (
                    f"🗓️ Comfort Casa H24 PROGRAMMATO (T_casa {t_in_f:.1f}°C → {target_t:.1f}°C, {acs_txt}, "
                    f"attesa arrivo: avvio stimato {scheduled_start_est_utc[:16].replace('T', ' ')} UTC)."
                )
            elif night_pause_act:
                gf_txt = "Grundfos OFF" if act_gf_paused else "Scarico puffer"
                st["last_action_reason"] = (
                    f"🌙 Comfort Casa H24 ATTIVATO in Pausa Notturna ({t_in_f:.1f}°C → notte {eval_t_act:.1f}°C "
                    f"{night_sched_act['start_hhmm']}–{night_sched_act['end_hhmm']}, {gf_txt}, {acs_txt})."
                )
            else:
                rm_lbl = "Rapido" if cfg_eff["comfort_ramp_mode"] == "fast" else "Ottimizzato"
                st["last_action_reason"] = (
                    f"🔥 Riscaldamento Casa H24 ATTIVATO ({rm_lbl}, T_casa {t_in_f:.1f}°C → {target_t:.1f}°C, "
                    f"{acs_txt}, Curva SP={sp_int}°C Shift={desired_shift:+d} → LWT {desired_lwt:.1f}°C)."
                )
            startup_cron = int(saved_cfg.get("cron_comfort_startup_minutes") or 3)
            if saved_cfg.get("dynamic_cron_enabled"):
                ok_cr, _ = update_cronjob_frequency(startup_cron)
                cron_patches += 1
                if ok_cr:
                    st["current_cron_interval_min"] = startup_cron
            record_api_usage(
                v_reads=v_reads,
                v_writes=v_writes,
                b_reads=b_reads,
                b_writes=b_writes,
                cron_patches=cron_patches,
                gh_runs=1 if is_gha else 0,
                event_label="cmd:autopilot_activate_comfort",
                state_dict=st,
            )
            state_already_recorded = True
            save_state(st)
            success = ok_s and ok_c and ok_n and ok_r and ok_d and ok_v and ok_b
            messages.extend([msg_c, msg_d, msg_v, msg_b, st["last_action_reason"]])

        elif command == "autopilot_update_comfort_targets":
            from api.viessmann import compute_wo1c_lwt
            from scripts.autopilot import (
                load_config,
                save_config,
                load_state,
                save_state,
                record_api_usage,
                compute_comfort_desired_shift,
                compute_comfort_smart_target,
                compute_comfort_warmup_eta,
                compute_night_pause_dhw_target_c,
                eval_comfort_custom_night_schedule,
                _is_dhw_charging_sample,
                _get_rome_tz,
                _load_recent_samples,
            )
            cfg = load_config()
            old_t = float(cfg.get("comfort_target_temp_c") or 21.0)
            old_ramp_mode = str(cfg.get("comfort_ramp_mode") or "eco").lower()
            cfg.update(clean_params)
            if "comfort_target_temp_c" in clean_params and "comfort_arrival_target_utc" not in clean_params:
                cfg["comfort_arrival_target_utc"] = None
                cfg["comfort_pre_arrival_hold_c"] = None
            elif "comfort_arrival_target_utc" in clean_params and clean_params.get("comfort_arrival_target_utc") is None:
                cfg["comfort_pre_arrival_hold_c"] = None
            if cfg.get("comfort_dhw_enabled"):
                cfg["comfort_dhw_auto_on_utc"] = None
            saved_cfg = save_config(cfg)
            new_t = float(saved_cfg.get("comfort_target_temp_c") or 21.0)
            dhw_on = bool(saved_cfg.get("comfort_dhw_enabled", False))
            new_dhw = int(saved_cfg.get("comfort_dhw_temp_c") or 45)
            effective_dhw = new_dhw if dhw_on else 10
            st = load_state()

            if saved_cfg.get("enabled") and saved_cfg.get("mode") == "comfort_home":
                v_tel = v_conn.get_telemetry() or {}
                v_reads += 1
                b_stat = b_conn.get_status() or {}
                b_reads += 1
                recent = _load_recent_samples(limit=5)
                last_rec = recent[-1] if recent else {}
                t_in_now = b_stat.get("indoor_temp_c") if b_stat.get("indoor_temp_c") is not None else last_rec.get("indoor_temp_bticino_c")
                t_in_f = float(t_in_now) if t_in_now is not None else 18.0
                oat_now = v_tel.get("outside_temp_c") if v_tel.get("outside_temp_c") is not None else last_rec.get("external_temp_c")
                oat_f = float(oat_now) if oat_now is not None else 3.0
                lwt_now = v_tel.get("pdc_supply_temp_c") if v_tel.get("pdc_supply_temp_c") is not None else last_rec.get("pdc_supply_temp_c")
                buf_now = v_tel.get("buffer_temp_c") if v_tel.get("buffer_temp_c") is not None else last_rec.get("buffer_temp_c")

                now_utc = datetime.now(timezone.utc)
                now_iso = now_utc.isoformat()
                wx_hourly, wx_bias, wx_frost_scale = [], 0.0, 1.0
                try:
                    from scripts.weather_planner import load_weather_hourly_for_eta
                    wx_hourly, wx_bias, wx_frost_scale = load_weather_hourly_for_eta(Config.DATA_DIR / "weather_forecast.json")
                except Exception:
                    wx_hourly, wx_bias, wx_frost_scale = [], 0.0, 1.0

                eta_upd = compute_comfort_warmup_eta(
                    t_in_c=t_in_f,
                    target_temp_c=new_t,
                    oat_c=oat_f,
                    boost_lwt_c=float(saved_cfg.get("comfort_normal_max_lwt_c") or 39.5),
                    dhw_temp_c=v_tel.get("dhw_storage_temp_c"),
                    dhw_target_c=float(new_dhw),
                    started_utc=st.get("comfort_started_utc"),
                    now_utc=now_utc,
                    start_temp_c=st.get("comfort_start_temp_c"),
                    dhw_enabled=dhw_on,
                    weather_hourly=wx_hourly,
                    oat_bias_c=wx_bias,
                    frost_penalty_scale=wx_frost_scale,
                    ramp_mode=str(saved_cfg.get("comfort_ramp_mode") or "eco"),
                )

                arr_raw = saved_cfg.get("comfort_arrival_target_utc")
                arr_dt = None
                if arr_raw:
                    try:
                        arr_dt = datetime.fromisoformat(str(arr_raw).replace("Z", "+00:00"))
                        if arr_dt.tzinfo is None:
                            arr_dt = arr_dt.replace(tzinfo=timezone.utc)
                    except Exception:
                        arr_dt = None

                scheduled_wait_active = False
                scheduled_standby_pause = False
                scheduled_start_est_utc = None
                eval_t = new_t
                cfg_eff = dict(saved_cfg)
                if arr_dt is not None and now_utc < arr_dt and t_in_f < new_t - 0.5:
                    hours_left = (arr_dt - now_utc).total_seconds() / 3600.0
                    eco_h_min = float(eta_upd.get("eco_hours_min") or eta_upd.get("hours_min") or 0.0)
                    eco_h_max = float(eta_upd.get("eco_hours_max") or eta_upd.get("hours_max") or 0.0)
                    needed_eco_h = eco_h_max + 2.0
                    if hours_left > needed_eco_h and t_in_f > 7.2:
                        scheduled_wait_active = True
                        scheduled_start_est_utc = (arr_dt - timedelta(hours=needed_eco_h)).isoformat()
                        if 10.0 <= old_t <= 25.0 and old_t < new_t - 0.5:
                            saved_cfg["comfort_pre_arrival_hold_c"] = old_t
                            save_config(saved_cfg)
                            eval_t = old_t
                        elif saved_cfg.get("comfort_pre_arrival_hold_c") is not None:
                            ph = float(saved_cfg["comfort_pre_arrival_hold_c"])
                            if 10.0 <= ph <= 25.0 and ph < new_t - 0.5:
                                eval_t = ph
                            else:
                                scheduled_standby_pause = True
                        else:
                            scheduled_standby_pause = True
                    else:
                        if saved_cfg.get("comfort_pre_arrival_hold_c") is not None:
                            saved_cfg["comfort_pre_arrival_hold_c"] = None
                            save_config(saved_cfg)
                        if hours_left < eco_h_min + 0.5:
                            cfg_eff["comfort_ramp_mode"] = "fast"
                else:
                    if saved_cfg.get("comfort_pre_arrival_hold_c") is not None:
                        saved_cfg["comfort_pre_arrival_hold_c"] = None
                        save_config(saved_cfg)

                if abs(new_t - old_t) >= 1.5 and not scheduled_wait_active:
                    trim_k = int(round(int(st.get("comfort_trim_k") or 0) * 0.5))
                    st["comfort_last_trim_utc"] = None
                else:
                    trim_k = int(st.get("comfort_trim_k") or 0)

                if not scheduled_wait_active and new_t >= t_in_f + 1.0 and new_t >= old_t + 1.0:
                    st["comfort_start_temp_c"] = t_in_f

                now_loc_upd = now_utc.astimezone(_get_rome_tz())
                wx_sp_upd = compute_comfort_smart_target(
                    base_target_c=eval_t,
                    oat_c=oat_f,
                    now_local=now_loc_upd,
                    cfg=dict(cfg_eff, comfort_night_eco_enabled=False),
                    weather_hourly=wx_hourly,
                    oat_bias_c=wx_bias,
                    t_in_c=t_in_f,
                )
                reset_latch = (new_t >= old_t + 1.0) or (not bool(saved_cfg.get("comfort_night_sched_enabled", False)))
                night_sched_upd = eval_comfort_custom_night_schedule(
                    base_target_c=eval_t,
                    t_in_c=t_in_f,
                    now_local=now_loc_upd,
                    cfg=cfg_eff,
                    prev_latched=(False if reset_latch else bool(st.get("comfort_night_sched_latched"))),
                    prev_phase=st.get("comfort_phase"),
                    ramp_mode_eff=str(cfg_eff.get("comfort_ramp_mode") or "eco"),
                    scheduled_wait_active=scheduled_wait_active,
                    arrival_active_ramp=False,
                    oat_c=oat_f,
                    upcoming_night_min_oat_c=wx_sp_upd.get("upcoming_night_min_oat_c"),
                    next_day_max_oat_c=wx_sp_upd.get("next_day_max_oat_c"),
                    next_day_max_solar_wm2=wx_sp_upd.get("next_day_max_solar_wm2"),
                    prev_auto_locked_temp_c=None,
                )
                night_pause_now = False
                eval_t_live = eval_t
                if (not scheduled_standby_pause) and (not scheduled_wait_active):
                    if night_sched_upd["active"]:
                        eval_t_live = float(night_sched_upd["night_target_c"])
                        night_pause_now = (t_in_f >= eval_t_live + 0.3) and (buf_now is None or float(buf_now) > 14.0)
                    elif wx_sp_upd.get("effective_target_c") is not None:
                        eval_t_live = float(wx_sp_upd["effective_target_c"])

                live_shift_raw = v_tel.get("heating_curve_shift")
                if live_shift_raw is None:
                    live_shift_raw = st.get("comfort_applied_shift_k")
                live_shift_tel = int(round(float(live_shift_raw))) if live_shift_raw is not None else None
                live_comp_active = (v_tel.get("compressor_active") == 1) or (float(v_tel.get("compressor_modulation_percent") or 0.0) > 0.0)
                live_ewt = v_tel.get("pdc_return_temp_c")
                live_dhw_charging = _is_dhw_charging_sample(v_tel)
                leg_running_cmd = (str(st.get("legionella_status") or "") == "running")
                cmd_dhw_target = (
                    compute_night_pause_dhw_target_c(new_dhw)
                    if (night_pause_now and dhw_on and not leg_running_cmd and not live_dhw_charging)
                    else effective_dhw
                )
                prev_ph = str(st.get("comfort_phase") or "")
                ramp_mode_now = str(cfg_eff.get("comfort_ramp_mode") or "eco").lower()

                preserve_running_curve = (
                    abs(new_t - old_t) < 0.05
                    and ramp_mode_now == old_ramp_mode
                    and not scheduled_standby_pause
                    and not scheduled_wait_active
                    and not night_pause_now
                    and prev_ph in ("PREHEAT_NORMAL", "APPROACH", "MAINTAIN")
                    and live_shift_tel is not None
                )

                ok_c = True
                ok_n = True
                ok_r = True
                if preserve_running_curve:
                    phase = prev_ph
                    desired_shift = live_shift_tel
                    sp_int = int(st.get("comfort_applied_sp_c") or max(14, min(26, int(math.floor(eval_t_live + 0.5)))))
                    desired_lwt = round(compute_wo1c_lwt(oat_f, float(sp_int), 0.6, float(desired_shift)), 1)
                    msg_c = f"Curva preservata (Shift={desired_shift:+d})"
                    msg_n = ""
                    msg_r = ""
                    live_norm_tel = v_tel.get("normal_setpoint_c")
                    live_red_tel = v_tel.get("reduced_setpoint_c")
                    if live_norm_tel is None or int(round(float(live_norm_tel))) != sp_int:
                        ok_n, msg_n = v_conn.set_normal_temperature(float(sp_int))
                        v_writes += 1
                        v_reads += 1
                    if live_red_tel is None or int(round(float(live_red_tel))) != sp_int:
                        ok_r, msg_r = v_conn.set_reduced_temperature(float(sp_int))
                        v_writes += 1
                        v_reads += 1
                    ok_d, msg_d = v_conn.set_dhw_temperature(cmd_dhw_target)
                    v_writes += 1
                    v_reads += 1
                else:
                    phase, sp_int, desired_lwt, desired_shift = compute_comfort_desired_shift(
                        t_in_c=t_in_f,
                        target_temp_c=eval_t_live,
                        oat_c=oat_f,
                        cfg=cfg_eff,
                        trim_k=trim_k,
                        slope=0.6,
                        live_lwt_c=float(lwt_now) if lwt_now is not None else None,
                        live_buf_c=float(buf_now) if buf_now is not None else None,
                        current_shift=(live_shift_tel if (live_shift_tel is not None and abs(new_t - old_t) < 0.5) else None),
                        prev_phase=prev_ph or None,
                    )
                    if (
                        live_comp_active
                        and not live_dhw_charging
                        and live_shift_tel is not None
                        and desired_shift < live_shift_tel
                        and live_ewt is not None
                    ):
                        ewt_margin = 1.9 if (t_in_f >= eval_t_live + 0.1) else 0.7
                        while (
                            desired_shift < live_shift_tel
                            and compute_wo1c_lwt(oat_f, float(sp_int), 0.6, float(desired_shift)) < float(live_ewt) - ewt_margin
                        ):
                            desired_shift += 1
                        desired_lwt = round(compute_wo1c_lwt(oat_f, float(sp_int), 0.6, float(desired_shift)), 1)
                    ok_c, msg_c = v_conn.set_heating_curve(slope=0.6, shift=desired_shift)
                    ok_n, msg_n = v_conn.set_normal_temperature(float(sp_int))
                    ok_r, msg_r = v_conn.set_reduced_temperature(float(sp_int))
                    ok_d, msg_d = v_conn.set_dhw_temperature(cmd_dhw_target)
                    v_writes += 4
                    v_reads += 4

                ok_m = True
                gf_paused_out = False
                if scheduled_standby_pause:
                    wait_mode = "dhw" if dhw_on else "standby"
                    if v_tel.get("active_mode") != wait_mode:
                        ok_m, _ = v_conn.set_mode(wait_mode)
                        v_writes += 1
                        v_reads += 1
                    ok_b, msg_b = b_conn.set_thermostat_mode("hg")
                    b_reads += 1
                    b_writes += 1
                    phase = "SCHEDULED_WAIT"
                    gf_paused_out = True
                elif night_pause_now:
                    wait_mode = "dhw" if dhw_on else "standby"
                    if v_tel.get("active_mode") != wait_mode:
                        ok_m, _ = v_conn.set_mode(wait_mode)
                        v_writes += 1
                        v_reads += 1
                    if buf_now is None or float(buf_now) <= t_in_f + 8.5:
                        ok_b, msg_b = b_conn.set_thermostat_mode("hg")
                        b_reads += 1
                        b_writes += 1
                        gf_paused_out = True
                    else:
                        force_temp = min(30.0, max(float(saved_cfg.get("comfort_bticino_force_on_temp_c") or 26.0), eval_t_live + 4.0))
                        ok_b, msg_b = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                        b_writes += 1
                        gf_paused_out = False
                    phase = "NIGHT_SETBACK_PAUSE"
                else:
                    if v_tel.get("active_mode") != "dhwAndHeating":
                        ok_m, _ = v_conn.set_mode("dhwAndHeating")
                        v_writes += 1
                        v_reads += 1
                    force_temp = min(30.0, max(float(saved_cfg.get("comfort_bticino_force_on_temp_c") or 26.0), eval_t_live + 4.0))
                    ok_b, msg_b = b_conn.set_thermostat_setpoint(temp=force_temp, mode="manual", duration_minutes=1440)
                    b_writes += 1

                st["comfort_phase"] = phase
                st["comfort_trim_k"] = trim_k
                if not preserve_running_curve:
                    st["comfort_last_curve_write_utc"] = now_iso
                    st["comfort_last_shift_dir"] = 0
                st["comfort_solar_pause_since_utc"] = None
                st["comfort_low_load_pause_since_utc"] = None
                st["comfort_night_sched_latched"] = bool(night_sched_upd["latched"]) if (not scheduled_standby_pause and not scheduled_wait_active) else False
                st["comfort_night_pause_since_utc"] = now_iso if night_pause_now else None
                st["comfort_night_restarted_utc"] = None
                st["comfort_night_auto_locked_temp_c"] = (
                    night_sched_upd.get("auto_locked_temp_c")
                    if (not scheduled_standby_pause and not scheduled_wait_active)
                    else None
                )
                st["comfort_night_optimum_start_active"] = False
                st["comfort_last_night_pause_exit_utc"] = None
                st["comfort_solar_gf_paused"] = bool(gf_paused_out)
                st["comfort_solar_gf_reopened_utc"] = None
                st["comfort_scheduled_wait_active"] = bool(scheduled_wait_active)
                st["comfort_scheduled_start_est_utc"] = scheduled_start_est_utc
                st["comfort_last_bticino_refresh_utc"] = now_iso
                st["comfort_target_lwt_c"] = desired_lwt
                st["comfort_applied_sp_c"] = sp_int
                st["comfort_applied_shift_k"] = desired_shift
                st["calculated_target_lwt_c"] = desired_lwt
                st["calculated_pdc_setpoint_c"] = sp_int
                st["target_pdc_setpoint_c"] = sp_int
                st["calculated_curve_shift"] = desired_shift
                st["comfort_eta"] = eta_upd
                prev_sp = st.get("comfort_smart_plan") if isinstance(st.get("comfort_smart_plan"), dict) else {}
                sp_upd = dict(prev_sp)
                sp_upd["base_target_c"] = round(eval_t, 1)
                sp_upd["night_sched_enabled"] = bool(saved_cfg.get("comfort_night_sched_enabled", False))
                sp_upd["night_sched_mode"] = str(night_sched_upd["mode"])
                sp_upd["night_sched_active"] = bool((not scheduled_standby_pause) and (not scheduled_wait_active) and night_sched_upd["active"])
                sp_upd["night_sched_bypassed_warmup"] = bool((not scheduled_standby_pause) and (not scheduled_wait_active) and night_sched_upd["bypassed_warmup"])
                sp_upd["night_sched_bypassed_freeze"] = bool((not scheduled_standby_pause) and (not scheduled_wait_active) and night_sched_upd["bypassed_freeze"])
                sp_upd["night_sched_temp_c"] = round(float(night_sched_upd["night_target_c"]), 1)
                sp_upd["night_sched_recommended_c"] = round(float(night_sched_upd["recommended_temp_c"]), 1)
                sp_upd["night_sched_start"] = str(night_sched_upd["start_hhmm"])
                sp_upd["night_sched_end"] = str(night_sched_upd["end_hhmm"])
                sp_upd["night_setback_pause"] = bool(night_pause_now)
                sp_upd["night_dhw_hold_active"] = bool(night_pause_now and dhw_on and not leg_running_cmd)
                sp_upd["night_dhw_target_c"] = int(cmd_dhw_target) if dhw_on else None
                if sp_upd["night_sched_active"]:
                    sp_upd["effective_target_c"] = round(eval_t_live, 1)
                    sp_upd["offset_c"] = round(eval_t_live - eval_t, 1)
                    sp_upd["regime"] = "night_custom"
                    sp_upd["reason"] = night_sched_upd["reason"]
                    sp_upd["in_night_window"] = True
                elif (not scheduled_standby_pause) and (not scheduled_wait_active):
                    sp_upd["effective_target_c"] = round(float(wx_sp_upd.get("effective_target_c") if wx_sp_upd.get("effective_target_c") is not None else eval_t), 1)
                    sp_upd["offset_c"] = round(float(wx_sp_upd.get("offset_c") or 0.0), 1)
                    sp_upd["regime"] = str(wx_sp_upd.get("regime") or "normal")
                    sp_upd["reason"] = str(night_sched_upd["reason"] if night_sched_upd["bypassed_warmup"] else (wx_sp_upd.get("reason") or "Target standard attivo."))
                elif prev_sp.get("regime") == "night_custom":
                    sp_upd["effective_target_c"] = round(eval_t, 1)
                    sp_upd["offset_c"] = 0.0
                    sp_upd["regime"] = "normal"
                    if night_sched_upd["bypassed_warmup"]:
                        sp_upd["reason"] = night_sched_upd["reason"]
                st["comfort_smart_plan"] = sp_upd
                st["last_action_utc"] = now_iso
                acs_txt = f"ACS ON {new_dhw}°C" if dhw_on else "ACS OFF (10°C)"
                night_tag = (
                    f", Notte {night_sched_upd['night_target_c']:.1f}°C ({night_sched_upd['start_hhmm']}–{night_sched_upd['end_hhmm']})"
                    if saved_cfg.get("comfort_night_sched_enabled")
                    else ""
                )
                if scheduled_wait_active and scheduled_start_est_utc:
                    hold_txt = f", mantengo {eval_t:.1f}°C" if not scheduled_standby_pause else ", pausa standby"
                    st["last_action_reason"] = (
                        f"🗓️ Arrivo programmato per {new_t:.1f}°C{hold_txt} (avvio stimato "
                        f"{scheduled_start_est_utc[:16].replace('T', ' ')} UTC, {acs_txt})."
                    )
                elif night_pause_now:
                    gf_txt = "Grundfos OFF" if gf_paused_out else "Scarico puffer"
                    st["last_action_reason"] = (
                        f"🌙 Pausa Notturna ATTIVA: Casa {t_in_f:.1f}°C → notte {eval_t_live:.1f}°C "
                        f"({night_sched_upd['start_hhmm']}–{night_sched_upd['end_hhmm']}, {gf_txt}, {acs_txt})."
                    )
                else:
                    rm_lbl = "Rapido" if cfg_eff.get("comfort_ramp_mode") == "fast" else "Ottimizzato"
                    st["last_action_reason"] = f"🌡️ Aggiornato Comfort ({rm_lbl}): Casa {new_t:.1f}°C{night_tag}, {acs_txt} (LWT {desired_lwt:.1f}°C)."
                record_api_usage(v_reads=v_reads, v_writes=v_writes, b_reads=b_reads, b_writes=b_writes, gh_runs=1 if is_gha else 0, event_label="cmd:autopilot_update_comfort_targets", state_dict=st)
                state_already_recorded = True
                save_state(st)
                success = ok_c and ok_n and ok_r and ok_d and ok_m and ok_b
                messages.extend([msg_c, msg_d, msg_b, st["last_action_reason"]])
            else:
                night_note = (
                    (
                        f", Notte Auto (22:30–06:30)"
                        if saved_cfg.get("comfort_night_sched_mode", "auto") == "auto"
                        else f", Notte {float(saved_cfg.get('comfort_night_sched_temp_c') or 17.0):.1f}°C ({saved_cfg.get('comfort_night_sched_start') or '22:30'}–{saved_cfg.get('comfort_night_sched_end') or '06:30'})"
                    )
                    if saved_cfg.get("comfort_night_sched_enabled")
                    else ""
                )
                st["last_action_reason"] = f"💾 Temperature Comfort salvate: Casa {new_t:.1f}°C{night_note}, ACS {new_dhw}°C."
                save_state(st)
                success = True
                messages.append(st["last_action_reason"])

        elif command == "autopilot_activate_summer":
            from scripts.autopilot import (
                load_config,
                save_config,
                load_state,
                save_state,
                update_cronjob_frequency,
                record_api_usage,
            )
            cfg = load_config()
            cfg.update(clean_params)
            cfg["enabled"] = True
            cfg["mode"] = "summer_dhw"
            cfg["comfort_dhw_auto_on_utc"] = None
            cfg["comfort_boost_enabled"] = False
            cfg["comfort_ramp_mode"] = "eco"
            cfg["comfort_arrival_target_utc"] = None
            cfg["comfort_pre_arrival_hold_c"] = None
            saved_cfg = save_config(cfg)
            dhw_t = int(saved_cfg.get("summer_dhw_temp_c") or saved_cfg.get("comfort_dhw_temp_c") or 45)

            ok_c, msg_c = v_conn.set_heating_curve(slope=0.6, shift=0)
            ok_d, msg_d = v_conn.set_dhw_temperature(dhw_t)
            ok_v, msg_v = v_conn.set_mode("dhw")
            ok_b, msg_b = b_conn.set_thermostat_mode("hg")
            v_writes += 3
            v_reads += 4
            b_reads += 1
            b_writes += 1

            now_iso = datetime.now(timezone.utc).isoformat()
            st = load_state()
            st["state"] = "SUMMER_DHW"
            st["active_mode_profile"] = "summer_dhw"
            st["state_since_utc"] = now_iso
            st["below_threshold_since_utc"] = None
            st["cycle_started_utc"] = None
            st["drain_started_utc"] = None
            st["comfort_started_utc"] = None
            st["comfort_start_temp_c"] = None
            st["comfort_phase"] = None
            st["comfort_trim_k"] = 0
            st["comfort_last_defrost_utc"] = None
            st["comfort_last_shift_dir"] = 0
            st["comfort_solar_pause_since_utc"] = None
            st["comfort_solar_gf_paused"] = False
            st["comfort_solar_gf_reopened_utc"] = None
            st["comfort_last_pause_exit_utc"] = None
            st["comfort_last_night_pause_exit_utc"] = None
            st["comfort_scheduled_wait_active"] = False
            st["comfort_scheduled_start_est_utc"] = None
            st["comfort_low_load_pause_since_utc"] = None
            st["comfort_night_sched_latched"] = False
            st["comfort_night_pause_since_utc"] = None
            st["comfort_night_restarted_utc"] = None
            st["comfort_night_auto_locked_temp_c"] = None
            st["comfort_night_optimum_start_active"] = False
            st["last_action_utc"] = now_iso
            st["last_action_reason"] = f"☀️ Estate Solo Acqua Calda ATTIVATA (ACS {dhw_t}°C, riscaldamento spento)."
            summer_cron = int(saved_cfg.get("cron_summer_minutes") or 15)
            if saved_cfg.get("dynamic_cron_enabled"):
                ok_cr, _ = update_cronjob_frequency(summer_cron)
                cron_patches += 1
                if ok_cr:
                    st["current_cron_interval_min"] = summer_cron
            record_api_usage(
                v_reads=v_reads,
                v_writes=v_writes,
                b_reads=b_reads,
                b_writes=b_writes,
                cron_patches=cron_patches,
                gh_runs=1 if is_gha else 0,
                event_label="cmd:autopilot_activate_summer",
                state_dict=st,
            )
            state_already_recorded = True
            save_state(st)
            success = ok_c and ok_d and ok_v and ok_b
            messages.extend([msg_c, msg_d, msg_v, msg_b, st["last_action_reason"]])

        elif command == "autopilot_update_summer_dhw":
            from scripts.autopilot import (
                load_config,
                save_config,
                load_state,
                save_state,
                record_api_usage,
            )
            cfg = load_config()
            cfg["summer_dhw_temp_c"] = int(clean_params["summer_dhw_temp_c"])
            saved_cfg = save_config(cfg)
            dhw_t = int(saved_cfg["summer_dhw_temp_c"])
            st = load_state()

            if saved_cfg.get("enabled") and saved_cfg.get("mode") == "summer_dhw":
                ok_d, msg_d = v_conn.set_dhw_temperature(dhw_t)
                v_writes += 1
                v_reads += 1
                now_iso = datetime.now(timezone.utc).isoformat()
                st["last_action_utc"] = now_iso
                st["last_action_reason"] = f"☀️ Aggiornata Acqua Calda Estate a {dhw_t}°C."
                record_api_usage(
                    v_reads=v_reads,
                    v_writes=v_writes,
                    gh_runs=1 if is_gha else 0,
                    event_label="cmd:autopilot_update_summer_dhw",
                    state_dict=st,
                )
                state_already_recorded = True
                save_state(st)
                success = ok_d
                messages.extend([msg_d, st["last_action_reason"]])
            else:
                st["last_action_reason"] = f"💾 Temperatura Acqua Estate salvata: {dhw_t}°C."
                save_state(st)
                success = True
                messages.append(st["last_action_reason"])

        elif command == "legionella_postpone_night":
            from scripts.autopilot import (
                ALLOWED_LEGIONELLA_NIGHT_HOURS,
                compute_next_legionella_night_date,
                load_config,
                load_state,
                save_state,
                record_api_usage,
                _get_rome_tz,
            )
            cfg = load_config()
            st = load_state()
            if str(st.get("legionella_status") or "") == "running":
                v_conn = ViessmannConnector()
                v_conn.connect()
                v_reads += 1
                ok_d, msg_d = v_conn.set_dhw_onetime_charge(False)
                v_writes += 1
            else:
                ok_d, msg_d = True, "Antilegionella prenotata per la fascia notturna Silent + L1."
            now_utc = datetime.now(timezone.utc)
            now_loc = now_utc.astimezone(_get_rome_tz())
            raw_nh = int(cfg.get("legionella_night_hour") if cfg.get("legionella_night_hour") is not None else 3) % 24
            night_h = raw_nh if raw_nh in ALLOWED_LEGIONELLA_NIGHT_HOURS else 3
            start_win_m = int(cfg.get("legionella_start_window_minutes") if cfg.get("legionella_start_window_minutes") is not None else 45)
            target_date = compute_next_legionella_night_date(now_loc, night_h, start_win_m)
            st["legionella_status"] = "postponed_tonight"
            st["legionella_postponed_until_night_date"] = target_date
            st["legionella_scheduled_night_date"] = target_date
            st["legionella_last_attempt_date"] = None
            st["legionella_started_utc"] = None
            st["legionella_last_rise_utc"] = None
            st["legionella_last_error"] = None
            st["dhw_idle_since_utc"] = None
            st["last_action_utc"] = now_utc.isoformat()
            st["last_action_reason"] = f"🌙 Antilegionella (60 °C) prenotata per il {target_date} alle {night_h:02d}:00 (Silent + L1)."
            record_api_usage(v_reads=v_reads, v_writes=v_writes, gh_runs=1 if is_gha else 0, event_label="cmd:legionella_postpone_night", state_dict=st)
            state_already_recorded = True
            save_state(st)
            success = ok_d
            messages.extend([msg_d, st["last_action_reason"]])

        elif command == "legionella_trigger_now":
            from scripts.autopilot import load_config, load_state, save_state, record_api_usage, _get_rome_tz
            cfg = load_config()
            st = load_state()
            target_c = int(round(float(cfg.get("legionella_target_temp_c") or 60)))
            v_tel = v_conn.get_telemetry() or {}
            v_reads += 1
            t2_live = v_tel.get("dhw_temp2_setpoint_c")
            ok_t2, msg_t2 = (True, f"Temp. 2 già a {target_c}°C.")
            if t2_live is None or int(round(float(t2_live))) != target_c:
                ok_t2, msg_t2 = v_conn.set_dhw_temp2(target_c)
                v_reads += 1
                v_writes += 1
            ok_otc, msg_otc = v_conn.set_dhw_onetime_charge(True)
            v_writes += 1
            now_utc = datetime.now(timezone.utc)
            now_loc = now_utc.astimezone(_get_rome_tz())
            now_iso = now_utc.isoformat()
            if ok_otc:
                st["legionella_status"] = "running"
                st["legionella_trigger_reason"] = "manual"
                st["legionella_started_utc"] = now_iso
                st["legionella_max_temp_c"] = v_tel.get("dhw_storage_temp_c")
                st["legionella_last_rise_utc"] = now_iso
                st["legionella_last_attempt_date"] = now_loc.strftime("%Y-%m-%d")
                st["legionella_postponed_until_night_date"] = None
                st["legionella_scheduled_night_date"] = None
                st["legionella_last_error"] = None
                st["dhw_idle_since_utc"] = None
                st["last_action_utc"] = now_iso
                st["last_action_reason"] = f"🦠 Ciclo Antilegionella ({target_c}°C) avviato manualmente."
            record_api_usage(v_reads=v_reads, v_writes=v_writes, gh_runs=1 if is_gha else 0, event_label="cmd:legionella_trigger_now", state_dict=st)
            state_already_recorded = True
            save_state(st)
            success = ok_t2 and ok_otc
            messages.extend([msg_t2, msg_otc])

        elif command == "legionella_update_config":
            from scripts.autopilot import load_config, save_config, load_state, save_state
            cfg = load_config()
            cfg.update(clean_params)
            saved_cfg = save_config(cfg)
            st = load_state()
            nh = int(saved_cfg.get("legionella_night_hour") if saved_cfg.get("legionella_night_hour") is not None else 3)
            iv = int(saved_cfg.get("legionella_interval_days", 7))
            en_txt = "ATTIVA" if saved_cfg.get("legionella_enabled", True) else "DISATTIVA"
            st["last_action_reason"] = f"🦠 Antilegionella {en_txt} (ogni {iv} gg alle {nh:02d}:00)."
            save_state(st)
            success = True
            messages.append(st["last_action_reason"])

    except Exception as exc:
        logger.error("Errore esecuzione comando '%s': %s", command, exc)
        success = False
        messages.append(str(exc))

    if not state_already_recorded and any((v_reads, v_writes, b_reads, b_writes, cron_patches, is_gha)):
        try:
            from scripts.autopilot import record_api_usage
            record_api_usage(
                v_reads=v_reads,
                v_writes=v_writes,
                b_reads=b_reads,
                b_writes=b_writes,
                cron_patches=cron_patches,
                gh_runs=1 if is_gha else 0,
                event_label=f"cmd:{command}",
            )
        except Exception as usage_err:
            logger.debug("Errore conteggio API comando: %s", usage_err)

    # Wait briefly for cloud state propagation, then refresh telemetry log
    sample_logged = False
    if success and command != "cronjob_test":
        try:
            time.sleep(2.0)
            sample_logged = bool(log_sample(run_autopilot=(command == "autopilot_activate_away")))
        except Exception as log_exc:
            logger.warning("Log post-comando fallito: %s", log_exc)

    receipt = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "command": command,
        "params": clean_params,
        "success": bool(success),
        "message": " | ".join(m for m in messages if m) or ("Comando eseguito" if success else "Errore comando"),
        "sample_logged": sample_logged,
        "api_calls": {
            "v_reads": v_reads,
            "v_writes": v_writes,
            "b_reads": b_reads,
            "b_writes": b_writes,
            "cron_patches": cron_patches,
        },
    }
    if write_receipt_file:
        _write_receipt(receipt)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Vitocal Remote Cloud Command Executor")
    parser.add_argument("--command", default=os.environ.get("CMD_ACTION", ""), help="Command name")
    parser.add_argument("--params", default=os.environ.get("CMD_PAYLOAD_JSON", "{}"), help="JSON params string")
    parser.add_argument("--dry-run", action="store_true", help="Validate only without calling cloud APIs")
    args = parser.parse_args()

    if not args.command:
        logger.error("Nessun comando specificato (--command o CMD_ACTION).")
        return 1

    try:
        params = json.loads(args.params or "{}")
    except json.JSONDecodeError as je:
        receipt = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "command": args.command,
            "params": {},
            "success": False,
            "message": f"Payload JSON non valido: {je}",
            "sample_logged": False,
        }
        if not args.dry_run:
            _write_receipt(receipt)
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
        return 1

    receipt = execute_command(args.command, params, dry_run=args.dry_run)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0 if receipt["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
