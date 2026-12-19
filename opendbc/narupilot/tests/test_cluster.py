import unittest

from opendbc.narupilot.cluster import HONDA, HYUNDAI_CAN, HYUNDAI_FD, MPH, MQB, RIVIAN, observation, quantum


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
