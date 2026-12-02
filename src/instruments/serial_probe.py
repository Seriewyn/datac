from __future__ import annotations

import errno
import logging
import time
from dataclasses import dataclass, replace
from typing import Callable, Optional, Iterable, Tuple, List, Mapping

import pyvisa
from pyvisa import VisaIOError, constants

from localization import tr

logger = logging.getLogger(__name__)

FLOW_CONTROLS = {
    "None": constants.ControlFlow.none,
    "XON/XOFF": constants.ControlFlow.xon_xoff,
    "RTS/CTS": constants.ControlFlow.rts_cts,
    "DTR/DSR": constants.ControlFlow.dtr_dsr,
}
_FLOW_CONTROL_BY_NAME = {name.casefold(): value for name, value in FLOW_CONTROLS.items()}
STOP_BITS = {
    "1": constants.StopBits.one,
    "1.5": constants.StopBits.one_and_a_half,
    "2": constants.StopBits.two,
}


@dataclass(frozen=True)
class SerialGuess:
    """Represent the VISA settings needed to open one RS-232 session."""
    baud_rate: int
    data_bits: int
    parity: constants.Parity
    stop_bits: constants.StopBits = constants.StopBits.one  # 34970A: 1 stop bit
    flow_control: constants.ControlFlow = constants.ControlFlow.xon_xoff

    @classmethod
    def from_cache(cls, values):
        """Decode the five serial fields persisted by QSettings."""
        if not isinstance(values, list) or len(values) != 5:
            return None
        try:
            baud, bits, parity, stop, flow = map(int, values)
            if baud > 0 and 5 <= bits <= 8:
                return cls(baud, bits, constants.Parity(parity),
                           constants.StopBits(stop), constants.ControlFlow(flow))
        except (ValueError, TypeError):
            return None
        return None

    def as_config(self) -> dict[str, int | str]:
        """Convert VISA constants to the stable values used in configuration files."""
        stop = next(label for label, value in STOP_BITS.items() if value == self.stop_bits)
        flow = next(label for label, value in FLOW_CONTROLS.items() if value == self.flow_control)
        return {
            "baudrate": self.baud_rate,
            "data_bits": self.data_bits,
            "parity": self.parity.name.capitalize(),
            "stop_bits": stop,
            "flow_control": flow,
        }

    def describe(self) -> str:
        """Format the serial settings in the current interface language."""
        settings = self.as_config()
        return tr("{baud} baud, {bits} data bits, {parity}, {stop} stop bit(s), {flow}",
                  baud=self.baud_rate, bits=self.data_bits, parity=tr(str(settings["parity"])),
                  stop=settings["stop_bits"], flow=tr(str(settings["flow_control"])))

    def differences_from(self, detected: SerialGuess) -> list[str]:
        """List changed values as detected-to-selected settings for display."""
        stops = {value: label for label, value in STOP_BITS.items()}
        flows = {value: label for label, value in FLOW_CONTROLS.items()}
        fields = (
            ("Baudrate", self.baud_rate, detected.baud_rate),
            ("Data bits", self.data_bits, detected.data_bits),
            ("Parity", self.parity.name.capitalize(), detected.parity.name.capitalize()),
            ("Stop bits", stops[self.stop_bits], stops[detected.stop_bits]),
            ("Flow control", flows[self.flow_control], flows[detected.flow_control]),
        )
        return [f"{tr(label)}: {tr(str(actual))} → {tr(str(expected))}"
                for label, expected, actual in fields if expected != actual]

    @classmethod
    def from_config(cls, settings: Mapping[str, str], fallback: SerialGuess | None = None):
        """Resolve saved field values, filling missing values from defaults or a detected configuration."""
        fallback = fallback or cls(57600, 8, constants.Parity.none)
        parity = settings.get("parity")
        stop_bits = settings.get("stop_bits")
        flow = settings.get("flow_control")
        return cls(
            int(settings.get("baudrate") or fallback.baud_rate),
            int(settings.get("data_bits") or fallback.data_bits),
            constants.Parity[parity.lower()] if parity else fallback.parity,
            STOP_BITS[stop_bits] if stop_bits else fallback.stop_bits,
            _FLOW_CONTROL_BY_NAME[flow.casefold()] if flow else fallback.flow_control,
        )


def _looks_like_idn(s: str) -> bool:
    # On accepte des IDN qui ressemblent à "A,B,C,D"
    """Check that a reply begins with printable manufacturer and model fields."""
    if not s:
        return False
    parts = [p.strip() for p in s.split(",")]
    return len(parts) >= 2 and all(p and p.isascii() and p.isprintable() for p in parts[:2])


def apply_serial_settings(inst, guess: SerialGuess) -> None:
    """
    Configure les attributs serial si le backend les expose.
    (NI-VISA et pyvisa-py les exposent généralement.)
    """
    # Tous les backends n'exposent pas tous les attributs => hasattr
    if hasattr(inst, "baud_rate"):
        inst.baud_rate = guess.baud_rate
    if hasattr(inst, "parity"):
        inst.parity = guess.parity
    if hasattr(inst, "data_bits"):
        inst.data_bits = guess.data_bits
    if hasattr(inst, "stop_bits"):
        inst.stop_bits = guess.stop_bits
    if hasattr(inst, "flow_control"):
        inst.flow_control = guess.flow_control

def probe_34970a_asrl_idn(
    rm: pyvisa.ResourceManager,
    resource_name: str,
    *,
    preferred: Optional[SerialGuess] = None,
    read_termination: str = "\n",
    write_termination: str = "\n",
    timeout_ms: int = 200,
    settle_delay_s: float = 0.01,
    extra_baud_rates: Optional[Iterable[int]] = None,
    selection_query: str = "*IDN?",
    cancelled: Optional[Callable[[], bool]] = None,
) -> Tuple[Optional[str], Optional[SerialGuess]]:
    """Probe supported serial settings until a 34970A replies or probing is cancelled."""
    if not resource_name.upper().startswith("ASRL"):
        raise ValueError("probe_34970a_asrl_idn() ne s'applique qu'aux ressources ASRL")

    baud_priority = [57600, 9600, 115200, 19200, 38400, 4800, 2400, 1200]
    if extra_baud_rates:
        for b in extra_baud_rates:
            if b not in baud_priority:
                baud_priority.append(b)

    frames = [
        (8, constants.Parity.none),  # 8N1
        (7, constants.Parity.even),  # 7E1
        (7, constants.Parity.odd),   # 7O1
    ]

    guesses: List[SerialGuess] = [
        SerialGuess(baud_rate=b, data_bits=db, parity=par)
        for b in baud_priority
        for (db, par) in frames
    ]

    # Mettre le preferred en premier, sans duplication
    if preferred is not None:
        preferred = replace(preferred, stop_bits=constants.StopBits.one)
        guesses = [preferred] + [g for g in guesses if g != preferred]

    started = time.perf_counter()
    close_started = None
    try:
        with rm.open_resource(resource_name) as inst:
            logger.debug("%s opened in %.3f s", resource_name, time.perf_counter() - started)
            inst.read_termination = read_termination
            inst.write_termination = write_termination
            for guess in guesses:
                if cancelled is not None and cancelled():
                    break
                attempt_started = time.perf_counter()
                try:
                    apply_serial_settings(inst, guess)
                    # Allow time to receive a full reply at the lowest baud rates.
                    inst.timeout = max(timeout_ms, 600_000 // guess.baud_rate)
                    if settle_delay_s:
                        time.sleep(settle_delay_s)
                    try:
                        inst.flush(constants.BufferOperation.discard_read_buffer)
                    except NotImplementedError:
                        pass
                    except VisaIOError as exc:
                        if exc.error_code != constants.StatusCode.error_nonsupported_operation:
                            raise
                    reply = inst.query(selection_query).strip()
                    if _looks_like_idn(reply):
                        close_started = time.perf_counter()
                        return reply, guess
                except (VisaIOError, OSError, ValueError):
                    pass
                finally:
                    logger.debug(
                        "%s %d baud, %d bits, %s: %.3f s",
                        resource_name, guess.baud_rate, guess.data_bits, guess.parity.name,
                        time.perf_counter() - attempt_started,
                    )

                # A failed query may leave bytes queued when flow control pauses
                # transmission. Drop them before switching framing or closing.
                try:
                    inst.flush(constants.BufferOperation.discard_transmit_buffer)
                except (NotImplementedError, VisaIOError, OSError, ValueError) as exc:
                    logger.debug("%s could not discard pending output: %s", resource_name, exc)
            close_started = time.perf_counter()
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM):
            raise PermissionError(exc.errno, exc.strerror or str(exc), resource_name) from exc
    except (VisaIOError, ValueError):
        pass
    finally:
        if close_started is not None:
            logger.debug(
                "%s closed in %.3f s", resource_name, time.perf_counter() - close_started,
            )

    return None, None
