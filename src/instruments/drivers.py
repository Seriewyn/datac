"""VISA sessions and the supported SCPI acquisition drivers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import errno
from math import isfinite
import re
from time import monotonic, sleep
from typing import Callable, Mapping, Optional, TYPE_CHECKING

import pyvisa
from pyvisa import VisaIOError, constants

from instruments.serial_probe import FLOW_CONTROLS, SerialGuess, apply_serial_settings, probe_34970a_asrl_idn
from localization import tr

if TYPE_CHECKING:
    from acquisition.configuration import ChannelSettings, InstrumentSettings


@dataclass(frozen=True)
class ChannelSpec:
    """Describe a hardware channel and the measurement functions it supports."""
    number: int
    functions: tuple[str, ...]
    module: str = ""
    instrument_model: str = "34970A"


@dataclass
class IDN:
    """Store the manufacturer, model, serial number and firmware returned by the instrument."""
    manufacturer: str
    model: str
    serial: str
    firmware: str

    @property
    def serial_number(self) -> str:
        """Normalize the serial number for matching and treat placeholders as missing."""
        serial = self.serial.strip().casefold()
        return "" if serial in ("0", "n/a", "unknown", "none") else serial

    def matches(self, model: str, saved_idn: str) -> bool:
        """Compare the responding model and the saved serial number when it is available."""
        expected = self.parse(saved_idn).serial_number
        return self.model.casefold() == model.casefold() and (
            not expected or self.serial_number == expected
        )

    @classmethod
    def parse(cls, idn_str: str) -> "IDN":
        """Parse a comma-separated identification reply, allowing missing trailing fields."""
        # Typical: "HEWLETT-PACKARD,34970A,0,12-1-2"
        parts = [p.strip() for p in idn_str.split(",")]
        # Pad to 4 fields
        while len(parts) < 4:
            parts.append("")
        return cls(
            manufacturer=parts[0],
            model=parts[1],
            serial=parts[2],
            firmware=parts[3],
        )


# ---------------------------
# Base VISA device class
# ---------------------------

class VisaDevice:
    """
    Thin wrapper around a PyVISA resource.

    - Owns the ResourceManager + resource session.
    - Provides write/query/read primitives and common config.
    - Subclasses implement model-specific behavior (reset, etc.).
    """

    MIN_SCAN_INTERVAL = 0.0
    DEFAULT_UNIT = ""

    def __init__(
        self,
        rm: pyvisa.ResourceManager,
        resource_name: str,
        idn: Optional[IDN] = None,
        *,
        timeout_ms: int = 2000,
        read_termination: str = "\n",
        write_termination: str = "\n",
        serial_settings: Optional[SerialGuess] = None,
    ) -> None:
        """Store the VISA resource and session parameters for lazy connection."""
        self.rm = rm
        self.resource_name = resource_name
        self.idn = idn

        self.timeout_ms = timeout_ms
        self.read_termination = read_termination
        self.write_termination = write_termination
        self.serial_settings = serial_settings

        self._inst = None  # pyvisa.resources.MessageBasedResource

    @classmethod
    def serial_settings_from_config(
        cls, settings: Mapping[str, str], fallback: SerialGuess | None = None,
    ) -> SerialGuess:
        """Resolve saved serial parameters against the supplied fallback."""
        return SerialGuess.from_config(settings, fallback)

    def open(self) -> None:
        """Open the VISA session if not already open, and apply basic settings."""
        if self._inst is not None:
            return
        inst = self.rm.open_resource(self.resource_name)

        try:
            inst.timeout = self.timeout_ms
            inst.read_termination = self.read_termination
            inst.write_termination = self.write_termination
            if self.serial_settings is not None:
                apply_serial_settings(inst, self.serial_settings)
        except Exception:
            inst.close()
            raise

        self._inst = inst

    def close(self) -> None:
        """Close the VISA session safely."""
        if self._inst is not None:
            try:
                self._inst.close()
            finally:
                self._inst = None

    def __enter__(self) -> "VisaDevice":
        """Open the VISA session and return the device for a context manager."""
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Close the VISA session when leaving the context manager."""
        self.close()

    # Low-level I/O
    def write(self, cmd: str) -> None:
        """Open the session if necessary and send a command without reading a reply."""
        self.open()
        self._inst.write(cmd)

    def query(self, cmd: str) -> str:
        """Send a query and return the stripped text reply."""
        self.open()
        return self._inst.query(cmd).strip()

    # Common SCPI helpers
    def reset(self) -> None:
        """Generic SCPI reset. Subclasses can override."""
        self.write("*RST")

    def clear_status(self) -> None:
        """Clear status/event registers."""
        self.write("*CLS")

    def identify(self) -> IDN:
        """Query and parse *IDN?; caches the result."""
        s = self.query("*IDN?")
        self.idn = IDN.parse(s)
        return self.idn

    def scan_channels(self) -> tuple[tuple[ChannelSpec, ...], tuple[int, ...]]:
        """Return available scan channels and slots whose query failed."""
        return (), ()

    @classmethod
    def supports_resource(cls, resource_name: str) -> bool:
        """Report that an unknown model cannot be used for DATAC scans."""
        return False

    @classmethod
    def measurement_ranges(cls, function: str, module: str = "") -> tuple[str, ...]:
        """Return the generic range choice for an unknown instrument model."""
        return ("Auto",)

    @classmethod
    def channel_functions(cls, number: int, module: str) -> tuple[str, ...]:
        """Return an empty function list for an unknown driver."""
        return ()

    @classmethod
    def four_wire_sense_channel(cls, spec: ChannelSpec, function: str) -> int | None:
        """Return the channel reserved by a four-wire measurement, if supported."""
        return None


# ---------------------------
# Agilent / HP 34970A driver (PyVISA + ASRL)
# ---------------------------

class Agilent34970A(VisaDevice):
    """
    Driver wrapper for HP/Agilent 34970A Data Acquisition / Switch Unit.

    This class assumes SCPI over VISA (often ASRL for RS-232).
    """
    MODEL = "34970A"
    SLOT_ADDRESSES = (100, 200, 300)
    FIXED_STOP_BITS = "1"
    SCAN_FUNCTIONS = {
        "DC Volts": "VOLT:DC",
        "AC Volts": "VOLT:AC",
        "DC Current": "CURR:DC",
        "AC Current": "CURR:AC",
        "Resistance": "RES",
        "Resistance (4-wire)": "FRES",
        "Frequency": "FREQ",
        "Period": "PER",
    }
    AC_VOLTAGE_RANGES = {
        "100 mV RMS": "0.1", "1 V RMS": "1", "10 V RMS": "10",
        "100 V RMS": "100", "300 V RMS": "300",
    }
    RESISTANCE_RANGES = {
        "100 Ω": "100", "1 kΩ": "1000", "10 kΩ": "10000", "100 kΩ": "100000",
        "1 MΩ": "1000000", "10 MΩ": "10000000", "100 MΩ": "100000000",
    }
    RTD_TYPES = {"α = 0.00385": "85", "α = 0.00391": "91"}
    TEMPERATURE_FUNCTIONS = {
        "Thermocouple": "TC", "RTD (2-wire)": "RTD",
        "RTD (4-wire)": "FRTD", "Thermistor": "THER",
    }
    FIXED_RANGES = {
        "DC Volts": {"±100 mV": "0.1", "±1 V": "1", "±10 V": "10",
                     "±100 V": "100", "±300 V": "300"},
        "AC Volts": AC_VOLTAGE_RANGES,
        "DC Current": {"±10 mA": "0.01", "±100 mA": "0.1", "±1 A": "1"},
        "AC Current": {"10 mA RMS": "0.01", "100 mA RMS": "0.1", "1 A RMS": "1"},
        "Resistance": RESISTANCE_RANGES,
        "Resistance (4-wire)": RESISTANCE_RANGES,
        "Frequency": AC_VOLTAGE_RANGES,
        "Period": AC_VOLTAGE_RANGES,
        "Thermocouple": dict(zip(("Type J", "Type B", "Type E", "Type K", "Type N",
                                  "Type R", "Type S", "Type T"), "JBEKNRST")),
        "RTD (2-wire)": RTD_TYPES,
        "RTD (4-wire)": RTD_TYPES,
        "Thermistor": {"5 kΩ": "5000", "2.252 kΩ": "2252", "10 kΩ": "10000"},
        "Digital Input": {"8 bits": ""},
        "Totalizer": {"Read": "READ", "Read and reset": "RRES"},
    }
    VOLTAGE_FUNCTIONS = (
        "DC Volts", "AC Volts", "Frequency", "Period", "Resistance",
        "Thermocouple", "RTD (2-wire)", "Thermistor",
    )
    FOUR_WIRE_FUNCTIONS = ("Resistance (4-wire)", "RTD (4-wire)")
    FOUR_WIRE_PAIR_OFFSET = {"34901A": 10, "34902A": 8}
    FOUR_WIRE_FUNCTIONS_BY_MODULE = {}
    MODULE_CHANNELS = {
        "34901A": ((20, VOLTAGE_FUNCTIONS), (2, ("DC Current", "AC Current"))),
        "34902A": ((16, VOLTAGE_FUNCTIONS),),
        "34907A": ((2, ("Digital Input",)), (1, ("Totalizer",))),
        "34908A": ((40, VOLTAGE_FUNCTIONS),),
    }

    @classmethod
    def four_wire_sense_channel(cls, spec: ChannelSpec, function: str) -> int | None:
        """Resolve the sense channel using the source channel's module and position."""
        module = spec.module.upper()
        offset = cls.FOUR_WIRE_PAIR_OFFSET.get(module, 0)
        functions = cls.FOUR_WIRE_FUNCTIONS_BY_MODULE.get(module, cls.FOUR_WIRE_FUNCTIONS)
        if function in functions and 0 < spec.number % 100 <= offset:
            return spec.number + offset
        return None

    @classmethod
    def measurement_ranges(cls, function: str, module: str = "") -> tuple[str, ...]:
        """Return manual ranges or sensor types, including Auto for applicable functions."""
        fixed = tuple(cls.FIXED_RANGES.get(function, ()))
        return ("Auto", *fixed) if function in cls.SCAN_FUNCTIONS or not fixed else fixed

    @classmethod
    def channel_functions(cls, number: int, module: str) -> tuple[str, ...]:
        """Return functions for the channel group and add four-wire modes on source channels."""
        module = module.upper()
        offset = number % 100
        extra_functions = ()
        if 0 < offset <= cls.FOUR_WIRE_PAIR_OFFSET.get(module, 0):
            extra_functions = cls.FOUR_WIRE_FUNCTIONS_BY_MODULE.get(module, cls.FOUR_WIRE_FUNCTIONS)
        for count, functions in cls.MODULE_CHANNELS.get(module, ()):
            if 0 < offset <= count:
                return (*functions, *extra_functions)
            offset -= count
        return ()

    UI_CONFIG = [
        {
            "key": "baudrate",
            "label": "Baudrate",
            "choices": [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200],
            "default": 57600,
        },
        {
            "key": "data_bits",
            "label": "Data Bits",
            "choices": [7, 8],
            "default": 8,
        },
        {
            "key": "parity",
            "label": "Parity",
            "choices": ["None", "Even", "Odd"],
            "default": "None",
        },
        {
            "key": "stop_bits",
            "label": "Stop bits",
            "choices": [FIXED_STOP_BITS],
            "default": FIXED_STOP_BITS,
        },
        {
            "key": "flow_control",
            "label": "Flow control",
            "choices": list(FLOW_CONTROLS),
            "default": "XON/XOFF",
        },
    ]

    @classmethod
    def serial_settings_from_config(
        cls, settings: Mapping[str, str], fallback: SerialGuess | None = None,
    ) -> SerialGuess:
        """Apply the model's fixed stop-bit setting while resolving the serial configuration."""
        return super().serial_settings_from_config(
            {**settings, "stop_bits": cls.FIXED_STOP_BITS}, fallback,
        )

    @classmethod
    def supports_resource(cls, resource_name: str) -> bool:
        """Accept resources exposed by the legacy VISA driver."""
        return True

    def _slot_module(self, address: int) -> str:
        """Query the plug-in module model using the 34970-series slot address."""
        return IDN.parse(self.query(f"SYST:CTYPE? {address}")).model.upper()

    def scan_channels(self) -> tuple[tuple[ChannelSpec, ...], tuple[int, ...]]:
        """Discover supported channels and report slots whose identity query failed."""
        channels = []
        failed_slots = []
        with self:
            for slot in self.SLOT_ADDRESSES:
                try:
                    module = self._slot_module(slot)
                except (VisaIOError, OSError, ValueError):
                    failed_slots.append(slot)
                    continue
                count = sum(count for count, _ in self.MODULE_CHANNELS.get(module, ()))
                for number in range(slot + 1, slot + count + 1):
                    functions = self.channel_functions(number, module)
                    if functions:
                        channels.append(ChannelSpec(number, functions, module, self.MODEL))
        return tuple(channels), tuple(failed_slots)

    def reset(self) -> None:
        """
        Reset this instrument. Often useful to also clear status afterwards.
        """
        self.write("*RST")
        self.write("*CLS")

    @classmethod
    def channel_commands(cls, channel: ChannelSettings) -> tuple[str, ...]:
        """Translate a saved function and range into the corresponding SCPI writes."""
        number = channel.spec.number
        address = f"(@{number})"
        function = channel.function
        measure_range = channel.measurement_range
        if function == "Digital Input":
            return (f"CONF:DIG:BYTE {address}",)

        argument = "AUTO" if measure_range == "Auto" else cls.FIXED_RANGES[function][measure_range]
        if function == "Totalizer":
            return (f"CONF:TOT {argument},{address}",)
        if function in cls.TEMPERATURE_FUNCTIONS:
            transducer = cls.TEMPERATURE_FUNCTIONS[function]
            commands = (f"CONF:TEMP {transducer},{argument},{address}",)
            if transducer in ("RTD", "FRTD"):
                commands += (f"SENS:TEMP:TRAN:{transducer}:RES:REF 100,{address}",)
            return commands

        scpi_function = cls.SCAN_FUNCTIONS[function]
        if function in ("Frequency", "Period"):
            # CONFigure's range argument does not set the input voltage range.
            range_command = f"SENS:{scpi_function}:VOLT:RANG"
            if measure_range == "Auto":
                return (f"CONF:{scpi_function} {address}", f"{range_command}:AUTO ON,{address}")
            return (f"CONF:{scpi_function} {address}", f"{range_command}:AUTO OFF,{address}",
                    f"{range_command} {argument},{address}")
        return (f"CONF:{scpi_function} {argument},DEF,{address}",)

    def prepare_scan(self, channels: list[ChannelSettings], *, timestamps=False) -> None:
        """Validate the channels, configure their measurements and set up one triggered sweep."""
        scanned = {channel.spec.number for channel in channels}
        for channel in channels:
            channel.validate()
            if channel.function in self.FOUR_WIRE_FUNCTIONS:
                number = channel.spec.number
                sense = self.four_wire_sense_channel(channel.spec, channel.function)
                if sense is None:
                    raise ValueError(tr("Invalid channel or function for channel {channel}.", channel=number))
                if sense in scanned:
                    raise ValueError(tr("Channel {sense} is used by 4-wire channel {source}. "
                                        "Uncheck Scan for channel {sense}.", sense=sense, source=number))
        self.write("ABOR")
        self.clear_status()
        for channel in channels:
            for command in self.channel_commands(channel):
                self.write(command)
            self._check_scan_configuration(
                tr("Channel {number} ({function}, {measurement_range})", number=channel.spec.number,
                   function=tr(channel.function), measurement_range=tr(channel.measurement_range))
            )

        addresses = ",".join(str(channel.spec.number) for channel in channels)
        self.write(f"ROUT:SCAN (@{addresses})")
        self.write("TRIG:SOUR IMM")
        self.write("TRIG:COUN 1")
        self.scan_timestamps = timestamps
        if timestamps:
            self.write("FORM:READ:TIME:TYPE REL")
        self.write("FORM:READ:TIME ON" if timestamps else "FORM:READ:TIME OFF")
        self.write("FORM:READ:UNIT OFF")
        self.write("FORM:READ:ALAR OFF")
        self.write("FORM:READ:CHAN OFF")
        self._check_scan_configuration(tr("Scan list and trigger settings"))
        configured_count = int(self.query("ROUT:SCAN:SIZE?"))
        if configured_count != len(channels):
            raise ValueError(tr("Expected {count} configured channels, instrument reports {actual}.",
                                count=len(channels), actual=configured_count))

    def probe_serial_settings(self, preferred: SerialGuess | None, cancelled: Callable[[], bool]):
        """Try RS-232 configurations and return the responding identity and settings."""
        reply, settings = probe_34970a_asrl_idn(
            self.rm, self.resource_name, preferred=preferred,
            read_termination=self.read_termination, write_termination=self.write_termination,
            cancelled=cancelled,
        )
        return (IDN.parse(reply), settings) if reply and settings else (None, None)

    def _check_scan_configuration(self, setting: str) -> None:
        """Read the SCPI error queue and attach the setting that failed."""
        error = self.query("SYST:ERR?")
        if int(error.split(",", 1)[0]) != 0:
            raise ValueError(f"{setting}: {error}")

    def start_scan(self) -> None:
        """Initiate a sweep of the configured channel list."""
        self.write("INIT")

    def pause_scan(self) -> None:
        """Abort the current sweep while keeping the channel configuration."""
        self.write("ABOR")

    def stop_scan(self) -> None:
        """Abort instrument activity at the end of the session."""
        self.write("ABOR")

    def read_scan(self, expected_count: int, interrupted: Callable[[], bool]) -> tuple[list[float], list[float] | None] | None:
        """Poll the reading count and fetch one sweep unless interrupted or timed out."""
        deadline = monotonic() + 30
        while not interrupted():
            if int(self.query("DATA:POIN?")) >= expected_count:
                values = [float(value) for value in self.query("FETCh?").split(",")]
                fields = 2 if self.scan_timestamps else 1
                if len(values) != expected_count * fields:
                    raise ValueError(tr("Expected {count} readings, received {actual}.",
                                        count=expected_count, actual=len(values) // fields))
                if not self.scan_timestamps:
                    return values, None
                offsets = values[1::2]
                if (any(not isfinite(offset) or offset < 0 for offset in offsets)
                        or any(left > right for left, right in zip(offsets, offsets[1:]))):
                    raise ValueError(tr("The instrument returned invalid reading timestamps."))
                return values[::2], offsets
            if monotonic() >= deadline:
                raise TimeoutError(tr("{model} did not complete the scan within 30 seconds.", model=self.MODEL))
            sleep(0.05)
        return None


class Keysight34972A(Agilent34970A):
    """34970-series SCPI scanner with USB and LAN instead of RS-232."""

    MODEL = "34972A"
    UI_CONFIG = []

    @classmethod
    def supports_resource(cls, resource_name: str) -> bool:
        """Accept VISA USB and TCP/IP resources for this model."""
        return resource_name.upper().startswith(("USB", "TCPIP"))

    def prepare_scan(self, channels: list[ChannelSettings], *, timestamps=False) -> None:
        """Check saved channels against installed modules before applying the shared scan sequence."""
        modules = {}
        for channel in channels:
            number = channel.spec.number
            slot = number // 100 * 100
            if slot not in self.SLOT_ADDRESSES:
                raise ValueError(tr("Invalid channel or function for channel {channel}.", channel=number))
            if slot not in modules:
                modules[slot] = self._slot_module(slot)
            module = modules[slot]
            if ((channel.spec.module and channel.spec.module.upper() != module)
                    or channel.function not in self.channel_functions(number, module)
                    or channel.measurement_range not in self.measurement_ranges(channel.function, module)):
                raise ValueError(tr("Channel {channel} does not match the installed module ({module}).",
                                    channel=number, module=module or "—"))
        super().prepare_scan(channels, timestamps=timestamps)


class KeysightDAQ970A(Keysight34972A):
    """DAQ970A multiplexer scan mode and DAQM907A measurements."""

    MODEL = "DAQ970A"
    SCAN_FUNCTIONS = {**Agilent34970A.SCAN_FUNCTIONS, "Capacitance": "CAP"}
    RTD_TYPES = {"Pt100 (α = 0.00385)": "100", "Pt1000 (α = 0.00385)": "1000"}
    TEMPERATURE_FUNCTIONS = {
        **Agilent34970A.TEMPERATURE_FUNCTIONS, "Thermistor (4-wire)": "FTHER",
    }
    FIXED_RANGES = {
        **Agilent34970A.FIXED_RANGES,
        "DC Current": {
            "±1 µA": "1e-6", "±10 µA": "1e-5", "±100 µA": "1e-4", "±1 mA": "1e-3",
            **Agilent34970A.FIXED_RANGES["DC Current"],
        },
        "AC Current": {
            "100 µA RMS": "1e-4", "1 mA RMS": "1e-3",
            **Agilent34970A.FIXED_RANGES["AC Current"],
        },
        "Resistance": {**Agilent34970A.RESISTANCE_RANGES, "1 GΩ": "1e9"},
        "Resistance (4-wire)": {**Agilent34970A.RESISTANCE_RANGES, "1 GΩ": "1e9"},
        "RTD (2-wire)": RTD_TYPES,
        "RTD (4-wire)": RTD_TYPES,
        "Thermistor (4-wire)": Agilent34970A.FIXED_RANGES["Thermistor"],
        "Capacitance": {
            "1 nF": "1e-9", "10 nF": "1e-8", "100 nF": "1e-7",
            "1 µF": "1e-6", "10 µF": "1e-5", "100 µF": "1e-4",
        },
        "Diode": {"1 V DC": ""},
        "DAC sense": {"Fixed": ""},
    }
    BASIC_MUX = ("DC Volts", "AC Volts", "Frequency", "Period", "Resistance")
    COMMON_MUX = (*BASIC_MUX, "RTD (2-wire)", "Thermistor", "Diode", "Capacitance")
    FOUR_WIRE_FUNCTIONS = (
        "Resistance (4-wire)", "RTD (4-wire)", "Thermistor (4-wire)",
    )
    FOUR_WIRE_PAIR_OFFSET = {"DAQM900A": 10, "DAQM901A": 10, "DAQM902A": 8, "DAQM910A": 10}
    FOUR_WIRE_FUNCTIONS_BY_MODULE = {"DAQM900A": ("Resistance (4-wire)",)}
    MODULE_CHANNELS = {
        "DAQM900A": ((20, (*BASIC_MUX, "Thermocouple")),),
        "DAQM901A": ((20, (*COMMON_MUX, "Thermocouple")), (2, ("DC Current", "AC Current"))),
        "DAQM902A": ((16, (*COMMON_MUX, "Thermocouple")),),
        "DAQM907A": ((2, ("Digital Input",)), (1, ("Totalizer",)), (2, ()), (2, ("DAC sense",))),
        "DAQM908A": ((40, COMMON_MUX),),
        "DAQM910A": ((20, (*COMMON_MUX, "Thermocouple")),),
    }

    def _slot_module(self, address: int) -> str:
        """Convert a channel block address to the DAQ970A slot number before querying."""
        return super()._slot_module(address // 100)

    @classmethod
    def measurement_ranges(cls, function: str, module: str = "") -> tuple[str, ...]:
        """Apply module-specific limits to the DAQ970A measurement choices."""
        ranges = super().measurement_ranges(function, module)
        if module.upper() == "DAQM900A" and function in ("Resistance", "Resistance (4-wire)"):
            return ranges[:6]  # Keysight specifies this module up to 1 MΩ.
        return ranges

    @classmethod
    def channel_commands(cls, channel: ChannelSettings) -> tuple[str, ...]:
        """Use the DAQ970A sensor syntax and handle diode and DAC sense measurements."""
        address = f"(@{channel.spec.number})"
        function = channel.function
        if function in cls.TEMPERATURE_FUNCTIONS:
            transducer = cls.TEMPERATURE_FUNCTIONS[function]
            argument = cls.FIXED_RANGES[function][channel.measurement_range]
            # The DAQ970A takes R0 rather than the 34970-series alpha code for RTDs.
            return (f"CONF:TEMP:{transducer} {argument},{address}",)
        if function == "Diode":
            return (f"CONF:DIOD {address}",)
        if function == "DAC sense":
            return (f"CONF:DAC:SENS {address}",)
        return super().channel_commands(channel)


class MKT50(VisaDevice):
    """Read both Pt100 channels from the Anton Paar MKT 50 over RS-232."""

    MODEL = "MKT50"
    DEFAULT_UNIT = "°C"
    MIN_SCAN_INTERVAL = 1.44
    SERIAL_DEFAULT = SerialGuess(9600, 8, constants.Parity.none, flow_control=constants.ControlFlow.none)
    UI_CONFIG = [
        {"key": "baudrate", "label": "Baudrate",
         "choices": [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200], "default": 9600},
        {"key": "data_bits", "label": "Data Bits", "choices": [7, 8], "default": 8},
        {"key": "parity", "label": "Parity", "choices": ["None", "Even", "Odd"], "default": "None"},
        {"key": "stop_bits", "label": "Stop bits", "choices": ["1", "2"], "default": "1"},
        {"key": "flow_control", "label": "Flow control", "choices": ["None"], "default": "None"},
    ]

    def __init__(self, rm, resource_name, idn=None, *, timeout_ms=2000,
                 read_termination="\r\n", write_termination="\r", serial_settings=None):
        # Discovery also supplies its generic VISA terminators. This protocol has fixed ones.
        super().__init__(rm, resource_name, idn, timeout_ms=timeout_ms,
                         read_termination="\r\n", write_termination="\r",
                         serial_settings=serial_settings or self.SERIAL_DEFAULT)

    @classmethod
    def serial_settings_from_config(cls, settings, fallback=None):
        return SerialGuess.from_config({**settings, "flow_control": "None"}, fallback or cls.SERIAL_DEFAULT)

    @classmethod
    def supports_resource(cls, resource_name):
        return resource_name.upper().startswith("ASRL")

    @classmethod
    def channel_functions(cls, number, module):
        return ("Temperature",) if number in (1, 2) else ()

    def scan_channels(self):
        return tuple(ChannelSpec(number, self.channel_functions(number, ""), "", self.MODEL)
                     for number in (1, 2)), ()

    def _read_reply(self, command, line_count, check_header):
        """Read a documented reply within one deadline for the whole block."""
        self.write(command)
        deadline = monotonic() + self.timeout_ms / 1000
        lines = []
        try:
            for _ in range(line_count):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError(tr("The MKT 50 response was incomplete."))
                self._inst.timeout = max(1, int(remaining * 1000))
                line = self._inst.read().strip()
                if not lines:
                    check_header(line)
                lines.append(line)
        finally:
            self._inst.timeout = self.timeout_ms
        return lines

    def identify(self):
        def check_header(line):
            if not re.fullmatch(r"MKT[ -]?50\s+Status", line, re.IGNORECASE):
                raise OSError(tr("The serial port did not return an MKT 50 status response."))

        lines = self._read_reply("GET STATUS", 5, check_header)
        serial = next((line.partition(":")[2].strip() for line in lines if line.upper().startswith("S/N:")), "")
        if not serial:
            raise OSError(tr("The MKT 50 status response has no serial number."))
        self.idn = IDN("Anton Paar", self.MODEL, serial, "")
        return self.idn

    def probe_serial_settings(self, preferred, cancelled):
        """Try saved settings and the two common baud rates for this instrument."""
        configurations = [self.SERIAL_DEFAULT, self.serial_settings_from_config({"baudrate": 115200})]
        if preferred is not None:
            configurations.insert(0, self.serial_settings_from_config({}, preferred))
        for settings in dict.fromkeys(configurations):
            if cancelled():
                break
            try:
                with MKT50(self.rm, self.resource_name, timeout_ms=min(500, self.timeout_ms),
                           serial_settings=settings) as probe:
                    return probe.identify(), settings
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EPERM):
                    raise PermissionError(exc.errno, exc.strerror or str(exc), self.resource_name) from exc
            except (VisaIOError, ValueError):
                continue
        return None, None

    def prepare_scan(self, channels, *, timestamps=False):
        """Select which values to keep from the read-only, two-channel reply."""
        if any(channel.function not in self.channel_functions(channel.spec.number, "") for channel in channels):
            raise ValueError(tr("The MKT 50 only supports temperature on channels 1 and 2."))
        self.scan_numbers = [channel.spec.number for channel in channels]
        self.scan_timestamps = timestamps

    def start_scan(self):
        """The instrument measures continuously and GET DATA retrieves its latest readings."""

    def pause_scan(self):
        """Pause requests on the DATAC side."""

    def stop_scan(self):
        """End requests on the DATAC side."""

    @staticmethod
    def _temperature(payload):
        if payload.casefold() == "not valid":
            return float("nan")
        try:
            reading, unit = payload.split()
            value = float(reading)
            unit = unit.upper().lstrip("°*")
            if isfinite(value):
                if unit == "C":
                    return value
                if unit == "K":
                    return value - 273.15
                if unit == "F":
                    return (value - 32) * 5 / 9
        except ValueError:
            pass
        raise ValueError(tr("The MKT 50 returned an invalid temperature field."))

    def read_scan(self, expected_count, interrupted):
        if interrupted():
            return None

        def check_header(line):
            try:
                datetime.strptime(line, "%d.%m.%y %H:%M:%S")
            except ValueError as exc:
                raise ValueError(tr("The MKT 50 did not return measurements. Check that it is in measuring mode.")) from exc

        lines = self._read_reply("GET DATA", 7, check_header)
        if interrupted():
            return None
        fields = {}
        for line in lines[1:]:
            key, separator, payload = line.partition("=")
            key = key.strip().upper()
            if separator and key in ("T1", "T2"):
                if key in fields:
                    raise ValueError(tr("The MKT 50 returned duplicate temperature fields."))
                fields[key] = self._temperature(payload.strip())
        if len(fields) != 2 or len(self.scan_numbers) != expected_count:
            raise ValueError(tr("The MKT 50 response was incomplete."))
        values = [fields[f"T{number}"] for number in self.scan_numbers]
        # GET DATA supplies one timestamp for both channels.
        return values, [0.0] * len(values) if self.scan_timestamps else None

    def reset(self):
        """The read-only driver does not send reset commands."""
        raise NotImplementedError(tr("The MKT 50 driver only supports reading measurements."))


# ---------------------------
# Device factory
# ---------------------------

SCAN_DRIVERS = {
    driver.MODEL: driver for driver in (Agilent34970A, Keysight34972A, KeysightDAQ970A, MKT50)
}


def device_class_for_model(model: str) -> type[VisaDevice]:
    """Resolve the model name to a registered driver or the generic VISA wrapper."""
    return SCAN_DRIVERS.get(model.upper(), VisaDevice)


def scan_device(instrument: InstrumentSettings) -> VisaDevice:
    """Create a scanner for a saved VISA resource with serial settings only when applicable."""
    driver = device_class_for_model(instrument.model)
    if not driver.supports_resource(instrument.port):
        raise ValueError(tr("Scanning is unavailable for {model} on {port}.",
                            model=instrument.model, port=instrument.port))
    settings = None
    if instrument.port.upper().startswith("ASRL"):
        settings = driver.serial_settings_from_config(instrument.serial)
    backend = "@py" if driver is MKT50 or instrument.port.upper().startswith("ASRL/") else ""
    return driver(pyvisa.ResourceManager(backend), instrument.port,
                  timeout_ms=2_000, serial_settings=settings)


def device_from_idn(rm: pyvisa.ResourceManager, resource_name: str,
                    idn: IDN, **kwargs) -> VisaDevice:
    """Instantiate the driver corresponding to the identification response."""
    return device_class_for_model(idn.model)(rm, resource_name, idn=idn, **kwargs)
