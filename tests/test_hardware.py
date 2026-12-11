"""Checks against a real CANable 2.5 on whatever COM port Windows gave it. Run with: pytest -m hardware"""

import pytest

from buslens.bus.canable import CanableDriver

pytestmark = pytest.mark.hardware


def test_real_canable_listen_only():
    drv = CanableDriver()
    devs = [d for d in drv.list_devices() if d.firmware.startswith("CANable 2.5")]
    assert devs, "no CANable 2.5 found: plug it in, and close any other program using it"
    drv.open(devs[0], 500_000, listen_only=True)
    try:
        assert drv.description.startswith("CANable 2.5") and isinstance(drv.read(0.5), list)
    finally:
        drv.close()
