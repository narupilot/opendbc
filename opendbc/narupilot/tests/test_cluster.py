import unittest
from types import SimpleNamespace

from opendbc.narupilot.cluster import (HONDA, HYUNDAI_CAN, HYUNDAI_FD, HYUNDAI_FD_PLATFORMS, MPH, MQB, RIVIAN,
                                      hyundai_fd_bus, observation, quantum)


class TestCluster(unittest.TestCase):
  def test_hyundai(self):
    self.assertEqual(quantum(HYUNDAI_CAN, bytes.fromhex("00000200")), MPH)
    self.assertEqual(observation(HYUNDAI_CAN, 902, bytes.fromhex("00c5")*4, 1.), (40, 15, 16))
    raw = bytes([65])+bytes(7)
    self.assertEqual(observation(HYUNDAI_CAN, 1322, raw, MPH), (41, 0, 0))
    self.assertEqual(observation(HYUNDAI_CAN, 1322, raw, MPH, sorento=True), (65, 0, 0))
    self.assertIsNone(observation(HYUNDAI_CAN, 1322, bytes([255])*8, 1.))

  def test_mqb(self):
    self.assertEqual(observation(MQB, 178, (8000).to_bytes(2, 'little')*4, .32), (60., 0, 0))
    self.assertEqual(observation(MQB, 779, bytes(6)+bytes.fromhex('2cfd'), .32), (300, 0, 0))
    self.assertIsNone(observation(MQB, 779, bytes([255])*8, .32))
    self.assertIsNone(observation(MQB, 178, bytes(6)+b'\xff\xff', .32))

  def test_rivian(self):
    self.assertIsNone(observation(RIVIAN, 520, bytes.fromhex("000f000000001770"), MPH))
    self.assertEqual(observation(RIVIAN, 520, bytes.fromhex('0005000000001770'), MPH), (60., 5, 15))
    self.assertEqual(observation(RIVIAN, 1265, bytes.fromhex('802800000000'), MPH), (40, 0, 0))
    self.assertIsNone(observation(RIVIAN, 1265, bytes(6), MPH))

  def test_wrong_layout_or_length(self):
    for layout in (HONDA, HYUNDAI_CAN, HYUNDAI_FD, MQB, RIVIAN):
      for addr in (layout.wheel, layout.cluster, 999):
        self.assertIsNone(observation(layout, addr, b'', 1.))

  def test_hyundai_fd_platform_bus(self):
    from opendbc.car import Bus
    from opendbc.car.hyundai.hyundaicanfd import CanBus
    from opendbc.car.hyundai.values import CANFD_CAR, DBC, HyundaiFlags

    self.assertTrue(HYUNDAI_FD_PLATFORMS <= {str(car) for car in CANFD_CAR})
    for car in HYUNDAI_FD_PLATFORMS:
      with self.subTest(car=car):
        self.assertEqual(DBC[car][Bus.pt], "hyundai_canfd_generated")
        for dynamic in (0, HyundaiFlags.CANFD_ALT_BUTTONS, HyundaiFlags.CANFD_LKA_STEER_MSG,
                        HyundaiFlags.CANFD_ALT_BUTTONS | HyundaiFlags.CANFD_LKA_STEER_MSG):
          cp = SimpleNamespace(carFingerprint=str(car), flags=int(HyundaiFlags.CANFD | dynamic), safetyConfigs=[1, 2])
          self.assertEqual(hyundai_fd_bus(cp), CanBus(cp).ECAN)
          self.assertEqual(hyundai_fd_bus(cp), 5 if dynamic & HyundaiFlags.CANFD_LKA_STEER_MSG else 4)
    for cp in (SimpleNamespace(carFingerprint="UNKNOWN", flags=int(HyundaiFlags.CANFD), safetyConfigs=[1]),
               SimpleNamespace(carFingerprint="HYUNDAI_IONIQ_5", flags=0, safetyConfigs=[1]),
               SimpleNamespace(carFingerprint="HYUNDAI_IONIQ_5", flags=int(HyundaiFlags.CANFD), safetyConfigs=[])):
      self.assertIsNone(hyundai_fd_bus(cp))

  def test_hyundai_fd_raw_units_crc_and_counter(self):
    from opendbc.can import CANPacker
    from opendbc.narupilot.speed import decode

    packer = CANPacker("hyundai_canfd_generated")
    for unit in (0, 1):
      for counter in (0, 1, 254, 255):
        for raw in (0, 1, 65, 254, 255):
          addr, data, _ = packer.make_can_msg("CRUISE_BUTTONS_ALT", 0, {
            "COUNTER": counter, "DISTANCE_UNIT": unit, "BYTE8": raw,
          })
          self.assertEqual((addr, data[2], data[8]), (0x1AA, counter, raw))
          expected = None if raw == 255 else raw
          self.assertEqual(decode(addr, data), expected)
          self.assertEqual(observation(HYUNDAI_FD, addr, data, 1.),
                           None if expected is None else (expected, counter, 256))
          self.assertIsNone(observation(HYUNDAI_FD, addr, data, MPH))
          damaged = bytearray(data)
          damaged[8] ^= 1
          self.assertIsNone(decode(addr, bytes(damaged)))
    addr, data, _ = packer.make_can_msg("WHEEL_SPEEDS", 0, {
      "COUNTER": 255, "WHL_SpdFLVal": 60, "WHL_SpdFRVal": 60,
      "WHL_SpdRLVal": 60, "WHL_SpdRRVal": 60,
    })
    self.assertEqual(observation(HYUNDAI_FD, addr, data, 1.), (60., 255, 256))
    damaged = bytearray(data)
    damaged[8] ^= 1
    self.assertIsNone(decode(addr, bytes(damaged)))
