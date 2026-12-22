"""
Cloud Telemetry Logger for Vitocal 111-S & BTicino Smarther.
Designed to run in headless environments (e.g., GitHub Actions cron jobs or VPS)
without any GUI dependencies. Fetches a single sample from Viessmann ViCare
and Netatmo Connect APIs and appends it to data/cloud_telemetry.jsonl.
"""
import os
import sys
import json
import gzip
import logging
from pathlib import Path
from datetime import datetime, timezone

# Ensure project root is in sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import Config
from api.viessmann import ViessmannConnector
from api.bticino import BTicinoConnector
from models.telemetry import TelemetrySample

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("cloud_logger")


def _parse_ts_utc(ts_str: str | None) -> datetime | None:
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(str(ts_str))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _is_frozen_viessmann_snapshot(v_data: dict, prev_recs: list[dict], now_utc: datetime) -> bool:
    """
    Detects when ViCare/gateway keeps returning an identical active snapshot (freezing during
    an active run or defrost) instead of throwing an HTTP error.
    """
    if not v_data or len(prev_recs) < 3:
        return False
    comp_on = (v_data.get("compressor_active") == 1) or ((v_data.get("compressor_modulation_percent") or 0) > 0)
    phase = str(v_data.get("compressor_phase") or "").lower()
    if not (comp_on or phase in ("heating", "defrost")):
        return False

    sig_now = (
        v_data.get("supply_temp_c"),
        v_data.get("return_temp_c"),
        v_data.get("buffer_temp_c"),
        v_data.get("compressor_hours"),
        v_data.get("hot_gas_temp_c"),
        v_data.get("compressor_modulation_percent"),
    )
    tail = prev_recs[-3:]
    first_dt = _parse_ts_utc(tail[0].get("timestamp_utc"))
    if first_dt is None or ((now_utc - first_dt).total_seconds() / 60.0) < 3.0:
        return False
    for rec in tail:
        sig_prev = (
            rec.get("pdc_supply_temp_c"),
            rec.get("pdc_return_temp_c"),
            rec.get("buffer_temp_c"),
            rec.get("compressor_hours"),
            rec.get("hot_gas_temp_c"),
            rec.get("compressor_modulation_percent"),
        )
        if sig_prev != sig_now:
            return False
    return True


def log_sample(run_autopilot: bool = True) -> bool:
    logger.info("Avvio campionamento telemetria cloud (Vitocal 111-S & BTicino)...")

    # Validate configurations
    ok_v, msg_v = Config.validate_viessmann()
    if not ok_v:
        logger.error("Configurazione Viessmann non valida: %s", msg_v)
        return False

    ok_b, msg_b = Config.validate_netatmo()
    if not ok_b:
        logger.warning("Configurazione Netatmo / BTicino: %s", msg_b)

    # 1. Fetch Viessmann telemetry
    v_data = {}
    v_exc = False
    try:
        v_conn = ViessmannConnector()
        v_data = v_conn.get_telemetry() or {}
        logger.info(
            "Viessmann OK: OAT=%.1f °C, LWT=%.1f °C, Puffer=%.1f °C, Modulazione=%.0f%%",
            v_data.get("outside_temp_c", 0.0) or 0.0,
            v_data.get("supply_temp_c", 0.0) or 0.0,
            v_data.get("buffer_temp_c", 0.0) or 0.0,
            v_data.get("compressor_modulation_percent", 0.0) or 0.0,
        )
    except Exception as e:
        v_exc = True
        logger.error("Errore lettura Viessmann: %s", e)

    # 2. Fetch BTicino telemetry
    b_data = {}
    b_exc = False
    try:
        b_conn = BTicinoConnector()
        b_data = b_conn.get_status() or {}
        logger.info(
            "BTicino OK: Stanza=%s, T=%s °C, Setpoint=%s °C, Pompa Grundfos=%s",
            b_data.get("room_name", "Corridoio"),
            str(b_data.get("indoor_temp_c", "--")),
            str(b_data.get("setpoint_c", "--")),
            "ACCESA" if b_data.get("grundfos_pump_active") == 1 else "SPENTA",
        )
    except Exception as e:
        b_exc = True
        logger.error("Errore lettura BTicino: %s", e)

    # 2b. Load recent cloud records to detect frozen gateway snapshots & handle safe fallbacks
    # CRITICAL: NEVER clone active transient states (defrost / active compressor / sensors) across
    # a blackout! Mark unreachable samples explicitly via viessmann_ok / bticino_ok / stale_fallback.
    cloud_file = Config.DATA_DIR / "cloud_telemetry.jsonl"
    prev_lines: list[str] = []
    prev_recs: list[dict] = []
    if cloud_file.exists():
        try:
            with open(cloud_file, "r", encoding="utf-8") as f:
                prev_lines = [ln.strip() for ln in f if ln.strip()]
            for ln in prev_lines[-10:]:
                try:
                    prev_recs.append(json.loads(ln))
                except Exception:
                    pass
        except Exception:
            prev_lines = []

    now_utc = datetime.now(timezone.utc)
    bticino_unreachable = (
        b_exc
        or not b_data
        or b_data.get("indoor_temp_c") is None
        or b_data.get("device_reachable") is False
    )
    bticino_ok = not bticino_unreachable

    if bticino_unreachable and prev_recs:
        try:
            for prev_rec in reversed(prev_recs):
                if prev_rec.get("bticino_ok") is False:
                    continue
                if prev_rec.get("indoor_temp_bticino_c") is not None:
                    prev_dt = _parse_ts_utc(prev_rec.get("timestamp_utc"))
                    age_min = ((now_utc - prev_dt).total_seconds() / 60.0) if prev_dt else 999.0
                    # Preserve brief (<20m) Netatmo radio-sleep readings only; clear on longer blackouts
                    if age_min <= 20.0:
                        if b_data.get("indoor_temp_c") is None:
                            b_data["indoor_temp_c"] = prev_rec.get("indoor_temp_bticino_c")
                        if b_data.get("setpoint_c") is None:
                            b_data["setpoint_c"] = prev_rec.get("indoor_setpoint_bticino_c")
                        if b_data.get("humidity_percent") is None:
                            b_data["humidity_percent"] = prev_rec.get("humidity_percent")
                        if (b_data.get("grundfos_pump_active") is None or b_data.get("device_reachable") is False) and age_min <= 10.0:
                            b_data["grundfos_pump_active"] = prev_rec.get("grundfos_pump_active")
                        logger.info(
                            "BTicino offline da %.1fm: mantenuto fallback temporaneo (T=%.1f °C).",
                            age_min,
                            b_data["indoor_temp_c"],
                        )
                    else:
                        b_data = {}
                        logger.warning("BTicino offline da %.0f min (>20m): azzerato fallback per evitare falsi grafici.", age_min)
                    break
        except Exception as fb_err:
            logger.debug("Fallback cloud cache BTicino: %s", fb_err)

    viessmann_missing = (
        v_exc
        or not v_data
        or (v_data.get("supply_temp_c") is None and v_data.get("outside_temp_c") is None)
    )
    viessmann_frozen = (not viessmann_missing) and _is_frozen_viessmann_snapshot(v_data, prev_recs, now_utc)
    viessmann_ok = (not viessmann_missing) and (not viessmann_frozen)

    if not viessmann_ok:
        why_v = "gateway congelato" if viessmann_frozen else "API non raggiungibile"
        logger.warning(
            "Viessmann offline (%s): NON clono defrost/compressore/sonde dinamiche; marco viessmann_ok=False.",
            why_v,
        )
        static_curve = {}
        for prev_rec in reversed(prev_recs):
            if prev_rec.get("heating_curve_slope") is not None:
                static_curve = {
                    "heating_curve_slope": prev_rec.get("heating_curve_slope"),
                    "heating_curve_shift": prev_rec.get("heating_curve_shift"),
                    "active_mode": prev_rec.get("active_mode"),
                    "active_program": prev_rec.get("active_program"),
                    "normal_setpoint_c": prev_rec.get("normal_setpoint_c"),
                    "reduced_setpoint_c": prev_rec.get("reduced_setpoint_c"),
                    "dhw_setpoint_c": prev_rec.get("dhw_setpoint_c"),
                }
                break
        v_data = {
            **static_curve,
            "compressor_phase": "unreachable",
            "compressor_active": None,
            "compressor_modulation_percent": None,
            "supply_temp_c": None,
            "return_temp_c": None,
            "buffer_temp_c": None,
        }

    if not prev_lines and not viessmann_ok and not bticino_ok:
        logger.error("Nessun dato ottenuto da Viessmann o BTicino e nessuna storia locale. Interruzione.")
        return False

    stale_fallback = bool((not viessmann_ok) or (not bticino_ok))

    # 2c. Read active desired indoor target temperature from autopilot_config.json
    target_indoor_temp_c = None
    try:
        ap_cfg_file = Config.DATA_DIR / "autopilot_config.json"
        if ap_cfg_file.exists():
            with open(ap_cfg_file, "r", encoding="utf-8") as cf:
                ap_cfg = json.load(cf)
            if isinstance(ap_cfg, dict) and ap_cfg.get("enabled", True):
                ap_mode = str(ap_cfg.get("mode") or "away_antifrost")
                if ap_mode == "comfort_home" and ap_cfg.get("comfort_target_temp_c") is not None:
                    target_indoor_temp_c = round(float(ap_cfg["comfort_target_temp_c"]), 1)
                    try:
                        ap_st_file = Config.DATA_DIR / "autopilot_state.json"
                        if ap_st_file.exists():
                            with open(ap_st_file, "r", encoding="utf-8") as sf:
                                ap_st = json.load(sf)
                            sp = ap_st.get("comfort_smart_plan") if isinstance(ap_st, dict) else None
                            if (
                                isinstance(sp, dict)
                                and sp.get("regime") == "night_custom"
                                and sp.get("effective_target_c") is not None
                            ):
                                target_indoor_temp_c = round(float(sp["effective_target_c"]), 1)
                    except Exception:
                        pass
                elif ap_mode == "away_antifrost" and ap_cfg.get("t_min_c") is not None:
                    target_indoor_temp_c = round(float(ap_cfg["t_min_c"]), 1)
    except Exception:
        pass

    # 3. Assemble TelemetrySample
    comp_raw_known = viessmann_ok and (
        v_data.get("compressor_active") is not None
        or v_data.get("compressor_modulation_percent") is not None
    )
    comp_flag = (
        (1 if (v_data.get("compressor_active") or (v_data.get("compressor_modulation_percent", 0) or 0) > 0) else 0)
        if comp_raw_known
        else None
    )
    sample = TelemetrySample(
        external_temp_c=v_data.get("outside_temp_c"),
        indoor_temp_bticino_c=b_data.get("indoor_temp_c"),
        indoor_setpoint_bticino_c=b_data.get("setpoint_c"),
        grundfos_pump_active=b_data.get("grundfos_pump_active"),
        pdc_supply_temp_c=v_data.get("supply_temp_c"),
        pdc_return_temp_c=v_data.get("return_temp_c"),
        buffer_temp_c=v_data.get("buffer_temp_c"),
        dhw_storage_temp_c=v_data.get("dhw_storage_temp_c"),
        compressor_active=comp_flag,
        compressor_hours=v_data.get("compressor_hours"),
        compressor_starts=v_data.get("compressor_starts"),
        heating_curve_slope=v_data.get("heating_curve_slope"),
        heating_curve_shift=v_data.get("heating_curve_shift"),
        active_mode=v_data.get("active_mode"),
        active_program=v_data.get("active_program"),
        heating_elec_kwh_total=v_data.get("power_consumption_heating_today_kwh"),
        dhw_elec_kwh_total=v_data.get("power_consumption_dhw_today_kwh"),
        dhw_thermal_kwh_total=v_data.get("heat_production_dhw_today_kwh"),
        hot_gas_pressure_bar=v_data.get("hot_gas_pressure_bar"),
        hot_gas_temp_c=v_data.get("hot_gas_temp_c"),
        liquid_gas_temp_c=v_data.get("liquid_gas_temp_c"),
        suction_gas_temp_c=v_data.get("suction_gas_temp_c"),
        compressor_modulation_percent=v_data.get("compressor_modulation_percent"),
        primary_pump_rotation_percent=v_data.get("primary_pump_rotation_percent"),
        primary_supply_temp_c=v_data.get("primary_supply_temp_c"),
        cop_heating=v_data.get("cop_heating"),
        cop_dhw=v_data.get("cop_dhw"),
        cop_total=v_data.get("cop_total"),
        humidity_percent=b_data.get("humidity_percent"),
        target_supply_temp_c=v_data.get("target_supply_temp_c"),
        normal_setpoint_c=v_data.get("normal_setpoint_c"),
        reduced_setpoint_c=v_data.get("reduced_setpoint_c"),
        dhw_setpoint_c=v_data.get("dhw_setpoint_c"),
        compressor_phase=v_data.get("compressor_phase"),
        frost_protection_status=v_data.get("frost_protection_status"),
        heating_rod_level1_s=v_data.get("heating_rod_level1_s"),
        heating_rod_level2_s=v_data.get("heating_rod_level2_s"),
        error_counter_d6=v_data.get("error_counter_d6"),
        load_class_1_h=v_data.get("load_class_1_h"),
        load_class_2_h=v_data.get("load_class_2_h"),
        load_class_3_h=v_data.get("load_class_3_h"),
        load_class_4_h=v_data.get("load_class_4_h"),
        load_class_5_h=v_data.get("load_class_5_h"),
        viessmann_ok=viessmann_ok,
        bticino_ok=bticino_ok,
        stale_fallback=stale_fallback,
        dhw_charging_active=v_data.get("dhw_charging_active"),
        dhw_onetime_charge_active=v_data.get("dhw_onetime_charge_active"),
        dhw_temp2_setpoint_c=v_data.get("dhw_temp2_setpoint_c"),
        target_indoor_temp_c=target_indoor_temp_c,
        active_preset="cloud_github_actions",
    )

    # 4. Append to data/cloud_telemetry.jsonl
    cloud_file = Config.DATA_DIR / "cloud_telemetry.jsonl"
    cloud_file.parent.mkdir(parents=True, exist_ok=True)

    record_json = json.dumps(sample.model_dump(), ensure_ascii=False)
    with open(cloud_file, "a", encoding="utf-8") as f:
        f.write(record_json + "\n")

    logger.info("Campione registrato con successo in: %s", cloud_file)

    # 5. Rotate buffer if threshold exceeded (6-month sliding window)
    rotate_hot_buffer_if_needed(cloud_file)

    # 5b. Record API read consumption (Viessmann + BTicino + GitHub runner)
    try:
        from scripts.autopilot import record_api_usage
        is_gha = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
        record_api_usage(
            v_reads=2 if v_data else 0,
            b_reads=2 if b_data else 0,
            gh_runs=1 if is_gha else 0,
            event_label="telemetry_poll",
        )
    except Exception as usage_err:
        logger.debug("Errore aggiornamento contatore API: %s", usage_err)

    # 6. Evaluate Full-Auto Mountain Custody Autopilot tick (fail-safe wrapped)
    if run_autopilot:
        try:
            from scripts.autopilot import run_autopilot_tick
            run_autopilot_tick(
                sample.model_dump(),
                extra_diagnostics={"logbook_entries": v_data.get("logbook_entries")},
            )
        except Exception as ap_err:
            logger.error("Errore valutazione autopilota (telemetria comunque salvata): %s", ap_err)

    return True


# Retention policy for 5-minute telemetry:
# 12 samples/hour * 24 hours = 288 samples/day (~1.35 KB/sample raw, ~120 B/sample gzip).
# ~52 days (15,000 samples) keeps cloud_telemetry.jsonl ~18-20 MB raw (< 2 MB gzip for fast
# mobile PWA loading and low Git pack growth), while older data is archived monthly as .jsonl.gz.
MAX_HOT_SAMPLES = 15000  # Rolling window: ~52 days of 5-minute telemetry
ROTATION_THRESHOLD = 15600  # Hysteresis buffer (~2 extra days before triggering rotation batch)
MIN_BYTES_BEFORE_CHECK = 16_000_000  # Quick O(1) file size check to avoid line counting when small


def rotate_hot_buffer_if_needed(cloud_file: Path):
    """
    Ensures data/cloud_telemetry.jsonl remains a lightweight sliding buffer (last 30 days)
    for fast mobile PWA loading over 4G, while archiving older samples into monthly compressed
    files in data/archive/telemetry_YYYY-MM.jsonl.gz.
    """
    if not cloud_file.exists():
        return

    # O(1) Fast exit if file is significantly smaller than the threshold
    try:
        if cloud_file.stat().st_size < MIN_BYTES_BEFORE_CHECK:
            return
    except Exception:
        pass

    try:
        with open(cloud_file, "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]

        total_lines = len(lines)
        if total_lines < ROTATION_THRESHOLD:
            return

        num_to_archive = total_lines - MAX_HOT_SAMPLES
        lines_to_archive = lines[:num_to_archive]
        hot_lines = lines[num_to_archive:]

        # Group lines to archive by YYYY-MM
        archive_groups = {}
        for ln in lines_to_archive:
            ym = None
            try:
                rec = json.loads(ln)
                ts = rec.get("timestamp_utc", "")
                if len(ts) >= 7 and ts[4] == "-":
                    ym = ts[:7]
            except Exception:
                pass
            if not ym:
                ym = datetime.now(timezone.utc).strftime("%Y-%m")
            archive_groups.setdefault(ym, []).append(ln)

        # Write to compressed monthly archive
        archive_dir = cloud_file.parent / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)

        for ym, group_lines in archive_groups.items():
            archive_path = archive_dir / f"telemetry_{ym}.jsonl.gz"
            with gzip.open(archive_path, "at", encoding="utf-8") as gz:
                for item in group_lines:
                    gz.write(item + "\n")
            logger.info("Archiviati %d campioni storici in: %s", len(group_lines), archive_path.name)

        # Atomic replacement of cloud_file with hot_lines
        temp_file = cloud_file.with_suffix(".tmp")
        with open(temp_file, "w", encoding="utf-8") as f:
            for item in hot_lines:
                f.write(item + "\n")
        temp_file.replace(cloud_file)

        logger.info(
            "Rotazione completata: archiviati %d campioni, mantenuti %d campioni (~52 gg a 5 min) nel file live %s",
            num_to_archive,
            len(hot_lines),
            cloud_file.name,
        )
    except Exception as e:
        logger.error("Errore durante la rotazione automatica del buffer cloud: %s", e)


if __name__ == "__main__":
    success = log_sample()
    sys.exit(0 if success else 1)
