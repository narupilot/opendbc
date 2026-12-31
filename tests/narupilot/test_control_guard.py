"""Simulation-only regression for disabled Hyundai CAN FD steering requests.

Runs against the compiled upstream safety hook. No device or vehicle I/O.
"""
import unittest

from opendbc.car.hyundai.values import HyundaiSafetyFlags
from opendbc.car.structs import CarParams
from opendbc.safety.tests.common import CANPackerSafety
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.sunnypilot.car.hyundai.values import HyundaiSafetyFlagsSP


class TestHyundaiCanfdControlGuard(unittest.TestCase):
  def test_disabled_steering_requests(self):
    flags = HyundaiSafetyFlags
    interceptor = getattr(HyundaiSafetyFlagsSP, "ADAS_DRV_ECU_INTERCEPTOR", 0)
    configurations = []
    for alt in (False, True):
      base = flags.CANFD_LKA_STEER_MSG | flags.EV_GAS
      if alt:
        base |= flags.CANFD_LKA_STEER_MSG_ALT
      lkas = "LKAS_ALT" if alt else "LKAS"
      configurations.append((f"standard-{lkas}", base, 0, lkas, 0))
      if interceptor:
        for longitudinal in (False, True):
          param = base | (flags.LONG if longitudinal else 0)
          label = f"interceptor-{lkas}-long={longitudinal}"
          configurations.extend(((label, param, interceptor, lkas, 0),
                                 (label, param, interceptor, "LFA", 1)))

    safety = libsafety_py.libsafety
    packer = CANPackerSafety("hyundai_canfd_generated")
    for label, param, param_sp, message, bus in configurations:
      with self.subTest(configuration=label, message=message):
        safety.set_current_safety_param_sp(param_sp)
        self.assertEqual(safety.set_safety_hooks(CarParams.SafetyModel.hyundaiCanfd, param), 0)
        safety.init_tests()
        safety.set_controls_allowed(False)
        neutral = packer.make_can_msg_safety(message, bus, {"StrTqReqVal": 0, "ActToiSta": 0})
        self.assertTrue(safety.safety_tx_hook(neutral), "neutral frame must be accepted")
        for torque in (100, 400):
          with self.subTest(torque=torque):
            packet = packer.make_can_msg_safety(message, bus, {"StrTqReqVal": torque, "ActToiSta": 1})
            self.assertFalse(safety.safety_tx_hook(packet), "disabled steering request must be rejected")
        self.assertFalse(safety.safety_redundancy_fault)


if __name__ == "__main__":
  unittest.main()
