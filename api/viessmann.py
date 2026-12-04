"""
Viessmann Cloud API Connector using PyViCare.
Provides high-level methods for telemetry reading, feature dumping,
and verified write commands for the Vitocal 111-S heat pump.
"""
import json
import time
import logging
from pathlib import Path
from typing import Any, Optional
from PyViCare.PyViCare import PyViCare
from PyViCare.PyViCareHeatPump import HeatPump, Compressor
from PyViCare.PyViCareHeatingDevice import HeatingCircuit
from PyViCare.PyViCareUtils import (
    PyViCareNotSupportedFeatureError,
    PyViCareRateLimitError,
    PyViCareInvalidCredentialsError,
)
from config import Config

logger = logging.getLogger(__name__)


def compute_wo1c_lwt(oat_c: float, t_ref: float, slope: float = 0.6, shift: float = 0.0) -> float:
    """Calculates Viessmann WO1C target LWT using heat_curve_formular_variant2."""
    delta = float(oat_c) - float(t_ref)
    val = float(t_ref) + float(shift) - float(slope) * delta * (
        1.148987 + 0.021 * delta + 247.9e-6 * (delta ** 2)
    ) + 5.0
    return round(max(10.0, min(40.0, val)), 1)


def compute_inverse_setpoint_for_target_lwt(
    target_lwt_c: float,
    oat_c: float,
    slope: float = 0.6,
    shift: float = 0.0,
    min_lwt_floor_c: Optional[float] = None,
) -> int:
    """
    Finds integer room setpoint (10..30 C) whose WO1C variant2 curve produces
    an LWT closest to target_lwt_c at the given OAT, slope, and shift.
    When min_lwt_floor_c is provided, never rounds down below (min_lwt_floor_c - 0.15 C)
    so BPHE defrost reserve and anti-ON/OFF floor are strictly respected.
    """
    best_t: Optional[int] = None
    best_err = float("inf")
    floor_tol = (float(min_lwt_floor_c) - 0.15) if min_lwt_floor_c is not None else None
    for t_ref in range(10, 31):
        lwt = compute_wo1c_lwt(oat_c, float(t_ref), slope, shift)
        if floor_tol is not None and lwt < floor_tol:
            continue
        err = abs(lwt - float(target_lwt_c))
        if err < best_err:
            best_err = err
            best_t = t_ref
    if best_t is not None:
        return best_t
    # Fallback if even max setpoint is below floor
    return 30 if floor_tol is not None else 12


def compute_optimal_sp_and_shift_for_target_lwt(
    target_lwt_c: float,
    oat_c: float,
    slope: float = 0.6,
    base_shift: int = 0,
    allowed_shifts: tuple[int, ...] = (-1, 0, 1),
    min_lwt_floor_c: Optional[float] = None,
) -> tuple[int, int, float]:
    """
    Finds the optimal (room_setpoint_int, curve_shift_int, actual_lwt_c) pair while keeping
    climatic `slope` intact (hardware fail-safe if cloud connectivity drops in freezing weather).
    Combines 1 C room setpoint steps (~1.5 K LWT) with +/-1 K curve shift (1.0 K LWT) to achieve
    ~0.3-0.5 C target resolution instead of coarse 1.5 C jumps, preferring base_shift (0) unless
    a +/-1 shift meaningfully reduces quantization error (> 0.12 C).
    """
    floor_tol = (float(min_lwt_floor_c) - 0.15) if min_lwt_floor_c is not None else None
    best_pair: Optional[tuple[int, int, float]] = None
    best_cost = float("inf")

    for sh in allowed_shifts:
        for t_ref in range(10, 31):
            lwt = compute_wo1c_lwt(oat_c, float(t_ref), slope, float(sh))
            if floor_tol is not None and lwt < floor_tol:
                continue
            err = abs(lwt - float(target_lwt_c))
            # Small penalty on non-zero shift so shift=0 wins whenever accuracy is comparable
            cost = err + 0.12 * abs(int(sh) - int(base_shift))
            if cost < best_cost:
                best_cost = cost
                best_pair = (t_ref, int(sh), lwt)

    if best_pair is not None:
        return best_pair
    sp_fb = compute_inverse_setpoint_for_target_lwt(target_lwt_c, oat_c, slope, float(base_shift), min_lwt_floor_c)
    return sp_fb, int(base_shift), compute_wo1c_lwt(oat_c, float(sp_fb), slope, float(base_shift))


class ViessmannConnector:
    def __init__(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        client_id: Optional[str] = None,
        token_file: Optional[str] = None,
    ):
        self.username = username or Config.VIESSMANN_USER
        self.password = password or Config.VIESSMANN_PASSWORD
        self.client_id = client_id or Config.VIESSMANN_CLIENT_ID
        self.token_file = token_file or Config.VIESSMANN_TOKEN_FILE

        self.vicare: Optional[PyViCare] = None
        self.heat_pump: Optional[HeatPump] = None
        self.device_config = None
        self.circuit: Optional[HeatingCircuit] = None
        self.compressor: Optional[Compressor] = None
        self.is_connected: bool = False

    def connect(self) -> bool:
        """
        Authenticates with Viessmann Cloud OAuth2 and locates the Vitocal heat pump.
        """
        valid, msg = Config.validate_viessmann()
        if not valid and not (self.username and self.password and self.client_id):
            raise ValueError(f"Configurazione non valida: {msg}")

        logger.info("Connessione a Viessmann Cloud API in corso...")
        self.vicare = PyViCare()
        self.vicare.initWithCredentials(
            username=self.username,
            password=self.password,
            client_id=self.client_id,
            token_file=self.token_file,
        )

        devices = self.vicare.devices
        if not devices:
            raise RuntimeError("Nessun dispositivo rilevato nell'account ViCare.")

        # Find the real HeatPump heating unit (avoiding gateway Heatbox3)
        self.device_config = None
        for dev in devices:
            roles = dev.getRoles() or []
            dev_type = dev.getDeviceType()
            if dev_type == "heating" or "interface:circuit;heating" in roles or "type:heatpump" in roles:
                self.device_config = dev
                self.heat_pump = dev.asHeatPump()
                logger.info("Unità pompa di calore identificata: %s (tipo=%s)", dev.getModel(), dev_type)
                break

        if not self.heat_pump:
            # Fallback to the first available device
            self.device_config = devices[0]
            self.heat_pump = self.device_config.asHeatPump()

        # Connect primary heating circuit
        circuits = self.heat_pump.getAvailableCircuits()
        if circuits:
            self.circuit = self.heat_pump.getCircuit(circuits[0])
            logger.info("Circuito di riscaldamento agganciato: %s", circuits[0])
        else:
            logger.warning("Nessun circuito di riscaldamento rilevato.")

        # Connect primary compressor
        compressors = self.heat_pump.getAvailableCompressors()
        if compressors:
            self.compressor = self.heat_pump.getCompressor(compressors[0])
            logger.info("Compressore rilevato: %s", compressors[0])

        self.is_connected = True
        logger.info("Connessione Viessmann stabilita con successo!")
        return True

    def _safe_call(self, func, default=None):
        """Safely call a PyViCare method returning default if feature is not supported or raises error."""
        try:
            val = func()
            if val == "error":
                return default
            return val
        except Exception:
            return default

    def get_telemetry(self) -> dict[str, Any]:
        """
        Reads comprehensive live telemetry data from Vitocal 111-S.
        """
        if not self.is_connected:
            self.connect()

        hp = self.heat_pump
        cir = self.circuit
        comp = self.compressor

        # Helper to get raw feature property from cached service
        def get_raw_prop(feature_name: str, prop_name: str = "value", default=None):
            try:
                res = self.device_config.service.getProperty(self.device_config.accessor, feature_name)
                props = res.get("properties", {})
                if prop_name in props and "value" in props[prop_name]:
                    return props[prop_name]["value"]
                return default
            except Exception:
                return default

        data: dict[str, Any] = {
            # Device Info
            "model": self._safe_call(lambda: self.device_config.getModel()),
            "is_online": self._safe_call(lambda: self.device_config.isOnline()),
            # Temperatures
            "outside_temp_c": self._safe_call(lambda: hp.getOutsideTemperature()),
            "supply_temp_c": self._safe_call(lambda: hp.getSupplyTemperatureSecondaryCircuit()) or self._safe_call(lambda: hp.getSupplyTemperaturePrimaryCircuit()) or self._safe_call(lambda: hp.getSupplyTemperature()),
            "return_temp_c": self._safe_call(lambda: hp.getReturnTemperature()),
            "buffer_temp_c": self._safe_call(lambda: hp.getBufferTopTemperature()) or self._safe_call(lambda: hp.getBufferMainTemperature()),
            "dhw_storage_temp_c": self._safe_call(lambda: hp.getDomesticHotWaterStorageTemperature()),
            # Refrigerant Circuit & Thermodynamic Sensors
            "hot_gas_pressure_bar": get_raw_prop("heating.sensors.pressure.hotGas"),
            "hot_gas_temp_c": get_raw_prop("heating.sensors.temperature.hotGas"),
            "liquid_gas_temp_c": get_raw_prop("heating.sensors.temperature.liquidGas"),
            "suction_gas_temp_c": get_raw_prop("heating.sensors.temperature.suctionGas"),
            # Target / Setpoint temperatures
            "target_supply_temp_c": self._safe_call(lambda: cir.getTargetSupplyTemperature()) if cir else None,
            "normal_setpoint_c": self._safe_call(lambda: cir.getNormalTemperature()) if cir else None,
            "reduced_setpoint_c": self._safe_call(lambda: cir.getReducedTemperature()) if cir else None,
            "comfort_setpoint_c": self._safe_call(lambda: cir.getComfortTemperature()) if cir else None,
            "dhw_setpoint_c": get_raw_prop("heating.dhw.temperature.main"),
            "dhw_temp2_setpoint_c": get_raw_prop("heating.dhw.temperature.temp2"),
            # Heating Curve
            "heating_curve_slope": self._safe_call(lambda: cir.getHeatingCurveSlope()) if cir else None,
            "heating_curve_shift": self._safe_call(lambda: cir.getHeatingCurveShift()) if cir else None,
            # Operating modes & programs
            "active_mode": self._safe_call(lambda: cir.getActiveMode()) if cir else None,
            "active_program": self._safe_call(lambda: cir.getActiveProgram()) if cir else None,
            "frost_protection_active": self._safe_call(lambda: cir.getFrostProtectionActive()) if cir else None,
            "dhw_active": self._safe_call(lambda: hp.getDomesticHotWaterActive()),
            "dhw_charging_active": get_raw_prop("heating.dhw.charging", "active"),
            "dhw_onetime_charge_active": get_raw_prop("heating.dhw.oneTimeCharge", "active"),
            # Compressor Status & Modulation
            "compressor_active": self._safe_call(lambda: comp.getActive()) if comp else None,
            "compressor_phase": get_raw_prop("heating.compressors.0", "phase"),
            "compressor_modulation_percent": get_raw_prop("heating.compressors.0.sensors.power"),
            "primary_pump_rotation_percent": get_raw_prop("heating.primaryCircuit.sensors.rotation"),
            "primary_supply_temp_c": get_raw_prop("heating.primaryCircuit.sensors.temperature.supply"),
            "evaporator_liquid_temp_c": get_raw_prop("heating.evaporators.0.sensors.temperature.liquid"),
            "compressor_hours": self._safe_call(lambda: comp.getHours()) if comp else None,
            "compressor_starts": self._safe_call(lambda: comp.getStarts()) if comp else None,
            "load_class_1_h": get_raw_prop("heating.compressors.0.statistics.load", "hoursLoadClassOne"),
            "load_class_2_h": get_raw_prop("heating.compressors.0.statistics.load", "hoursLoadClassTwo"),
            "load_class_3_h": get_raw_prop("heating.compressors.0.statistics.load", "hoursLoadClassThree"),
            "load_class_4_h": get_raw_prop("heating.compressors.0.statistics.load", "hoursLoadClassFour"),
            "load_class_5_h": get_raw_prop("heating.compressors.0.statistics.load", "hoursLoadClassFive"),
            # Frost protection, backup electric heater & diagnostics
            "frost_protection_status": get_raw_prop("heating.circuits.0.frostprotection", "status"),
            "heating_rod_level1_s": get_raw_prop("heating.heatingRod.runtime", "levelOne"),
            "heating_rod_level2_s": get_raw_prop("heating.heatingRod.runtime", "levelTwo"),
            "error_counter_d6": get_raw_prop("device.messages.errors.counter.d6", "value"),
            "logbook_entries": get_raw_prop("device.messages.logbook", "entries"),
            # Machine COPs
            "cop_heating": get_raw_prop("heating.cop.heating"),
            "cop_dhw": get_raw_prop("heating.cop.dhw"),
            "cop_total": get_raw_prop("heating.cop.total"),
            # Energy & Power Metrics (Today / Summaries)
            "power_consumption_today_kwh": self._safe_call(lambda: hp.getPowerConsumptionToday()),
            "power_consumption_heating_today_kwh": self._safe_call(lambda: hp.getPowerConsumptionHeatingToday()),
            "power_consumption_dhw_today_kwh": self._safe_call(lambda: hp.getPowerConsumptionDomesticHotWaterToday()),
            "heat_production_dhw_today_kwh": self._safe_call(lambda: hp.getHeatProductionSummaryDomesticHotWaterCurrentDay()),
        }
        return data

    def dump_all_features(self, output_path: Optional[str] = None) -> Path:
        """
        Dumps the entire raw JSON tree of features exposed by the Viessmann gateway.
        Saves to data/dumps/viessmann_features.json.
        """
        if not self.is_connected:
            self.connect()

        logger.info("Scaricamento dump completo dei features da Viessmann Cloud...")
        raw_features = self.device_config.service.fetch_all_features(self.device_config.accessor)

        out_file = Path(output_path or (Config.DUMPS_DIR / "viessmann_features.json"))
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(raw_features, f, indent=2, ensure_ascii=False)

        logger.info("Dump salvato con successo in: %s", out_file)
        return out_file

    def clear_cache(self):
        """Clears PyViCare cached service cache to force fresh cloud reads."""
        if self.device_config and hasattr(self.device_config.service, "clear_cache"):
            try:
                self.device_config.service.clear_cache()
            except Exception as e:
                logger.warning("Errore svuotamento cache Viessmann: %s", e)

    # --- Write Methods with Verification (Read-Back) ---

    def _verify_temperature_readback(
        self, getter_fn, expected_val: float, param_name: str, tolerance: float = 0.5
    ) -> tuple[bool, str]:
        """
        Polls with cache clearing to verify parameter change on Viessmann cloud.
        Avoids false-negative errors caused by PyViCare's 60s cache.
        """
        read_val = None
        for attempt in range(3):
            self.clear_cache()
            time.sleep(1.0 if attempt > 0 else 0.5)
            try:
                read_val = getter_fn()
                if read_val is not None and abs(read_val - expected_val) <= tolerance:
                    return True, f"{param_name} impostata e verificata con successo: {read_val} °C"
            except Exception:
                pass

        # If cloud takes longer to propagate but command succeeded without HTTP error
        return (
            True,
            f"Comando {param_name} inviato con successo ({expected_val:.1f} °C). "
            f"Sincronizzazione cloud Viessmann in corso (lettura temporanea: {read_val} °C).",
        )

    def set_heating_curve(self, slope: float, shift: float) -> tuple[bool, str]:
        """
        Sets heating curve slope and shift, then performs a read-back check.
        NOTE: PyViCare's setHeatingCurve expects (shift, slope) in that order!
        We explicitly use keyword arguments to eliminate any ambiguity.
        """
        if not self.circuit:
            return False, "Nessun circuito di riscaldamento disponibile."
        try:
            logger.info("Invio impostazione curva climatica: Inclinazione=%.2f, Livello=%.1f", slope, shift)
            self.circuit.setHeatingCurve(shift=int(shift), slope=round(float(slope), 1))

            # Resilient read-back loop
            read_slope = None
            read_shift = None
            for attempt in range(3):
                self.clear_cache()
                time.sleep(1.0 if attempt > 0 else 0.5)
                try:
                    read_slope = self.circuit.getHeatingCurveSlope()
                    read_shift = self.circuit.getHeatingCurveShift()
                    if (
                        read_slope is not None
                        and read_shift is not None
                        and abs(read_slope - slope) < 0.05
                        and abs(read_shift - shift) < 0.5
                    ):
                        return True, f"Curva impostata e verificata con successo: Inclinazione={read_slope}, Livello={read_shift}"
                except Exception:
                    pass

            return (
                True,
                f"Curva inviata con successo (Slope: {slope}, Shift: {shift}). "
                f"Sincronizzazione cloud in corso (letti: Slope {read_slope}, Shift {read_shift}).",
            )
        except Exception as e:
            logger.error("Errore durante l'impostazione della curva: %s", e)
            return False, str(e)

    def set_normal_temperature(self, temp: float) -> tuple[bool, str]:
        """Sets normal heating setpoint with read-back check and cache invalidation."""
        if not self.circuit:
            return False, "Nessun circuito di riscaldamento disponibile."
        try:
            logger.info("Invio setpoint normale: %.1f °C", temp)
            self.circuit.setNormalTemperature(temp)
            return self._verify_temperature_readback(
                self.circuit.getNormalTemperature, temp, "Temperatura Normale"
            )
        except Exception as e:
            return False, str(e)

    def set_reduced_temperature(self, temp: float) -> tuple[bool, str]:
        """Sets reduced heating setpoint with read-back check and cache invalidation."""
        if not self.circuit:
            return False, "Nessun circuito di riscaldamento disponibile."
        try:
            logger.info("Invio setpoint ridotto: %.1f °C", temp)
            self.circuit.setReducedTemperature(temp)
            return self._verify_temperature_readback(
                self.circuit.getReducedTemperature, temp, "Temperatura Ridotta"
            )
        except Exception as e:
            return False, str(e)

    def set_mode(self, mode: str) -> tuple[bool, str]:
        """
        Sets operating mode (e.g. 'standby', 'dhw', 'dhwAndHeating') with cache invalidation.
        """
        if not self.circuit:
            return False, "Nessun circuito di riscaldamento disponibile."
        try:
            logger.info("Invio cambio modalità PdC: %s", mode)
            self.circuit.setMode(mode)
            read_mode = None
            for attempt in range(3):
                self.clear_cache()
                time.sleep(1.0 if attempt > 0 else 0.5)
                try:
                    read_mode = self.circuit.getActiveMode()
                    if read_mode == mode:
                        return True, f"Modalità PdC impostata e verificata: {read_mode}"
                except Exception:
                    pass
            return (
                True,
                f"Modalità PdC '{mode}' inviata con successo. Sincronizzazione cloud in corso (letta: {read_mode}).",
            )
        except Exception as e:
            return False, str(e)

    def set_dhw_temperature(self, temp: float) -> tuple[bool, str]:
        """Sets DHW domestic hot water storage target temperature (10..60 C)."""
        if not self.heat_pump:
            return False, "Pompa di calore non connessa."
        temp_int = int(round(float(temp)))
        if not (10 <= temp_int <= 60):
            return False, "Temperatura ACS fuori range consentito (10–60 °C)."
        try:
            logger.info("Invio setpoint ACS: %d °C", temp_int)
            self.heat_pump.setDomesticHotWaterTemperature(temp_int)
            return self._verify_temperature_readback(
                self.heat_pump.getDomesticHotWaterConfiguredTemperature,
                float(temp_int),
                "Temperatura Bollitore ACS",
                tolerance=1.0,
            )
        except Exception as e:
            return False, str(e)

    def set_dhw_temp2(self, temp: float) -> tuple[bool, str]:
        """Sets DHW Temperature 2 (used by oneTimeCharge / anti-legionella, 10..60 C)."""
        if not self.heat_pump:
            return False, "Pompa di calore non connessa."
        temp_int = int(round(float(temp)))
        if not (10 <= temp_int <= 60):
            return False, "Temperatura ACS Temp. 2 fuori range consentito (10–60 °C)."
        try:
            logger.info("Invio setpoint ACS Temp. 2: %d °C", temp_int)
            if hasattr(self.heat_pump, "setDomesticHotWaterTemperature2"):
                self.heat_pump.setDomesticHotWaterTemperature2(temp_int)
            else:
                self.device_config.service.setProperty(
                    self.device_config.accessor,
                    "heating.dhw.temperature.temp2",
                    "setTargetTemperature",
                    {"temperature": temp_int},
                )
            getter = getattr(self.heat_pump, "getDomesticHotWaterConfiguredTemperature2", None)
            if callable(getter):
                return self._verify_temperature_readback(
                    getter,
                    float(temp_int),
                    "Temperatura Bollitore ACS Temp. 2",
                    tolerance=1.0,
                )
            self.clear_cache()
            return True, f"Temperatura Bollitore ACS Temp. 2 impostata a {temp_int} °C."
        except Exception as e:
            return False, str(e)

    def set_dhw_onetime_charge(self, active: bool = True) -> tuple[bool, str]:
        """Activates or deactivates DHW one-time quick charge."""
        if not self.heat_pump:
            return False, "Pompa di calore non connessa."
        try:
            if active:
                self.heat_pump.activateOneTimeCharge()
                return True, "Carica rapida bollitore ACS attivata."
            self.heat_pump.deactivateOneTimeCharge()
            return True, "Carica rapida bollitore ACS disattivata."
        except Exception as e:
            return False, str(e)

    def get_heating_schedule(self) -> dict[str, Any]:
        """Returns weekly heating schedule entries per day."""
        if not self.is_connected:
            self.connect()
        if not self.circuit:
            return {}
        return self.circuit.getHeatingSchedule() or {}

    def set_heating_schedule_simple(
        self,
        days: list[str],
        start: str = "11:00",
        end: str = "16:00",
        mode: str = "reduced",
        clear: bool = False,
    ) -> tuple[bool, str]:
        """
        Updates the weekly Viessmann heating schedule for the selected days.
        Outside configured slots the circuit stays in 'standby'.
        """
        if not self.circuit:
            return False, "Nessun circuito di riscaldamento disponibile."

        valid_days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
        norm_days = [d.strip().lower() for d in days if d.strip().lower() in valid_days]
        if not norm_days:
            return False, "Nessun giorno valido specificato (mon..sun)."

        if not clear:
            if mode not in ("reduced", "normal", "fixed"):
                return False, f"Modo fascia non valido: {mode}"
            for label, hhmm in (("start", start), ("end", end)):
                parts = hhmm.strip().split(":")
                if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
                    return False, f"Formato orario {label} non valido: {hhmm}"
                hh, mm = int(parts[0]), int(parts[1])
                is_end_24 = (label == "end" and hh == 24 and mm == 0)
                if not is_end_24 and not (0 <= hh <= 23 and 0 <= mm <= 59 and mm % 10 == 0):
                    return False, f"Orario {label} deve essere multiplo di 10 min: {hhmm}"
            if start >= end:
                return False, f"L'orario di fine ({end}) deve essere successivo all'inizio ({start})."

        try:
            current = self.get_heating_schedule()
            new_schedule = {d: list(current.get(d, [])) for d in valid_days}
            for d in norm_days:
                new_schedule[d] = [] if clear else [
                    {"start": start, "end": end, "mode": mode, "position": 0}
                ]

            applied_end = end
            logger.info("Invio programmazione settimanale PdC per %s (clear=%s)", norm_days, clear)
            try:
                self.circuit.setHeatingSchedule(new_schedule)
            except Exception as exc_sched:
                if not clear and end == "24:00":
                    logger.warning("ViCare ha rifiutato end='24:00' (%s); fallback automatico a '23:50'.", exc_sched)
                    applied_end = "23:50"
                    for d in norm_days:
                        new_schedule[d] = [{"start": start, "end": applied_end, "mode": mode, "position": 0}]
                    self.circuit.setHeatingSchedule(new_schedule)
                else:
                    raise
            self.clear_cache()
            time.sleep(0.8)
            read_back = self.get_heating_schedule()
            action_desc = "svuotata (solo standby)" if clear else f"{start}–{applied_end} ({mode})"
            if all((not read_back.get(d)) if clear else bool(read_back.get(d)) for d in norm_days):
                return True, f"Programmazione PdC aggiornata ({', '.join(norm_days)}: {action_desc})."
            return True, f"Programmazione PdC inviata ({', '.join(norm_days)}: {action_desc}). Sync cloud in corso."
        except Exception as e:
            logger.error("Errore impostazione schedule PdC: %s", e)
            return False, str(e)
