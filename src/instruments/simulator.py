"""Simulate a 34972A scanner with a 34901A multiplexer."""

from math import sin, tau
from random import gauss
from time import monotonic, sleep

from instruments.drivers import IDN, Keysight34972A


class SimulatedScanner(Keysight34972A):
    """Provide the scanner interface without opening a VISA session."""

    def __init__(self, number=1):
        # Use a reserved domain and a stable identity so configurations can be reopened.
        suffix = "" if number == 1 else f"-{number}"
        super().__init__(None, f"TCPIP0::datac-simulator{suffix}.invalid::inst0::INSTR",
                         IDN("DATAC Simulator", self.MODEL, f"SIM{number:03d}", "1.0"))
        self.phase_offset = (number - 1) * 0.7
        self.signals = []
        self.started_at = 0.0

    @classmethod
    def connected(cls, count):
        """Create the scanners present in a simulation of the given size."""
        return (cls(number) for number in range(1, count + 1))

    def open(self):
        """There is no physical connection to open."""

    def close(self):
        """There is no physical connection to close."""

    def identify(self):
        return self.idn

    def _slot_module(self, address):
        return "34901A" if address == 100 else ""

    def prepare_scan(self, channels, *, timestamps=False):
        self.scan_timestamps = timestamps
        self.signals = []
        for channel in channels:
            function = channel.function
            if function in self.TEMPERATURE_FUNCTIONS:
                center, amplitude = 23.0, 2.0
            elif function == "Frequency":
                center, amplitude = 50.0, 1.0
            elif function == "Period":
                center, amplitude = 0.02, 0.0004
            else:
                defaults = {"AC Current": 0.1, "DC Current": 0.1,
                            "Resistance": 1000.0, "Resistance (4-wire)": 1000.0}
                ranges = self.FIXED_RANGES[function]
                full_scale = float(ranges.get(channel.measurement_range, defaults.get(function, 10.0)))
                center, amplitude = 0.5 * full_scale, 0.2 * full_scale
            self.signals.append((channel.spec.number, center, amplitude))
        self.started_at = monotonic()

    def start_scan(self):
        """The simulator makes a sweep available immediately."""

    def pause_scan(self):
        """The acquisition worker controls when sweeps are read."""

    def stop_scan(self):
        self.signals.clear()

    def read_scan(self, expected_count, interrupted):
        if interrupted():
            return None
        if expected_count != len(self.signals):
            raise ValueError("The simulated sweep does not match the configured channels.")
        started = monotonic()
        values = []
        offsets = [] if self.scan_timestamps else None
        for number, center, amplitude in self.signals:
            if offsets is not None:
                if interrupted():
                    return None
                sleep(0.001)
            measured = monotonic() if offsets is not None else started
            phase = tau * (measured - self.started_at) / 15 + self.phase_offset
            values.append(center + amplitude * (sin(phase + number * 0.5) + gauss(0, 0.08)))
            if offsets is not None:
                offsets.append(measured - started)
        return values, offsets
