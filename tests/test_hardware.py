"""Checks against the owner's real CANable on COM21. Run with: pytest -m hardware"""

import pytest

from buslens.bus.canable import CanableDriver

pytestmark = pytest.mark.hardware


def test_real_canable_listen_only():
    drv = CanableDriver()
    devs = [d for d in drv.list_devices() if d.port == "COM21"]
    assert devs and devs[0].firmware.startswith("CANable 2.5")
    drv.open(devs[0], 500_000, listen_only=True)
    try:
        assert drv.description.startswith("CANable 2.5") and isinstance(drv.read(0.5), list)
    finally:
        drv.close()
