"""Enumerate and identify VISA devices, then select the matching driver."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import os
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional

import pyvisa
from pyvisa import VisaIOError

from instruments.drivers import IDN, MKT50, VisaDevice, device_from_idn
from instruments.serial_probe import SerialGuess, probe_34970a_asrl_idn
from localization import tr

logger = logging.getLogger(__name__)


def _is_unused_uart(resource_name: str) -> bool:
    """Identify Linux ttyS placeholders that have no physical UART."""
    prefix = "ASRL/dev/ttyS"
    if not resource_name.startswith(prefix):
        return False
    index = resource_name[len(prefix):].partition("::")[0]
    if not index.isdecimal():
        return False
    try:
        # Linux exposes placeholder ttyS devices with UART type PORT_UNKNOWN (0).
        return Path(f"/sys/class/tty/ttyS{index}/type").read_text().strip() == "0"
    except OSError:
        return False

class DeviceManager:
    """
    Owns:
      - the ResourceManager (VISA backend)
      - the discovered/registered device objects
      - convenience operations (discover, add/remove, lookup, reset_all)

    Key idea:
      - Keep exactly one device instance per VISA resource name.
    """

    def __init__(
        self,
        *,
        visa_backend: Optional[str] = None,
        probe_timeout_ms: int = 1500,
        serial_probe_timeout_ms: int = 200,
        session_timeout_ms: int = 3000,
        read_termination: str = "\n",
        write_termination: str = "\n",
    ) -> None:
        """Create the VISA manager and initialize resource discovery caches."""
        self.rm = pyvisa.ResourceManager(visa_backend) if visa_backend else pyvisa.ResourceManager()
        self._visa_backend = visa_backend
        self._serial_rm = None
        self._serial_resources: set[str] = set()

        self.probe_timeout_ms = probe_timeout_ms
        self.serial_probe_timeout_ms = min(probe_timeout_ms, serial_probe_timeout_ms)
        self.session_timeout_ms = session_timeout_ms
        self.read_termination = read_termination
        self.write_termination = write_termination

        # Store by VISA resource name to avoid duplicates
        self._devices: Dict[str, VisaDevice] = {}

        self._serial_guess: dict[str, SerialGuess] = {}

    # ---- basic container API ----

    @property
    def devices(self) -> List[VisaDevice]:
        """Return a snapshot of the registered device objects."""
        return list(self._devices.values())

    def add_device(self, device: VisaDevice) -> None:
        """Register an already-created device (must have unique resource_name)."""
        self._devices[device.resource_name] = device

    def remove_device(self, resource_name: str, *, close: bool = True) -> None:
        """Remove a device by its VISA resource name."""
        dev = self._devices.pop(resource_name, None)
        self._serial_guess.pop(resource_name, None)
        if dev and close:
            dev.close()

    def get(self, resource_name: str) -> Optional[VisaDevice]:
        """Return the registered device at a VISA resource, if any."""
        return self._devices.get(resource_name)

    def clear(self, *, close: bool = True) -> None:
        """Remove all devices."""
        if close:
            for d in self._devices.values():
                try:
                    d.close()
                except Exception:
                    pass
        self._devices.clear()
        self._serial_guess.clear()

    # ---- discovery / probing ----

    def list_resources(self, *, serial_only: bool = False) -> tuple[str, ...]:
        """Enumerate VISA and local serial resources and skip unused Linux UART placeholders."""
        resources = ()
        if not serial_only:
            try:
                resources = self.rm.list_resources()
            except (VisaIOError, OSError) as exc:
                # With pyvisa-py, a failing network interface can abort the entire list.
                logger.debug("VISA resource listing failed: %s", exc)

        self._serial_resources.clear()
        if self._visa_backend and self._visa_backend != "@py":
            if serial_only:
                raise ValueError("Serial-only enumeration requires the @py backend")
            return resources

        try:
            from serial.tools.list_ports import comports
            ports = comports()
        except (ImportError, OSError):
            return resources

        # Use the OS device path even when VISA did not enumerate the adapter.
        serial_resources = {
            f"ASRL{port.device[3:] if os.name == 'nt' else port.device}::INSTR"
            for port in ports
        }
        missing = serial_resources.difference(resources)
        if missing:
            try:
                if self._visa_backend == "@py":
                    self._serial_rm = self.rm
                elif self._serial_rm is None:
                    self._serial_rm = pyvisa.ResourceManager("@py")
            except (ValueError, OSError):
                return resources
            self._serial_resources = missing

        return tuple(
            resource for resource in (*resources, *sorted(missing))
            if not _is_unused_uart(resource)
        )

    def _manager_for(self, resource_name: str) -> pyvisa.ResourceManager:
        """Choose the backend that can open the detected VISA resource."""
        if resource_name in self._serial_resources:
            return self._serial_rm
        device = self._devices.get(resource_name)
        return device.rm if device is not None else self.rm

    def probe_idn(self, resource_name: str,
                  selection_query: str = "*IDN?") -> Optional[IDN]:
        """Identify a resource using direct VISA I/O or the serial probe."""
        inst = None
        rm = self._manager_for(resource_name)
        try:
            if resource_name.upper().startswith("ASRL"):
                preferred = self._serial_guess.get(resource_name)
                if selection_query == "*IDN?":
                    thermometer = MKT50(rm, resource_name, timeout_ms=self.probe_timeout_ms)
                    thermometer_id, settings = thermometer.probe_serial_settings(preferred, lambda: False)
                    if thermometer_id is not None:
                        self._serial_guess[resource_name] = settings
                        return thermometer_id
                idn_str, guess = probe_34970a_asrl_idn(
                    rm,
                    resource_name,
                    preferred=preferred,
                    read_termination=self.read_termination,
                    write_termination=self.write_termination,
                    timeout_ms=self.serial_probe_timeout_ms,
                    selection_query=selection_query,
                )
                if idn_str is None or guess is None:
                    return None

                self._serial_guess[resource_name] = guess

                return IDN.parse(idn_str)

            inst = rm.open_resource(resource_name, open_timeout=self.probe_timeout_ms)
            inst.timeout = self.probe_timeout_ms
            inst.read_termination = self.read_termination
            inst.write_termination = self.write_termination

            s = inst.query(selection_query).strip()
            if not s:
                return None
            idn = IDN.parse(s)
            return idn if idn.manufacturer and idn.model else None

        except PermissionError:
            raise
        except (VisaIOError, ValueError, OSError):
            return None
        finally:
            if inst is not None:
                try:
                    inst.close()
                except Exception:
                    pass


    def discover(
        self,
        *,
        selection_query: str = "*IDN?",
        resources: Optional[Iterable[str]] = None,
        refresh_existing: bool = False,
        preferred_serial_settings: Optional[Mapping[str, SerialGuess]] = None,
        on_device: Optional[Callable[[VisaDevice], None]] = None,
    ) -> List[VisaDevice]:
        """
        Discover instruments and register them.
        - resources: optional explicit VISA addresses (may be absent from enumeration)
        - refresh_existing: if True, re-probe already-known resources
        - preferred_serial_settings: try these settings first on the listed serial ports

        - on_device: called as soon as each device is registered

        Returns the list of devices newly added (or refreshed).
        """
        to_probe = [
            res for res in dict.fromkeys(self.list_resources() if resources is None else resources)
            if refresh_existing or res not in self._devices
        ]
        if not to_probe:
            return []

        if preferred_serial_settings:
            self._serial_guess.update(
                (res, preferred_serial_settings[res])
                for res in to_probe if res in preferred_serial_settings
            )

        found: dict[str, VisaDevice] = {}
        denied: list[PermissionError] = []
        with ThreadPoolExecutor(max_workers=min(8, len(to_probe))) as pool:
            futures = {
                pool.submit(self.probe_idn, res, selection_query=selection_query): res
                for res in to_probe
            }
            for future in as_completed(futures):
                res = futures[future]
                try:
                    idn = future.result()
                except PermissionError as exc:
                    denied.append(exc)
                    continue
                if idn is None:
                    continue

                dev = device_from_idn(
                    self._manager_for(res),
                    res,
                    idn,
                    timeout_ms=self.session_timeout_ms,
                    read_termination=self.read_termination,
                    write_termination=self.write_termination,
                    serial_settings=self._serial_guess.get(res),
                )
                previous = self._devices.get(res)
                if previous is not None:
                    previous.close()
                self._devices[res] = dev
                found[res] = dev
                if on_device is not None:
                    on_device(dev)

        if denied and not found:
            ports = ", ".join(str(exc.filename or exc) for exc in denied)
            raise PermissionError(tr("Serial port access denied: {ports}", ports=ports)) from denied[0]
        return [found[res] for res in to_probe if res in found]

    def prune_disconnected(self) -> List[str]:
        """
        Remove devices whose resource no longer appears in rm.list_resources().
        Returns the list of removed resource names.
        """
        current = set(self.list_resources())
        known = set(self._devices.keys())
        missing = sorted(known - current)

        for res in missing:
            self.remove_device(res, close=True)

        return missing

    # ---- operations over devices ----

    def reset_all(self) -> Dict[str, str]:
        """
        Reset all registered devices.
        Returns a dict {resource_name: "OK" or error string}
        """
        results: Dict[str, str] = {}
        for dev in self._devices.values():
            try:
                with dev:
                    # Ensure we have IDN cached (nice for logging)
                    if dev.idn is None:
                        dev.identify()
                    dev.reset()
                results[dev.resource_name] = "OK"
            except Exception as e:
                results[dev.resource_name] = f"{type(e).__name__}: {e}"
        return results

    def close(self) -> None:
        """Close all sessions and the manager (safe to call)."""
        self.clear(close=True)
        if self._serial_rm is not None and self._serial_rm is not self.rm:
            self._serial_rm.close()
        try:
            self.rm.close()
        except Exception:
            pass


# ---------------------------
# Testing devices detection
# ---------------------------

def main():
    """Run the VISA discovery diagnostic from the command line."""
    import argparse
    from time import perf_counter

    parser = argparse.ArgumentParser(description="Detect VISA instruments.")
    parser.add_argument("resources", nargs="*", help="VISA addresses to probe directly")
    parser.add_argument("--backend", help="VISA backend, e.g. @py")
    parser.add_argument("--serial-only", action="store_true",
                        help="Enumerate local serial ports directly using @py")
    parser.add_argument("--timing", action="store_true", help="Show serial probe timings")
    args = parser.parse_args()
    if args.serial_only and (args.resources or args.backend not in (None, "@py")):
        parser.error("--serial-only takes no explicit addresses and requires @py")
    if args.timing:
        logging.basicConfig(level=logging.WARNING, format="%(message)s")
        logging.getLogger("serial_probe").setLevel(logging.DEBUG)

    started = perf_counter()
    dm = DeviceManager(visa_backend="@py" if args.serial_only else args.backend)
    try:
        resources = args.resources or dm.list_resources(serial_only=args.serial_only)
        print(f"Resources ready after {perf_counter() - started:.2f} s: {', '.join(resources)}",
              flush=True)

        def print_device(device: VisaDevice) -> None:
            """Print a newly detected instrument and the elapsed discovery time."""
            elapsed = perf_counter() - started
            print(f" - {device.resource_name}: {device.idn} ({elapsed:.2f} s)", flush=True)

        print("Detected devices:", flush=True)
        dm.discover(resources=resources, on_device=print_device)
        print(f"Discovery finished after {perf_counter() - started:.2f} s", flush=True)
    except PermissionError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        dm.close()


if __name__ == "__main__":
    main()
