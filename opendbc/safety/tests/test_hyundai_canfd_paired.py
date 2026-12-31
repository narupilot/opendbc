"""Hyundai CAN FD paired steering, tested through the same compiled TX hook as the primary stream."""
import unittest

from opendbc.car.hyundai.values import HyundaiSafetyFlags
from opendbc.car.structs import CarParams
from opendbc.safety.tests.common import CANPackerSafety
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.sunnypilot.car.hyundai.values import HyundaiSafetyFlagsSP


class TestPairedSteering(unittest.TestCase):
  def setUp(self):
    self.safety = libsafety_py.libsafety
    self.packer = CANPackerSafety("hyundai_canfd_generated")

  def tearDown(self):
    self.assertFalse(self.safety.safety_redundancy_fault)
    self.safety.set_current_safety_param_sp(0)

  def configure(self, alt=False, long=False, ccnc=False, interceptor=True):
    flags = HyundaiSafetyFlags
    sp = HyundaiSafetyFlagsSP
    param = flags.CANFD_LKA_STEER_MSG | flags.EV_GAS | (flags.LONG if long else 0) | (flags.CANFD_LKA_STEER_MSG_ALT if alt else 0)
    self.safety.set_current_safety_param_sp((sp.ADAS_DRV_ECU_INTERCEPTOR if interceptor else 0) | (sp.CCNC if ccnc else 0))
    self.assertEqual(self.safety.set_safety_hooks(CarParams.SafetyModel.hyundaiCanfd, param), 0)
    self.safety.init_tests()
    self.lkas = "LKAS_ALT" if alt else "LKAS"

  def send(self, name, torque, req=True, bus=None):
    msg = self.packer.make_can_msg_safety(name, int(name == "LFA") if bus is None else bus, {"StrTqReqVal": torque, "ActToiSta": int(req)})
    allowed = self.safety.safety_tx_hook(msg)
    self.assertFalse(self.safety.safety_redundancy_fault)
    return allowed

  def test_paired_routes(self):
    for interceptor, alt, longitudinal in [(True, a, b) for a in (False, True) for b in (False, True)] + [(False, False, True)]:
      for ccnc in (False, True):
        with self.subTest(interceptor=interceptor, alt=alt, longitudinal=longitudinal, ccnc=ccnc):
          self.configure(alt, longitudinal, ccnc, interceptor)
          self.assertFalse(self.send("LKAS" if alt else "LKAS_ALT", 0, False))
          for name in ("LFA", self.lkas):
            self.assertFalse(self.send(name, 0, False, bus=int(name != "LFA")))
            self.assertTrue(self.send(name, 0, False))
            for torque in (-400, -1, 1, 400):
              self.assertFalse(self.send(name, torque))
          self.safety.set_controls_allowed_lateral(True)
          for torque in (2, 4, 6):
            self.assertTrue(self.send("LFA", torque))
            self.assertTrue(self.send(self.lkas, torque))
          self.safety.set_controls_allowed_lateral(False)
          self.assertFalse(self.send("LFA", 6))
          self.assertFalse(self.send(self.lkas, 6))

  def test_independent_rate_limits(self):
    for alt in (False, True):
      for sign in (1, -1):
        with self.subTest(alt=alt, sign=sign):
          self.configure(alt)
          self.safety.set_controls_allowed(True)
          self.assertTrue(self.send("LFA", 2 * sign))
          self.assertFalse(self.send(self.lkas, 4 * sign))
          self.assertTrue(self.send("LFA", 4 * sign))
          self.assertTrue(self.send(self.lkas, 2 * sign))
          self.assertFalse(self.send("LFA", 7 * sign))
          self.assertTrue(self.send(self.lkas, 4 * sign))
          for magnitude in range(6, 113, 2):
            self.assertTrue(self.send(self.lkas, magnitude * sign))
          self.assertFalse(self.send(self.lkas, 113 * sign))
          self.safety.set_torque_driver(-400 * sign, -400 * sign)
          self.assertFalse(self.send(self.lkas, sign))

  def test_request_cuts_count_pairs_once(self):
    for count in (88, 89):
      for interceptor in (False, True):
        with self.subTest(count=count, interceptor=interceptor):
          self.configure(long=not interceptor, interceptor=interceptor)
          self.safety.set_controls_allowed(True)
          for i in range(count):
            self.safety.set_timer(i * 10000)
            for name in ("LFA", self.lkas):
              self.assertTrue(self.send(name, 1))
          for cut in range(3):
            self.safety.set_timer((count + cut) * 10000)
            for name in ("LFA", self.lkas):
              self.assertEqual(self.send(name, 1, False), count == 89 and cut < 2)
          self.configure(long=not interceptor, interceptor=interceptor)
          self.safety.set_controls_allowed(True)
          self.assertFalse(self.send(self.lkas, 3))


if __name__ == "__main__":
  unittest.main()
