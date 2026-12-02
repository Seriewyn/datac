"""Compatibility imports and entry point for the VISA discovery command."""

from instruments.device_manager import DeviceManager, main
from instruments.drivers import (
    Agilent34970A, ChannelSpec, IDN, Keysight34972A, KeysightDAQ970A, VisaDevice,
    device_class_for_model, device_from_idn, scan_device,
)


if __name__ == "__main__":
    main()
