"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import unittest

from opendbc.can import CANPacker, CANParser
from opendbc.car import Bus, gen_empty_fingerprint, structs
from opendbc.car.hyundai.hyundaicanfd import CanBus
from opendbc.car.hyundai.interface import CarInterface
from opendbc.car.hyundai.values import CAR, DBC
from opendbc.sunnypilot.car.hyundai.values import HyundaiFlagsSP

ACAN, ECAN = 0, 1


class TestAdasDrvInterceptor(unittest.TestCase):
  def _interface(self, heartbeat_buses, lka_steering=True, long=False, ccnc=False):
    fingerprint = gen_empty_fingerprint()
    if lka_steering:
      fingerprint[CanBus(None, fingerprint).CAM] = {0x50: 16}
    fingerprint[ECAN] = {0x1CF: 8, **({0x161: 32, 0x162: 32} if ccnc else {})}
    for bus in heartbeat_buses:
      fingerprint[bus][0x1258] = 64
    CP = CarInterface.get_params(CAR.HYUNDAI_IONIQ_5, fingerprint, [], long, False, False)
    CP_SP = CarInterface.get_params_sp(CP, CAR.HYUNDAI_IONIQ_5, fingerprint, [], long, False, False)
    return CarInterface(CP, CP_SP)

  def test_detection(self):
    interceptor, alt_routing = HyundaiFlagsSP.ADAS_ECU_INTERCEPTOR, HyundaiFlagsSP.ALT_ROUTING
    for buses, lka_steering, flags in (((), True, 0), ((ACAN,), True, interceptor), ((ECAN,), True, interceptor | alt_routing),
                                       ((ACAN, ECAN), True, interceptor), ((ECAN,), False, 0)):
      with self.subTest(buses=buses, lka_steering=lka_steering):
        CI = self._interface(buses, lka_steering)
        self.assertEqual(flags, CI.CP_SP.flags & (interceptor | alt_routing))

  def test_opt_msg(self):
    for bus in (ACAN, ECAN):
      for long in (False, True):
        with self.subTest(bus=bus, long=long):
          CI = self._interface((bus,), long=long)
          CI.update([])
          sends = CI.apply(structs.CarControl().as_reader(), structs.CarControlSP(), 0)[1]
          self.assertEqual([(bus, 0x4F if long else 0x03)], [(src, dat[7]) for addr, dat, src in sends if addr == 0x1256])

  def test_lfa_round_trip(self):
    # All 22 bits from the two upstream raw aliases have one owner each.
    # Exercise real parsing, the intercepted state, actuator output and CRC.
    for bus, offset in ((ACAN, 0), (ECAN, 0x2000)):
      ci = self._interface((bus,))
      dbc = DBC[ci.CP.carFingerprint][Bus.pt]
      packer = CANPacker(dbc)
      output = CANParser(dbc, [("LFA", 100)], ECAN)
      for i, bits in enumerate([0, (1 << 22) - 1, *(1 << k for k in range(22))]):
        with self.subTest(bus=bus, bits=bits):
          fields = {
            "Info_PedtrnDst": bits & 7, "ELK_SysFlrSta": (bits >> 3) & 31, "ELK_SymbDisp": (bits >> 8) & 7,
            "FCA_ESA_WrnSta": (bits >> 11) & 1, "LFA_RAW_94_95": (bits >> 12) & 3,
            "LFA_RAW_96_100": (bits >> 14) & 31, "FCA_ESA_CtrlSta": (bits >> 19) & 1, "LFA_RAW_102_103": bits >> 20,
          }
          addr, data, _ = packer.make_can_msg("LFA", bus, fields)
          self.assertEqual(addr, 0x12A)
          self.assertEqual(int.from_bytes(data, "little") >> 82 & 0x3FFFFF, bits)
          now = (i + 1) * 10_000_000
          ci.update([(now, [(addr + offset, data, bus)])])
          for key, value in fields.items():
            self.assertEqual(ci.CS.adas_drv_lfa[key], value)
          sends = ci.apply(structs.CarControl().as_reader(), structs.CarControlSP(), now)[1]
          lfa, = [m for m in sends if m[0] == addr]
          self.assertEqual(output.update([(now, [lfa])]), {addr})
          self.assertEqual(int.from_bytes(lfa[1], "little") >> 82 & 0x3FFFFF, bits)
          self.assertEqual(output.vl["LFA"]["StrTqReqVal"], 0)
          self.assertEqual(output.vl["LFA"]["ActToiSta"], 0)

  def test_parser(self):
    for ccnc, msg, attr in ((True, "CCNC_0x161", "msg_161"), (False, "LFAHDA_CLUSTER", "msg_1e0")):
      for bus, offset in ((ACAN, 0), (ECAN, 0x2000)):
        with self.subTest(msg=msg, bus=bus):
          CI = self._interface((bus,), ccnc=ccnc)
          packer = CANPacker(DBC[CI.CP.carFingerprint][Bus.pt])
          for i, (src, off) in enumerate(((bus, offset), (ACAN, 0x2000), (ECAN, 0), (2, offset))):
            addr, dat, _ = packer.make_can_msg(msg, src, {"LFA_ICON": 2 if i == 0 else 1})
            CI.update([(i + 1, [(addr + off, dat, src)])])
          self.assertEqual(2, getattr(CI.CS, attr)["LFA_ICON"])


if __name__ == "__main__":
  unittest.main()
