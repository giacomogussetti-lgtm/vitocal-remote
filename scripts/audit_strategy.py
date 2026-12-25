"""
Thermodynamic Strategy & Telemetry Audit Script for Vitocal 111-S & BTicino Smarther.
Fetches the latest cloud telemetry (GitHub raw with local fallback), inspects active
autopilot config/state, breaks down compressor & Grundfos cycles, defrosts, backup
electric heater runtime, indoor cooling derivatives, and prints objective tuning checks.

Usage:
    python scripts/audit_strategy.py [--hours 168] [--local-only]
"""
import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import Config
from api.viessmann import compute_wo1c_lwt
from storage.analytics import analyze_telemetry_period, mark_frozen_blackout_samples

CET = timezone(timedelta(hours=1))


WO1C_7204_43C_DT = datetime(2026, 12, 4, 16, 40, tzinfo=timezone.utc)
WO1C_7209_2K_DT = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)


def eval_wo1c_7209_sample(
    dt: datetime,
    s: dict[str, Any],
    prev_samples: list[tuple[datetime, dict[str, Any]]],
) -> dict[str, Any]:
    """
    Python mirror of PWA v46 official WO1C Manual (p. 51 / 247-248) OR(7209, 7204) formula:
      Stop occurs when EITHER:
        A) 7209 AND-gate: BUF > Target AND EWT > Target + 7209 (+0.0 K before 06/12 16:00 CET, +2.0 K after)
        B) 7204 hard ceiling: BUF >= 7204 (40.0 C before 04/12 17:40 CET, 43.0 C after)
    Returns {mode, tone, pct, margin_off_c, margin_buf, margin_ewt, margin_lwt}.
    """
    prog = str(s.get("active_program") or "standby").lower()
    phase = str(s.get("compressor_phase") or "off").lower()
    mod = float(s.get("compressor_modulation_percent") or 0.0)
    comp = (s.get("compressor_active") == 1) or (mod > 0.0)
    if s.get("viessmann_ok") is False or phase == "unreachable":
        return {"mode": "offline", "tone": "idle", "pct": 0, "margin_off_c": None, "margin_buf": None, "margin_ewt": None}
    if not comp and prog == "standby":
        return {"mode": "standby", "tone": "idle", "pct": 0, "margin_off_c": None, "margin_buf": None, "margin_ewt": None}
    if "defrost" in phase:
        return {"mode": "defrost", "tone": "defrost", "pct": 0, "margin_off_c": None, "margin_buf": None, "margin_ewt": None}
    if comp and is_dhw_sample(s):
        return {"mode": "dhw", "tone": "idle", "pct": 0, "margin_off_c": None, "margin_buf": None, "margin_ewt": None}
    if not comp and prog != "standby":
        return {"mode": "pause", "tone": "pause", "pct": 0, "margin_off_c": None, "margin_buf": None, "margin_ewt": None}

    buf = float(s["buffer_temp_c"]) if s.get("buffer_temp_c") is not None else None
    ewt = float(s["pdc_return_temp_c"]) if s.get("pdc_return_temp_c") is not None else None

    def _tgt_of(rec: dict[str, Any]) -> Optional[float]:
        if rec.get("target_supply_temp_c") is not None:
            return float(rec["target_supply_temp_c"])
        if rec.get("external_temp_c") is not None:
            p = str(rec.get("active_program") or "standby").lower()
            sp = rec.get("reduced_setpoint_c") if p == "reduced" else rec.get("normal_setpoint_c")
            if sp is not None:
                return compute_wo1c_lwt(
                    float(rec["external_temp_c"]),
                    float(sp),
                    float(rec.get("heating_curve_slope") or 0.6),
                    float(rec.get("heating_curve_shift") or 0.0),
                )
        return None

    tgt_inst = _tgt_of(s)
    prev_tgts = [t for _, ps in prev_samples[-3:] for t in [_tgt_of(ps)] if t is not None]
    tgt_eff = (0.75 * tgt_inst + 0.25 * (sum(prev_tgts) / len(prev_tgts))) if (tgt_inst is not None and prev_tgts) else tgt_inst

    if buf is None or tgt_eff is None:
        return {"mode": "heating", "tone": "safe", "pct": 25, "margin_off_c": None, "margin_buf": None, "margin_ewt": None}

    d_buf = None
    d_ewt = None
    for p_dt, p_s in reversed(prev_samples):
        dt_m = (dt - p_dt).total_seconds() / 60.0
        if 2.5 <= dt_m <= 12.0:
            if p_s.get("buffer_temp_c") is not None:
                d_buf = (buf - float(p_s["buffer_temp_c"])) / dt_m
            if ewt is not None and p_s.get("pdc_return_temp_c") is not None:
                d_ewt = (ewt - float(p_s["pdc_return_temp_c"])) / dt_m
            break
        if dt_m > 12.0:
            break

    dt_utc = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    hyst_7209_k = 2.0 if dt_utc >= WO1C_7209_2K_DT else 0.0
    max_buf_7204_c = 43.0 if dt_utc >= WO1C_7204_43C_DT else 40.0

    ceil_ewt = tgt_eff + hyst_7209_k
    rem_buf = tgt_eff - buf
    rem_ewt = (ceil_ewt - ewt) if ewt is not None else rem_buf
    margin_7209 = max(rem_buf, rem_ewt)
    margin_7204 = max_buf_7204_c - buf
    limiting_7204 = margin_7204 < margin_7209

    margin_off_c = round(max(0.0, min(margin_7209, margin_7204)), 1)
    s_7209 = max(0.05, min(1.0, (4.5 - margin_7209) / 4.5))
    s_7204 = max(0.05, min(1.0, (4.5 - margin_7204) / 4.5))
    sat = max(s_7209, s_7204)

    gov_rate = d_buf if limiting_7204 else (d_ewt if d_ewt is not None else d_buf)
    eta_min = None
    if gov_rate is not None and gov_rate > 0.04 and margin_off_c > 0:
        est = max(1, int(round(margin_off_c / gov_rate)))
        if est <= 30:
            eta_min = est

    if gov_rate is not None and gov_rate <= -0.03:
        sat = min(sat, 0.60)
    else:
        if margin_off_c <= 0.6 or (margin_off_c <= 1.6 and eta_min is not None and eta_min <= 5):
            sat = max(sat, 0.86)
        elif margin_off_c <= 1.5 or (margin_off_c <= 2.4 and eta_min is not None and eta_min <= 10):
            sat = max(sat, 0.66)
    pct = int(round(max(0.05, min(1.0, sat)) * 100))

    if margin_off_c <= 0.6 or (margin_off_c <= 1.6 and eta_min is not None and eta_min <= 5):
        tone = "danger"
    elif margin_off_c <= 1.5 or (margin_off_c <= 2.4 and eta_min is not None and eta_min <= 10):
        tone = "warn"
    else:
        tone = "safe"
    return {
        "mode": "heating",
        "tone": tone,
        "pct": pct,
        "margin_off_c": margin_off_c,
        "margin_buf": rem_buf,
        "margin_ewt": rem_ewt,
        "margin_lwt": margin_7204,
    }


def is_dhw_sample(rec: dict) -> bool:
    if rec.get("dhw_charging_active") is True:
        return True
    lw, ew, bf = rec.get("pdc_supply_temp_c"), rec.get("pdc_return_temp_c"), rec.get("buffer_temp_c")
    dw, dsp = rec.get("dhw_storage_temp_c"), rec.get("dhw_setpoint_c")
    if lw is not None and bf is not None and (float(lw) - float(bf)) >= 8.0 and float(lw) >= 42.0:
        return True
    if lw is not None and ew is not None and bf is not None and (float(bf) - float(lw)) >= 6.0 and (float(lw) - float(ew)) >= 2.0:
        if dw is not None and dsp is not None and (float(dsp) - float(dw)) >= 3.0:
            return True
    return False


def detect_oil_recovery_events(
    window: list[tuple[datetime, dict]],
    blackout_flags: list[bool],
    def_idx_all: set[int],
) -> list[tuple[datetime, str, dict]]:
    oil_recovery_events: list[tuple[datetime, str, dict]] = []
    for wi, (dt, s) in enumerate(window):
        if blackout_flags[wi] or wi in def_idx_all or is_dhw_sample(s):
            continue
        phase_cur = str(s.get("compressor_phase") or "").lower()
        mod_cur = float(s.get("compressor_modulation_percent") or 0)
        if phase_cur != "heating" and not (
            phase_cur == "pause" and (s.get("compressor_active") == 1 or mod_cur >= 62.0)
        ):
            continue
        abort_near = False
        for pi in range(wi - 1, -1, -1):
            p_dt, p_s = window[pi]
            if (dt - p_dt).total_seconds() > 960.0:
                break
            if (
                pi in def_idx_all
                or blackout_flags[pi]
                or p_s.get("viessmann_ok") is False
                or is_dhw_sample(p_s)
                or str(p_s.get("compressor_phase") or "").lower() in ("off", "pause", "preparing", "standby")
            ):
                abort_near = True
                break
        if abort_near:
            continue
        prev_pair = None
        for pi in range(wi - 1, -1, -1):
            if blackout_flags[pi]:
                continue
            p_dt, p_s = window[pi]
            age_s = (dt - p_dt).total_seconds()
            if age_s <= 0:
                continue
            if age_s > 630.0:
                break
            if str(p_s.get("compressor_phase") or "").lower() == "heating" and not is_dhw_sample(p_s):
                prev_pair = (p_dt, p_s)
            break
        if not prev_pair:
            continue
        _, ps = prev_pair
        if any(ni in def_idx_all for ni in range(wi + 1, min(len(window), wi + 3)) if (window[ni][0] - dt).total_seconds() <= 660.0):
            continue
        # Collect up to 2 valid subsequent heating polls within 13 min (real oil recovery can span 2x 5-min polls: 30->74->75->30%)
        nxt_mods: list[float] = []
        for ni in range(wi + 1, len(window)):
            if blackout_flags[ni]:
                continue
            if (window[ni][0] - dt).total_seconds() > 780.0:
                break
            n_ph = str(window[ni][1].get("compressor_phase") or "").lower()
            if n_ph == "heating":
                nxt_mods.append(float(window[ni][1].get("compressor_modulation_percent") or 0))
                if len(nxt_mods) >= 2:
                    break
            elif n_ph in ("off", "pause", "standby"):
                nxt_mods.append(0.0)
                break
        mod_o = float(s.get("compressor_modulation_percent") or 0)
        pmod_o = float(ps.get("compressor_modulation_percent") or 0)
        lwt_o, plwt_o = s.get("pdc_supply_temp_c"), ps.get("pdc_supply_temp_c")
        buf_o, pbuf_o = s.get("buffer_temp_c"), ps.get("buffer_temp_c")
        thg_o, pthg_o = s.get("hot_gas_temp_c"), ps.get("hot_gas_temp_c")
        phg_o, pphg_o = s.get("hot_gas_pressure_bar"), ps.get("hot_gas_pressure_bar")
        oil_kind = None
        is_mod_jump = (
            (pmod_o <= 60 and mod_o >= 68 and (mod_o - pmod_o) >= 15)
            or (pmod_o <= 50 and mod_o >= 62 and (mod_o - pmod_o) >= 18)
        )
        drops_soon = (not nxt_mods) or any(nm <= mod_o - 12 for nm in nxt_mods)
        if is_mod_jump and drops_soon:
            if lwt_o is not None and plwt_o is not None and (float(lwt_o) - float(plwt_o)) >= 0.8 and buf_o is not None and pbuf_o is not None and (float(buf_o) - float(pbuf_o)) >= -0.2:
                if (thg_o is not None and pthg_o is not None and (float(thg_o) - float(pthg_o)) >= 4.0) or (phg_o is not None and pphg_o is not None and (float(phg_o) - float(pphg_o)) >= 0.7):
                    oil_kind = "OIL_CUTOFF" if phase_cur == "pause" else "OIL_PEAK"
        if not oil_kind and pmod_o <= 58 and mod_o <= 58 and thg_o is not None and pthg_o is not None and (float(thg_o) - float(pthg_o)) >= 8.0:
            if buf_o is not None and pbuf_o is not None and (float(buf_o) - float(pbuf_o)) >= 0.5 and lwt_o is not None and plwt_o is not None and (float(lwt_o) - float(plwt_o)) >= 0.5:
                oil_kind = "OIL_WAKE"
        if oil_kind:
            # Deduplicate multi-poll oil recovery plateaus within 15 minutes
            if oil_recovery_events and (dt - oil_recovery_events[-1][0]).total_seconds() <= 900.0:
                continue
            oil_recovery_events.append((dt, oil_kind, s))
    return oil_recovery_events


def _parse_ts(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def load_telemetry(local_only: bool = False) -> tuple[list[dict[str, Any]], str]:
    local_file = Config.DATA_DIR / "cloud_telemetry.jsonl"
    if not local_only:
        try:
            url = f"https://raw.githubusercontent.com/{Config.GITHUB_REPO}/main/data/cloud_telemetry.jsonl?t={int(time.time())}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                lines = [ln.strip() for ln in r.read().decode("utf-8").splitlines() if ln.strip()]
            return [json.loads(ln) for ln in lines], "GitHub Cloud (live)"
        except Exception as e:
            print(f"[!] Fallback su file locale (GitHub fetch non riuscito: {e})")

    if local_file.exists():
        lines = [ln.strip() for ln in local_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        return [json.loads(ln) for ln in lines], "Locale (data/cloud_telemetry.jsonl)"
    return [], "Nessuna sorgente"


def load_json_safe(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def load_json_cloud_or_local(filename: str, local_only: bool = False) -> dict[str, Any]:
    if not local_only:
        try:
            url = f"https://raw.githubusercontent.com/{Config.GITHUB_REPO}/main/data/{filename}?t={int(time.time())}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return load_json_safe(Config.DATA_DIR / filename)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Audit Strategia & Telemetria Vitocal")
    parser.add_argument("--hours", type=float, default=168.0, help="Ore da analizzare (default 168 = 7gg)")
    parser.add_argument("--local-only", action="store_true", help="Leggi solo file locale senza scaricare da GitHub")
    args = parser.parse_args()

    samples, src = load_telemetry(local_only=args.local_only)
    if not samples:
        print("[!] Nessun campione trovato.")
        return 1

    # Sort chronologically and filter timeframe
    with_dt = []
    for s in samples:
        dt = _parse_ts(s.get("timestamp_utc"))
        if dt:
            with_dt.append((dt, s))
    with_dt.sort(key=lambda x: x[0])

    latest_dt = with_dt[-1][0]
    cutoff = latest_dt - timedelta(hours=args.hours)
    window = [(dt, s) for dt, s in with_dt if dt >= cutoff]
    if not window:
        window = with_dt

    t_start = window[0][0].astimezone(CET)
    t_end = window[-1][0].astimezone(CET)
    span_h = max(0.01, (window[-1][0] - window[0][0]).total_seconds() / 3600.0)

    cfg = load_json_cloud_or_local("autopilot_config.json", local_only=args.local_only)
    st = load_json_cloud_or_local("autopilot_state.json", local_only=args.local_only)

    print("=" * 78)
    print("  VITOCAL REMOTE - THERMODYNAMIC STRATEGY AUDIT")
    print("=" * 78)
    print(f"Sorgente Dati   : {src} ({len(window)} campioni)")
    print(f"Finestra        : {t_start.strftime('%d/%m %H:%M')} -> {t_end.strftime('%d/%m %H:%M')} ({span_h:.1f} h)")
    print(
        f"Autopilota      : enabled={cfg.get('enabled')} | state={st.get('state')} "
        f"| T_min={cfg.get('t_min_c')}°C | T_max={cfg.get('t_max_c')}°C | Emergenza={cfg.get('t_emergency_c')}°C "
        f"| SoftStart={cfg.get('soft_start_enabled', False)} | DefrostGuard={cfg.get('defrost_guard_enabled', False)} | SoftTune={cfg.get('soft_curve_tuning_enabled', False)}"
    )
    ci = cfg.get("cron_idle_minutes", cfg.get("cron_idle_min", 15))
    ca = cfg.get("cron_armed_minutes", cfg.get("cron_armed_min", 5))
    cact = cfg.get("cron_active_minutes", cfg.get("cron_active_min", 1))
    print(
        f"Cron / Target   : cron_attivo={st.get('current_cron_interval_min', '--')}m "
        f"(idle={ci}m / armed={ca}m / active={cact}m) "
        f"| TargetLWT={st.get('calculated_target_lwt_c', '--')}°C (min={cfg.get('min_target_lwt_c', 22.5)} / max={cfg.get('max_target_lwt_c', 26.5)} / ΔT={cfg.get('target_lwt_delta_k', 15.5)}K) "
        f"| PdC_SP={st.get('calculated_pdc_setpoint_c', '--')}°C | d6_err={st.get('error_counter_d6', 0)}"
    )
    print(f"Ultimo motivo   : {st.get('last_action_reason', '--')}")

    # Indoor, outdoor, buffer summaries
    t_ins = [s["indoor_temp_bticino_c"] for _, s in window if s.get("indoor_temp_bticino_c") is not None]
    oats = [s["external_temp_c"] for _, s in window if s.get("external_temp_c") is not None]
    bufs = [s["buffer_temp_c"] for _, s in window if s.get("buffer_temp_c") is not None]
    starts = [s["compressor_starts"] for _, s in window if s.get("compressor_starts") is not None]
    hours = [s["compressor_hours"] for _, s in window if s.get("compressor_hours") is not None]
    r1s = [s["heating_rod_level1_s"] for _, s in window if s.get("heating_rod_level1_s") is not None]
    r2s = [s["heating_rod_level2_s"] for _, s in window if s.get("heating_rod_level2_s") is not None]

    print("\n--- BILANCIO TERMICO & HARDWARE ---")
    if t_ins:
        print(f"T Interna Casa  : min={min(t_ins):.1f}°C | max={max(t_ins):.1f}°C | attuale={t_ins[-1]:.1f}°C")
    if oats:
        print(f"T Esterna OAT   : min={min(oats):.1f}°C | max={max(oats):.1f}°C | media={sum(oats)/len(oats):.1f}°C | attuale={oats[-1]:.1f}°C")
    if bufs:
        print(f"Puffer 150L     : min={min(bufs):.1f}°C | max={max(bufs):.1f}°C | attuale={bufs[-1]:.1f}°C")
    if len(starts) >= 2 and len(hours) >= 2:
        d_starts = starts[-1] - starts[0]
        d_hours = hours[-1] - hours[0]
        avg_dur = (d_hours * 60.0 / d_starts) if d_starts > 0 else 0.0
        print(f"Avvii / Ore PdC : +{d_starts} avvii | +{d_hours:.2f} h marcia | durata media hardware={avg_dur:.1f} min/avvio")
    if len(r1s) >= 2 or len(r2s) >= 2:
        dr1 = (r1s[-1] - r1s[0]) if len(r1s) >= 2 else 0
        dr2 = (r2s[-1] - r2s[0]) if len(r2s) >= 2 else 0
        cur_r1 = r1s[-1] if r1s else 0
        cur_r2 = r2s[-1] if r2s else 0
        today_cet = latest_dt.astimezone(CET).date()
        today_r1 = [s["heating_rod_level1_s"] for dt, s in with_dt if dt.astimezone(CET).date() == today_cet and s.get("heating_rod_level1_s") is not None]
        today_r2 = [s["heating_rod_level2_s"] for dt, s in with_dt if dt.astimezone(CET).date() == today_cet and s.get("heating_rod_level2_s") is not None]
        d_today_r1 = (today_r1[-1] - today_r1[0]) if len(today_r1) >= 2 else 0
        d_today_r2 = (today_r2[-1] - today_r2[0]) if len(today_r2) >= 2 else 0
        rod_on_cnt = sum(1 for _, s in window if s.get("heating_rod_active") == 1)
        last_rod_state = "ON" if window[-1][1].get("heating_rod_active") == 1 else "OFF"
        print(
            f"Resistenza El.  : stato={last_rod_state} (campioni ON={rod_on_cnt}) | "
            f"finestra S1 +{dr1}s, S2 +{dr2}s | oggi S1 +{d_today_r1}s, S2 +{d_today_r2}s | "
            f"vita S1={cur_r1/3600.0:.1f}h ({cur_r1}s), S2={cur_r2/3600.0:.1f}h ({cur_r2}s)"
        )
    else:
        dr1 = 0
        dr2 = 0
        rod_on_cnt = 0
        print("Resistenza El.  : Contatori non ancora storicizzati nei campioni precedenti.")

    # Defrost episodes (distinct, excluding blackout clones) & BPHE thermal safety margin
    blackout_flags = mark_frozen_blackout_samples(window)
    blackout_spans = []
    cur_bo = []
    for wi, flag in enumerate(blackout_flags):
        if flag:
            cur_bo.append(window[wi][0])
        elif cur_bo:
            blackout_spans.append((cur_bo[0], cur_bo[-1], len(cur_bo)))
            cur_bo = []
    if cur_bo:
        blackout_spans.append((cur_bo[0], cur_bo[-1], len(cur_bo)))

    defrost_samples = [
        window[wi] for wi, (dt, s) in enumerate(window)
        if not blackout_flags[wi] and "defrost" in str(s.get("compressor_phase") or "").lower()
    ]
    defrost_episodes = []
    cur_def = []
    for dt, s in defrost_samples:
        if cur_def and (dt - cur_def[-1][0]).total_seconds() > 600:
            defrost_episodes.append(cur_def)
            cur_def = [(dt, s)]
        else:
            cur_def.append((dt, s))
    if cur_def:
        defrost_episodes.append(cur_def)

    def _is_dhw_run(rec: dict) -> bool:
        return is_dhw_sample(rec)

    hidden_defrost_samples = []
    hidden_defrost_idx_set = set()
    for wi, (dt, s) in enumerate(window):
        if blackout_flags[wi] or "defrost" in str(s.get("compressor_phase") or "").lower():
            continue
        mod_h = float(s.get("compressor_modulation_percent") or 0)
        is_run = (s.get("compressor_active") == 1) or (mod_h > 0)
        if not is_run:
            continue
        is_dhw_cur = _is_dhw_run(s)
        lwt_h, ewt_h = s.get("pdc_supply_temp_c"), s.get("pdc_return_temp_c")
        tsuc_h, oat_h = s.get("suction_gas_temp_c"), s.get("external_temp_c")
        buf_h, phg_h = s.get("buffer_temp_c"), s.get("hot_gas_pressure_bar")
        is_hid = (
            (mod_h > 0 and not is_dhw_cur and lwt_h is not None and ewt_h is not None and float(lwt_h) < 45.0 and (float(lwt_h) - float(ewt_h)) <= 0.5)
            or (mod_h > 0 and is_dhw_cur and lwt_h is not None and ewt_h is not None and float(lwt_h) < 45.0 and (float(lwt_h) - float(ewt_h)) <= 0.0)
            or (tsuc_h is not None and oat_h is not None and (float(tsuc_h) - float(oat_h)) >= 8.0)
            or (tsuc_h is not None and not is_dhw_cur and float(tsuc_h) >= 18.0)
            or (phg_h is not None and float(phg_h) <= 12.0 and lwt_h is not None and float(lwt_h) >= 18.0)
        )
        if not is_hid and wi > 0:
            for pi in range(wi - 1, -1, -1):
                if blackout_flags[pi]:
                    continue
                p_dt, p_s = window[pi]
                age_s = (dt - p_dt).total_seconds()
                if age_s <= 0:
                    continue
                if age_s > 630.0:
                    break
                if str(p_s.get("compressor_phase") or "").lower() == "heating":
                    is_dhw_prev = _is_dhw_run(p_s)
                    p_lwt = p_s.get("pdc_supply_temp_c")
                    p_ewt = p_s.get("pdc_return_temp_c")
                    p_buf = p_s.get("buffer_temp_c")
                    p_tsuc = p_s.get("suction_gas_temp_c")
                    if is_dhw_cur and is_dhw_prev and lwt_h is not None and buf_h is not None and (float(lwt_h) - float(buf_h)) >= 6.0:
                        if None not in (p_lwt, p_ewt, ewt_h, p_tsuc, tsuc_h):
                            dlwt = float(p_lwt) - float(lwt_h)
                            dewt = float(p_ewt) - float(ewt_h)
                            dtsuc = float(tsuc_h) - float(p_tsuc)
                            if 4.0 <= dlwt <= 14.0 and dewt >= 3.0 and dtsuc >= 5.0:
                                is_hid = True
                        break
                    if is_dhw_cur or is_dhw_prev:
                        break
                    if lwt_h is not None and p_lwt is not None and (float(p_lwt) - float(lwt_h)) >= 3.0:
                        is_hid = True
                    elif buf_h is not None and p_buf is not None and tsuc_h is not None and p_tsuc is not None:
                        dbuf = float(p_buf) - float(buf_h)
                        dtsuc = float(tsuc_h) - float(p_tsuc)
                        dlwt = (float(p_lwt) - float(lwt_h)) if (p_lwt is not None and lwt_h is not None) else 0.0
                        if (dbuf >= 1.2 and dtsuc >= 4.0) or (dbuf >= 1.5 and dtsuc >= 2.5 and (dlwt >= 0.8 or mod_h >= 70.0)):
                            is_hid = True
                    break
        if is_hid:
            hidden_defrost_idx_set.add(wi)
            # Skip if already within 600s of an explicit defrost episode sample
            near_exp = any(abs((dt - d_dt).total_seconds()) <= 600 for d_dt, _ in defrost_samples)
            if not near_exp:
                hidden_defrost_samples.append((dt, s))
    hidden_defrost_episodes = []
    cur_hid = []
    for dt, s in hidden_defrost_samples:
        if cur_hid and (dt - cur_hid[-1][0]).total_seconds() > 600:
            hidden_defrost_episodes.append(cur_hid)
            cur_hid = [(dt, s)]
        else:
            cur_hid.append((dt, s))
    if cur_hid:
        hidden_defrost_episodes.append(cur_hid)

    # Oil-recovery pulse detection (OIL_PEAK + OIL_WAKE, zero overlap with defrosts/DHW)
    def_idx_all = {
        wi for wi, (_, s) in enumerate(window)
        if not blackout_flags[wi] and "defrost" in str(s.get("compressor_phase") or "").lower()
    } | hidden_defrost_idx_set
    oil_recovery_events = detect_oil_recovery_events(window, blackout_flags, def_idx_all)

    def_lwt_mins = [s["pdc_supply_temp_c"] for _, s in defrost_samples if s.get("pdc_supply_temp_c") is not None]
    def_buf_mins = [s["buffer_temp_c"] for _, s in defrost_samples if s.get("buffer_temp_c") is not None]
    def_lwt_min = min(def_lwt_mins) if def_lwt_mins else None
    def_buf_min = min(def_buf_mins) if def_buf_mins else None
    frost_samples = [
        window[wi] for wi, (dt, s) in enumerate(window)
        if not blackout_flags[wi] and str(s.get("frost_protection_status") or "").lower() == "on"
    ]
    bphe_str = (
        f" | BPHE min in defrost: LWT_min={def_lwt_min:.1f}°C, Buf_min={def_buf_min:.1f}°C"
        if (def_lwt_min is not None and def_buf_min is not None)
        else ""
    )
    hid_str = f" (+{len(hidden_defrost_episodes)} nascosti tra poll)" if hidden_defrost_episodes else ""
    oil_desc = ", ".join(dt_o.astimezone(CET).strftime("%d/%m %H:%M") for dt_o, _, _ in oil_recovery_events) if oil_recovery_events else "nessuno"
    print(f"Defrost / Frost : {len(defrost_episodes)} episodi distinti{hid_str} ({len(defrost_samples)} campioni){bphe_str} | antigelo HW={len(frost_samples)}")
    print(f"Recupero Olio   : {len(oil_recovery_events)} episodi ({oil_desc})")
    if blackout_spans:
        bo_desc = ", ".join(
            f"{b0.astimezone(CET).strftime('%d/%m %H:%M')}->{b1.astimezone(CET).strftime('%H:%M')} ({max(1, int((b1 - b0).total_seconds() // 60))}m, {cnt} samp)"
            for b0, b1, cnt in blackout_spans
        )
        print(f"Blackout / Stale: {len(blackout_spans)} episodi esclusi da energia/defrost: {bo_desc}")

    # Modes & programs seen
    modes = sorted({str(s.get("active_mode")) for _, s in window if s.get("active_mode")})
    progs = sorted({str(s.get("active_program")) for _, s in window if s.get("active_program")})
    print(f"Modi / Programmi: modes={modes} | programs={progs}")

    # Calibrated energy consumption summary via storage.analytics
    try:
        an = analyze_telemetry_period([s for _, s in window], hours_requested=args.hours)
        co = an.get("consumption", {})
        rod_e = float(co.get("rod_elec_kwh") or 0.0)
        comp_e = float(co.get("comp_elec_kwh") or co.get("total_elec_kwh") or 0.0)
        th_tot = float(co.get("total_thermal_net_kwh") or 0.0)
        if rod_e > 0.1:
            comp_th = max(0.0, th_tot - rod_e)
            comp_cop = (comp_th / comp_e) if comp_e > 0.2 else 0.0
            print(
                f"Consumi Stimati : {co.get('total_elec_kwh', 0):.2f} kWh_e (~{co.get('estimated_cost_eur', 0):.2f} EUR) "
                f"[Comp={comp_e:.2f} + Resistenza={rod_e:.2f} kWh_e] | Resa netta={th_tot:.1f} kWh_t | COP={co.get('avg_cop', '--')} (solo Comp={comp_cop:.2f})"
            )
        else:
            print(
                f"Consumi Stimati : {co.get('total_elec_kwh', 0):.2f} kWh_e (~{co.get('estimated_cost_eur', 0):.2f} EUR) "
                f"| Resa netta={th_tot:.1f} kWh_t | COP netto={co.get('avg_cop', '--')}"
            )
    except Exception as e:
        print(f"[!] Errore analytics: {e}")

    # Cycle breakdown (filtering out single empty polls & blackout clones)
    cycles = []
    cur_cycle = []
    for wi, (dt, s) in enumerate(window):
        if blackout_flags[wi]:
            continue
        v_empty = (
            s.get("pdc_supply_temp_c") is None
            and s.get("buffer_temp_c") is None
            and s.get("compressor_modulation_percent") is None
        )
        if v_empty and cur_cycle:
            continue
        is_on = (s.get("compressor_active") == 1) or ((s.get("compressor_modulation_percent") or 0) > 0)
        if is_on:
            cur_cycle.append((dt, s))
        else:
            if cur_cycle:
                cycles.append(cur_cycle)
                cur_cycle = []
    if cur_cycle:
        cycles.append(cur_cycle)

    # Precompute 7209 saturation gauge across window for cycle & global audit
    gauge_by_ts: dict[datetime, dict[str, Any]] = {}
    for w_i, (dt_w, s_w) in enumerate(window):
        prev_slice = [window[k] for k in range(max(0, w_i - 25), w_i) if not blackout_flags[k]]
        gauge_by_ts[dt_w] = eval_wo1c_7209_sample(dt_w, s_w, prev_slice) if not blackout_flags[w_i] else {"mode": "offline", "tone": "idle", "pct": 0}

    print(f"\n--- DETTAGLIO CICLI COMPRESSORE ({len(cycles)} rilevati) ---")
    short_with_gf = 0
    short_no_gf = 0
    low_dt_prim_cycles = 0
    high_dt_sup_buf_cycles = 0
    near_miss_7209_cycles = 0
    cycle_7209_summaries = []
    for idx, cyc in enumerate(cycles, 1):
        c_start = cyc[0][0].astimezone(CET)
        c_end = cyc[-1][0].astimezone(CET)
        dur_min = max(1.0, (cyc[-1][0] - cyc[0][0]).total_seconds() / 60.0 + 1.0)
        mods = [s.get("compressor_modulation_percent") for _, s in cyc if (s.get("compressor_modulation_percent") or 0) > 0]
        sups = [s.get("pdc_supply_temp_c") for _, s in cyc if s.get("pdc_supply_temp_c") is not None]
        bufs_c = [s.get("buffer_temp_c") for _, s in cyc if s.get("buffer_temp_c") is not None]
        tins_c = [s.get("indoor_temp_bticino_c") for _, s in cyc if s.get("indoor_temp_bticino_c") is not None]
        p1s = [s.get("primary_pump_rotation_percent") for _, s in cyc if s.get("primary_pump_rotation_percent") is not None]
        dt_prim = [
            float(s["pdc_supply_temp_c"]) - float(s["pdc_return_temp_c"])
            for _, s in cyc
            if s.get("pdc_supply_temp_c") is not None and s.get("pdc_return_temp_c") is not None
        ]
        dt_sup_buf = [
            float(s["pdc_supply_temp_c"]) - float(s["buffer_temp_c"])
            for _, s in cyc
            if s.get("pdc_supply_temp_c") is not None and s.get("buffer_temp_c") is not None
        ]
        gf_cnt = sum(1 for _, s in cyc if s.get("grundfos_pump_active") == 1)
        gf_pct = 100.0 * gf_cnt / len(cyc)
        min_mod = min(mods) if mods else 0.0
        avg_mod = sum(mods) / len(mods) if mods else 0.0
        max_mod = max(mods) if mods else 0.0
        max_sup = max(sups) if sups else 0.0
        max_buf = max(bufs_c) if bufs_c else 0.0
        avg_p1 = sum(p1s) / len(p1s) if p1s else None
        avg_dt_p = sum(dt_prim) / len(dt_prim) if dt_prim else None
        avg_dt_sb = sum(dt_sup_buf) / len(dt_sup_buf) if dt_sup_buf else None
        tin_str = f"Casa={tins_c[0]:.1f}->{tins_c[-1]:.1f}°C ({tins_c[-1]-tins_c[0]:+.1f}K)" if len(tins_c) >= 2 else "Casa=--"
        if dur_min < 35:
            if gf_pct >= 50:
                short_with_gf += 1
            else:
                short_no_gf += 1
        if avg_dt_p is not None and dur_min >= 15 and avg_dt_p < 2.8:
            low_dt_prim_cycles += 1
        if avg_dt_sb is not None and dur_min >= 15 and gf_pct >= 50 and avg_dt_sb > 2.5:
            high_dt_sup_buf_cycles += 1
        # 7209 saturation summary on this cycle (evaluate tail to separate 7209 vs 40C hardware ceiling cutouts)
        g_cyc = [gauge_by_ts[dt_c] for dt_c, _ in cyc if gauge_by_ts.get(dt_c, {}).get("mode") == "heating"]
        tail_g = g_cyc[-3:]
        max_sat = max((g["pct"] for g in g_cyc), default=0)
        tail_max_sat = max((g["pct"] for g in tail_g), default=0)
        tail_buf_max = max((float(s["buffer_temp_c"]) for _, s in cyc[-3:] if s.get("buffer_temp_c") is not None), default=0.0)
        tail_lwt_max = max((float(s["pdc_supply_temp_c"]) for _, s in cyc[-3:] if s.get("pdc_supply_temp_c") is not None), default=0.0)
        min_mb = min((g["margin_buf"] for g in g_cyc if g["margin_buf"] is not None), default=None)
        min_me = min((g["margin_ewt"] for g in g_cyc if g["margin_ewt"] is not None), default=None)
        red_cnt = sum(1 for g in g_cyc if g["tone"] == "danger")
        ended_in_active_sched = str(cyc[-1][1].get("active_program") or "standby").lower() != "standby" and (
            idx < len(cycles) and (cycles[idx][0][0] - cyc[-1][0]).total_seconds() < 14400
        )
        cutoff_7209 = ended_in_active_sched and tail_max_sat >= 85
        cutoff_max_lwt = ended_in_active_sched and (not cutoff_7209) and (tail_buf_max >= 39.6 or tail_lwt_max >= 41.0)
        if max_sat >= 82 and not cutoff_7209:
            near_miss_7209_cycles += 1
        sat_icon = "🔴" if max_sat >= 85 else ("🟡" if max_sat >= 64 else "🟢")
        cycle_7209_summaries.append({
            "idx": idx,
            "start": c_start.strftime("%d/%m %H:%M"),
            "max_sat": max_sat,
            "red_samples": red_cnt,
            "min_mb": min_mb,
            "min_me": min_me,
            "cutoff_7209": cutoff_7209,
            "cutoff_max_lwt": cutoff_max_lwt,
        })
        p1_str = f"VentODU={avg_p1:3.0f}%" if avg_p1 is not None else "VentODU=--"
        dtp_str = f"ΔTp={avg_dt_p:4.1f}K" if avg_dt_p is not None else "ΔTp=--"
        print(
            f"  #{idx:2d} {c_start.strftime('%d/%m %H:%M')}->{c_end.strftime('%H:%M')} (~{dur_min:3.0f}m)"
            f" | Mod={min_mod:2.0f}/{avg_mod:2.0f}/{max_mod:2.0f}% | LWTmax={max_sup:4.1f} BufMax={max_buf:4.1f}°C | {dtp_str} {p1_str} | {tin_str} | Sat7209={sat_icon}{max_sat:3d}%"
        )

    # Dedicated Anti-Stacco WO1C (7209) Audit Section
    heat_gauges = [g for g in gauge_by_ts.values() if g.get("mode") == "heating"]
    if heat_gauges:
        n_hg = len(heat_gauges)
        p_safe = 100.0 * sum(1 for g in heat_gauges if g["tone"] == "safe") / n_hg
        p_warn = 100.0 * sum(1 for g in heat_gauges if g["tone"] == "warn") / n_hg
        p_dang = 100.0 * sum(1 for g in heat_gauges if g["tone"] == "danger") / n_hg
        pause_cnt = sum(1 for g in gauge_by_ts.values() if g.get("mode") == "pause")
        cutoffs_7209 = [c for c in cycle_7209_summaries if c["cutoff_7209"]]
        print("\n--- AUDIT INDICATORE ANTI-STACCO WO1C (7209 / 7203) ---")
        print(
            f"  Tempo in marcia : 🟢 Sicuro={p_safe:.1f}% | 🟡 Attenzione={p_warn:.1f}% | 🔴 Rischio 7209={p_dang:.1f}% "
            f"(campioni pausa 7203={pause_cnt})"
        )
        print(
            f"  Stacchi 7209    : {len(cutoffs_7209)} rilevati "
            + (f"({', '.join('#' + str(c['idx']) + ' ' + c['start'] for c in cutoffs_7209)})" if cutoffs_7209 else "(nessuno!)")
            + f" | Quasi-stacchi sfiorati (≥82% senza OFF): {near_miss_7209_cycles}"
        )
        for c in cycle_7209_summaries[-4:]:
            mb_s = f"{c['min_mb']:+.1f}K" if c["min_mb"] is not None else "--"
            me_s = f"{c['min_me']:+.1f}K" if c["min_me"] is not None else "--"
            tag = (
                "-> STACCO 7209!" if c["cutoff_7209"]
                else ("-> STACCO LIMITE MAX 40°C!" if c.get("cutoff_max_lwt") else ("-> sfiorato" if c["max_sat"] >= 82 else "-> stabile"))
            )
            print(f"    • Ciclo #{c['idx']} ({c['start']}): SatMax={c['max_sat']}% (🔴={c['red_samples']} samp) | MargMin BUF={mb_s}, EWT={me_s} {tag}")

    ap_mode = str(cfg.get("mode") or "away_antifrost")
    c_tgt = float(cfg.get("comfort_target_temp_c") or 21.0)
    c_boost_on = bool(cfg.get("comfort_boost_enabled", False))
    c_lead_k = float(cfg.get("comfort_normal_lead_k") or 1.8)
    comfort_pts = [
        (dt, s) for wi, (dt, s) in enumerate(window)
        if not blackout_flags[wi]
        and (
            str(s.get("active_program") or "").lower() == "normal"
            or (s.get("normal_setpoint_c") is not None and float(s["normal_setpoint_c"]) >= 18.0 and str(s.get("active_mode") or "") == "dhwAndHeating")
            or (s.get("indoor_temp_bticino_c") is not None and float(s["indoor_temp_bticino_c"]) >= 13.0 and (s.get("compressor_active") == 1 or s.get("grundfos_pump_active") == 1))
        )
    ]
    c_segs: list[list[tuple[datetime, dict[str, Any]]]] = []
    cur_cs: list[tuple[datetime, dict[str, Any]]] = []
    for dt_c, s_c in comfort_pts:
        if cur_cs and (dt_c - cur_cs[-1][0]).total_seconds() > 3600:
            c_segs.append(cur_cs)
            cur_cs = [(dt_c, s_c)]
        else:
            cur_cs.append((dt_c, s_c))
    if cur_cs:
        c_segs.append(cur_cs)

    c_seg_stats: list[dict[str, Any]] = []
    ramp_low_mod_warn = False
    ramp_pingpong_warn = False
    for seg in c_segs:
        shifts_seq: list[tuple[datetime, int]] = []
        ramp_mods_day: list[float] = []
        s1_vals: list[int] = []
        s2_vals: list[int] = []
        for dt_s, sc in seg:
            tin_v = sc.get("indoor_temp_bticino_c")
            in_ramp = (tin_v is None) or (float(tin_v) < c_tgt - 1.5)
            sh_v = sc.get("heating_curve_shift")
            if in_ramp and sh_v is not None:
                sh_i = int(round(float(sh_v)))
                if not shifts_seq or shifts_seq[-1][1] != sh_i:
                    shifts_seq.append((dt_s, sh_i))
            fan_v = sc.get("primary_pump_rotation_percent")
            mod_v = sc.get("compressor_modulation_percent")
            ph_v = str(sc.get("compressor_phase") or "").lower()
            lwt_v = sc.get("pdc_supply_temp_c")
            if (
                in_ramp
                and ph_v == "heating"
                and sc.get("compressor_active") == 1
                and fan_v is not None
                and float(fan_v) >= 85.0
                and mod_v is not None
                and float(mod_v) > 0
                and (lwt_v is None or float(lwt_v) < 38.0)
            ):
                ramp_mods_day.append(float(mod_v))
            if sc.get("heating_rod_level1_s") is not None:
                s1_vals.append(int(sc["heating_rod_level1_s"]))
            if sc.get("heating_rod_level2_s") is not None:
                s2_vals.append(int(sc["heating_rod_level2_s"]))
        shift_changes = max(0, len(shifts_seq) - 1)
        pingpong_cnt = 0
        for idx_s in range(2, len(shifts_seq)):
            d_prev = shifts_seq[idx_s - 1][1] - shifts_seq[idx_s - 2][1]
            d_curr = shifts_seq[idx_s][1] - shifts_seq[idx_s - 1][1]
            dt_rev = (shifts_seq[idx_s][0] - shifts_seq[idx_s - 1][0]).total_seconds() / 60.0
            if d_prev * d_curr < 0 and dt_rev <= 45.0:
                pingpong_cnt += 1
        low_mod_pct_day = (100.0 * sum(1 for m in ramp_mods_day if m < 68.0) / len(ramp_mods_day)) if ramp_mods_day else 0.0
        avg_mod_day = (sum(ramp_mods_day) / len(ramp_mods_day)) if ramp_mods_day else None
        if len(ramp_mods_day) >= 6 and low_mod_pct_day > 15.0:
            ramp_low_mod_warn = True
        if pingpong_cnt > 0:
            ramp_pingpong_warn = True
        c_seg_stats.append({
            "shift_changes": shift_changes,
            "pingpong_cnt": pingpong_cnt,
            "ramp_mods_day": ramp_mods_day,
            "avg_mod_day": avg_mod_day,
            "low_mod_pct_day": low_mod_pct_day,
            "s1_delta": max(0, s1_vals[-1] - s1_vals[0]) if len(s1_vals) >= 2 else 0,
            "s2_delta": max(0, s2_vals[-1] - s2_vals[0]) if len(s2_vals) >= 2 else 0,
        })

    # Automated tuning hints
    print("\n--- RACCOMANDAZIONI DIAGNOSTICHE ---")
    if def_lwt_min is not None and def_lwt_min < 12.0:
        print(f"  [!] ATTENZIONE BPHE: LWT minima in defrost scesa a {def_lwt_min:.1f}°C (<12°C). Verificare riserva termica puffer / alzare min_target_lwt_c!")
    if def_buf_min is not None and def_buf_min < 17.0:
        print(f"  [!] ATTENZIONE PUFFER: Puffer minimo in defrost sceso a {def_buf_min:.1f}°C (<17°C).")
    if short_no_gf > 0:
        print(f"  [!] {short_no_gf} cicli brevi (<35m) con Grundfos spenta: attivare o verificare sincronizzazione PdC<->BTicino.")
    if short_with_gf > 0:
        print(f"  [!] {short_with_gf} cicli brevi (<35m) nonostante Grundfos accesa: valutare aumento target_lwt_delta_k (+1..+2K) o verificare portata/velocità circolatore in box.")
    if dr1 > 0 or dr2 > 0 or rod_on_cnt > 0:
        rod_dts: list[float] = []
        rod_dhw_vals: list[float] = []
        prev_r1_val: Optional[int] = None
        prev_r2_val: Optional[int] = None
        for wi, (_, s) in enumerate(window):
            if blackout_flags[wi]:
                continue
            r1_cur = int(s["heating_rod_level1_s"]) if s.get("heating_rod_level1_s") is not None else None
            r2_cur = int(s["heating_rod_level2_s"]) if s.get("heating_rod_level2_s") is not None else None
            r_inc = (
                (r1_cur is not None and prev_r1_val is not None and r1_cur > prev_r1_val)
                or (r2_cur is not None and prev_r2_val is not None and r2_cur > prev_r2_val)
            )
            is_rod_row = (s.get("heating_rod_active") == 1) or r_inc
            if r1_cur is not None:
                prev_r1_val = r1_cur
            if r2_cur is not None:
                prev_r2_val = r2_cur
            if not is_rod_row:
                continue
            if s.get("dhw_storage_temp_c") is not None and (is_dhw_sample(s) or s.get("dhw_onetime_charge_active") is True or s.get("compressor_active") == 0):
                rod_dhw_vals.append(float(s["dhw_storage_temp_c"]))
            if (
                s.get("compressor_phase") == "heating"
                and not is_dhw_sample(s)
                and s.get("pdc_supply_temp_c") is not None
                and s.get("pdc_return_temp_c") is not None
            ):
                rod_dts.append(float(s["pdc_supply_temp_c"]) - float(s["pdc_return_temp_c"]))
        dhw_rod_rise = (max(rod_dhw_vals) - min(rod_dhw_vals)) if len(rod_dhw_vals) >= 2 else 0.0
        avg_rod_dt = (sum(rod_dts) / len(rod_dts)) if rod_dts else None
        if dhw_rod_rise >= 3.0 and (dr1 > 0 or dr2 > 0):
            print(
                f"  [✓] Resistenza L1 attiva su ACS/Antilegionella (S1 +{dr1}s, S2 +{dr2}s, ON={rod_on_cnt}): "
                f"bollitore +{dhw_rod_rise:.1f}K, erogazione termica confermata."
            )
        elif avg_rod_dt is not None and avg_rod_dt < 5.0 and (dr1 > 600 or dr2 > 600):
            print(
                f"  [!] Rilevata chiamata resistenza backup WO1C (S1 +{dr1}s, S2 +{dr2}s, ON={rod_on_cnt}), "
                f"ma ΔT medio a resistenza ON={avg_rod_dt:.2f}K (< 5.0K): possibile magnetotermico resistenza staccato o limite potenza in box!"
            )
        else:
            print(f"  [!] Rilevata attività resistenza backup (S1 +{dr1}s, S2 +{dr2}s, ON={rod_on_cnt}): correlare con defrost, OAT e cicli ACS.")
    if low_dt_prim_cycles > 0:
        print(f"  [i] {low_dt_prim_cycles} cicli con ΔT Primario medio < 2.8K: verificare se dovuto a modulazione minima vicina a saturazione Target LWT.")
    if high_dt_sup_buf_cycles > 0:
        print(f"  [i] {high_dt_sup_buf_cycles} cicli con ΔT Mandata-Puffer medio > 2.5K a Grundfos ON: possibile squilibrio/stratificazione puffer.")
    if near_miss_7209_cycles > 0:
        print(f"  [i] {near_miss_7209_cycles} cicli hanno sfiorato la soglia 7209 (SatMax ≥ 82%) pur senza staccare: margine puffer stretto sui picchi PI.")
    if not c_boost_on and ramp_low_mod_warn:
        print("  [!] ATTENZIONE RAMPA NORMALE: compressore sta modulando in giù (<68% fuori Silent Mode) durante il riscaldamento! Valutare aumento comfort_normal_lead_k (+0.3..+0.5K).")
    if ramp_pingpong_warn:
        print("  [!] ATTENZIONE PING-PONG SHIFT: rilevate oscillazioni di segno opposto <= 45m sullo Shift in rampa Comfort!")
    if not short_no_gf and not short_with_gf and cycles:
        print("  [✓] Nessun ciclo breve rilevato sui cicli registrati.")
    if not cfg.get("enabled"):
        print("  [i] Autopilota attualmente DISATTIVATO (enabled=false). Attivabile dalla PWA con un tocco.")

    # Comfort H24 Sessions & 24h API Quota Audit (mandatory on every check)
    print("\n--- AUDIT SESSIONI HEATING COMFORT H24 & QUOTE API ---")
    c_dhw_on = bool(cfg.get("comfort_dhw_enabled", False))
    c_dhw_t = int(cfg.get("comfort_dhw_temp_c") or 45)
    c_phase = st.get("comfort_phase") or "--"
    c_trim = int(st.get("comfort_trim_k") or 0)
    c_shift_app = st.get("comfort_applied_shift_k")
    c_lwt_app = st.get("comfort_target_lwt_c")
    c_eta = st.get("comfort_eta") if isinstance(st.get("comfort_eta"), dict) else {}
    c_ramp = str(cfg.get("comfort_ramp_mode") or "eco").lower()
    c_arr = cfg.get("comfort_arrival_target_utc")
    ramp_mode_lbl = "Rapido ⚡ (LWT fino 39.5°C)" if c_ramp == "fast" else f"Ottimizzato 🌿 (No Resistenza, lead=+{c_lead_k:.1f}K)"
    if c_arr:
        ramp_mode_lbl += f" · Arrivo={str(c_arr)[:16].replace('T', ' ')}Z"
    print(
        f"  Modalità Attiva : {ap_mode} (enabled={cfg.get('enabled')}) | Rampa={ramp_mode_lbl} | Fase={c_phase} | "
        f"T_target={c_tgt:.1f}°C | ACS={'ON ' + str(c_dhw_t) + '°C' if c_dhw_on else 'OFF (10°C)'} | "
        f"Shift={c_shift_app if c_shift_app is not None else '--'} (Trim {c_trim:+d}K) | "
        f"LWT_tgt={c_lwt_app if c_lwt_app is not None else '--'}°C"
    )
    if c_eta and not c_eta.get("at_target"):
        print(f"  Stima ETA Casa  : {c_eta.get('summary', '--')} (progresso {c_eta.get('progress_pct', 0)}%)")
    leg_st = st.get("legionella_status") or "idle"
    leg_ok = st.get("dhw_last_legionella_ok_utc") or "--"
    leg_idle = st.get("dhw_idle_since_utc") or "--"
    print(f"  Antilegionella  : stato={leg_st} | ultimo OK={leg_ok} | fermo ACS dal={leg_idle}")

    if comfort_pts:
        print(f"  Sessioni Comfort: {len(c_segs)} rilevate nella finestra ({len(comfort_pts)} campioni)")
        start_ci = max(0, len(c_segs) - 4)
        for ci, (seg, cstat) in enumerate(zip(c_segs[start_ci:], c_seg_stats[start_ci:]), 1):
            t0, t1 = seg[0][0], seg[-1][0]
            dur_h = max(0.05, (t1 - t0).total_seconds() / 3600.0)
            tins_c = [float(s["indoor_temp_bticino_c"]) for _, s in seg if s.get("indoor_temp_bticino_c") is not None]
            mods_c = [float(s["compressor_modulation_percent"]) for _, s in seg if s.get("compressor_modulation_percent") is not None and float(s["compressor_modulation_percent"]) > 0]
            lwts_c = [float(s["pdc_supply_temp_c"]) for _, s in seg if s.get("pdc_supply_temp_c") is not None]
            defs_c = 0
            last_dc_dt = None
            for dt_sc, sc in seg:
                ph_sc = str(sc.get("compressor_phase") or "").lower()
                lwt_sc, ewt_sc = sc.get("pdc_supply_temp_c"), sc.get("pdc_return_temp_c")
                tsuc_sc, oat_sc = sc.get("suction_gas_temp_c"), sc.get("external_temp_c")
                is_run_sc = (sc.get("compressor_active") == 1) or ((sc.get("compressor_modulation_percent") or 0) > 0)
                isc = ("defrost" in ph_sc) or (
                    is_run_sc and (
                        (lwt_sc is not None and ewt_sc is not None and (float(lwt_sc) - float(ewt_sc)) <= 0.5)
                        or (tsuc_sc is not None and oat_sc is not None and (float(tsuc_sc) - float(oat_sc)) >= 8.0)
                    )
                )
                if isc and (last_dc_dt is None or (dt_sc - last_dc_dt).total_seconds() > 600):
                    defs_c += 1
                    last_dc_dt = dt_sc
                elif isc:
                    last_dc_dt = dt_sc
            tin_desc = f"{tins_c[0]:.1f}->{tins_c[-1]:.1f}°C ({tins_c[-1]-tins_c[0]:+.1f}K, {(tins_c[-1]-tins_c[0])/dur_h:+.2f}°C/h, max {max(tins_c):.1f}°C)" if tins_c else "n/a"
            low_m_pct = (100.0 * sum(1 for m in mods_c if m <= 48.0) / len(mods_c)) if mods_c else 0.0
            mod_desc = f"Mod={sum(mods_c)/len(mods_c):.0f}% (<=48%:{low_m_pct:.0f}%)" if mods_c else "Mod=0%"
            lwt_desc = f"LWT avg={sum(lwts_c)/len(lwts_c):.1f}/max={max(lwts_c):.1f}°C" if lwts_c else "LWT=n/a"
            ramp_day_desc = (
                f"SpintaRampa={cstat['avg_mod_day']:.0f}% (<68%:{cstat['low_mod_pct_day']:.0f}%)"
                if cstat["avg_mod_day"] is not None
                else "SpintaRampa=n/a"
            )
            print(
                f"    • #{ci} {t0.astimezone(CET).strftime('%d/%m %H:%M')}->{t1.astimezone(CET).strftime('%d/%m %H:%M')} ({dur_h:.1f}h) | "
                f"Casa={tin_desc} | {mod_desc} | {lwt_desc} | Def={defs_c} ({defs_c/dur_h:.2f}/h) | "
                f"ShiftCambi={cstat['shift_changes']} PingPong={cstat['pingpong_cnt']} | {ramp_day_desc} | S1+{cstat['s1_delta']}s/S2+{cstat['s2_delta']}s"
            )
    else:
        print("  Sessioni Comfort: Nessuna sessione Heating Comfort H24 attiva nella finestra analizzata.")

    au = st.get("api_usage") if isinstance(st.get("api_usage"), dict) else {}
    au_evs = au.get("recent_events") if isinstance(au.get("recent_events"), list) else []
    cutoff_24h = latest_dt - timedelta(hours=24)
    v_24h_ev = 0
    reassert_24h = 0
    for ev in au_evs:
        if not isinstance(ev, dict):
            continue
        ts_e = ev.get("ts")
        try:
            dt_e = datetime.fromisoformat(str(ts_e).replace("Z", "+00:00"))
            if dt_e >= cutoff_24h:
                v_24h_ev += int(ev.get("vr") or 0) + int(ev.get("vw") or 0)
                if ev.get("lbl") == "ap_comfort_bticino_reassert":
                    reassert_24h += 1
        except Exception:
            pass
    v_24h_disp = v_24h_ev or (int(au.get("viessmann_reads") or 0) + int(au.get("viessmann_writes") or 0))
    q_guard = bool(st.get("quota_guard_active", False))
    print(
        f"  Quote API 24h   : Viessmann ~{v_24h_disp}/1450 ({100.0*v_24h_disp/1450.0:.0f}%) | "
        f"Cron={st.get('current_cron_interval_min', '--')}m | QuotaGuard={'ATTIVO' if q_guard else 'OFF'} | "
        f"Ripristini BTicino da muro (24h)={reassert_24h}"
    )

    # Self-converging physical model summary
    try:
        from scripts.thermal_model import fit_thermal_model, recommend_operating_targets
        tm = fit_thermal_model([s for _, s in with_dt])
        rec4 = recommend_operating_targets(tm, t_in=float(cfg.get("t_min_c") or 7.5), oat=4.0, cfg=cfg)
        rec0 = recommend_operating_targets(tm, t_in=float(cfg.get("t_min_c") or 7.5), oat=0.0, cfg=cfg)
        recm5 = recommend_operating_targets(tm, t_in=float(cfg.get("t_min_c") or 7.5), oat=-5.0, cfg=cfg)
        print("\n--- MODELLO MATEMATICO AUTO-CONVERGENTE ---")
        print(
            f"  Cicli={tm['cycles_observed']} | Confidenza={tm['confidence_pct']}% "
            f"| k_rad={tm['k_rad_kw_per_k']:.3f} (fine={tm.get('k_rad_end_kw_per_k', tm['k_rad_kw_per_k']):.3f}) kW/K | FloorInv={tm['inverter_min_mod_pct']:.1f}% (~{tm['p_min_continuous_kw_ref']:.2f} kW_t) "
            f"| ΔBPHE_defrost=-{tm['defrost_lwt_drop_p90_k']:.1f}K | UA={tm['ua_building_c_24h_per_k']:.3f} (°C/24h)/K"
        )
        print(
            f"  Target consigliato @ T_min: OAT +4°C->{rec4['recommended_target_lwt_c']}°C (~{rec4['pred_autonomy_hours']:.0f}h) "
            f"| OAT 0°C->{rec0['recommended_target_lwt_c']}°C (~{rec0['pred_autonomy_hours']:.0f}h) "
            f"| OAT -5°C->{recm5['recommended_target_lwt_c']}°C (~{recm5['pred_autonomy_hours']:.0f}h)"
        )
        saved_tm = load_json_safe(Config.DATA_DIR / "thermal_model.json")
        diag = tm.get("diagnostics") or saved_tm.get("diagnostics") or {}
        if diag:
            w_parts = []
            for k, lbl in (("k_rad_kw_per_k", "k_rad"), ("inverter_min_mod_pct", "Floor"), ("defrost_lwt_drop_p90_k", "ΔBPHE"), ("ua_building_c_24h_per_k", "UA")):
                d_item = diag.get(k) or {}
                w_parts.append(f"{lbl}:w={d_item.get('data_weight_pct', 0)}%(n={d_item.get('n_obs', 0)})")
            print(f"  Pesi Convergenza: {' | '.join(w_parts)}")
        tm_hist = saved_tm.get("history") or []
        for h_ev in tm_hist[-3:]:
            ts_s = str(h_ev.get("ts_utc") or "")[:16].replace("T", " ")
            print(f"  Self-Tuning [{ts_s}]: {'; '.join(h_ev.get('changes') or [])}")
    except Exception:
        pass

    # Weather-Aware Dynamic Window & Predictive Plan summary
    wf_file = load_json_cloud_or_local("weather_forecast.json", local_only=args.local_only)
    wp = st.get("weather_plan") if isinstance(st.get("weather_plan"), dict) else None
    if not wp:
        wp = wf_file.get("plan") if isinstance(wf_file.get("plan"), dict) else None
    print("\n--- PIANIFICATORE METEO & FINESTRA DINAMICA ---")
    if wp:
        assump = wp.get("assumptions") or {}
        tw = wp.get("today_window") or {}
        tmw = wp.get("tomorrow_window") or {}
        proj = wp.get("projection_to_tomorrow") or {}
        bias_s = f"{assump.get('oat_bias_c', 0.0):+.2f}°C"
        raw_mae_s = f"{assump['oat_raw_mae_c']:.2f}°C" if assump.get("oat_raw_mae_c") is not None else "--"
        mae_s = f"{assump['oat_mae_c']:.2f}°C" if assump.get("oat_mae_c") is not None else "--"
        max_err_s = f"{assump['oat_max_abs_err_c']:.2f}°C" if assump.get("oat_max_abs_err_c") is not None else "--"
        tin_mae_s = f"{assump['tin_projection_mae_c']:.2f}°C" if assump.get("tin_projection_mae_c") is not None else "--"
        print(
            f"  Sorgente Meteo  : available={wp.get('available')} ({wp.get('source', '--')}) | "
            f"Bias OAT={bias_s} (MAE grezzo={raw_mae_s} -> corr={mae_s}, max={max_err_s}, n={assump.get('oat_samples_matched', 0)}) | MAE T_in={tin_mae_s}"
        )
        print(
            f"  Finestra Attiva : {wp.get('effective_window_start', '--')}–{wp.get('effective_window_end', '--')} "
            f"| Oggi={tw.get('start_hhmm', '--')}–{tw.get('end_hhmm', '--')} (COP={tw.get('avg_cop_net', '--')}, {tw.get('frost_risk', '--')}) "
            f"| Domani={tmw.get('start_hhmm', '--')}–{tmw.get('end_hhmm', '--')} (COP={tmw.get('avg_cop_net', '--')}, {tmw.get('frost_risk', '--')})"
        )
        if proj:
            print(
                f"  Proiezione Casa : {proj.get('start_tin_c', '--')}°C -> min {proj.get('min_tin_c', '--')}°C / fine {proj.get('end_tin_c', '--')}°C "
                f"(orizzonte {proj.get('hours_simulated', '--')}h, pavimento {assump.get('safe_floor_c', '--')}°C)"
            )
        print(f"  Decisione Live  : {wp.get('decision_summary', '--')}")
        for line in (wp.get("decision_trace") or [])[:4]:
            print(f"    • {line}")
        oat_checks = wf_file.get("recent_oat_checks") or []
        if oat_checks:
            print("  Verifica Oraria (Open-Meteo vs Sonda OAT):")
            for chk in oat_checks[-5:]:
                print(
                    f"    • {str(chk.get('time_local', ''))[5:16].replace('T', ' ')}: "
                    f"Meteo={chk.get('forecast_raw_c')}°C -> Corr={chk.get('forecast_corr_c')}°C | "
                    f"Sonda={chk.get('actual_oat_c')}°C (scarto {chk.get('err_corr_c'):+.1f}K)"
                )
    else:
        print(f"  Stato Meteo     : Nessun piano meteo ancora generato (finestra statica {cfg.get('cop_window_start', '11:00')}–{cfg.get('cop_window_end', '16:00')}).")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
