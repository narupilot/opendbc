"""Display-observation limits and invalid frame regression tests."""
import unittest

from opendbc.can import CANPacker
from opendbc.car.honda.hondacan import honda_checksum
from opendbc.narupilot.cluster import HONDA, HYUNDAI_CAN, HYUNDAI_FD, MQB, RIVIAN, observation
from opendbc.narupilot.speed import decode


def honda_wheels(values):
  # Honda WHEEL_SPEEDS uses 15-bit Motorola fields at 0.01 km/h.
  packed = sum(round(v * 100) << shift for v, shift in zip(values, (49, 34, 19, 4), strict=True))
  data = bytearray(packed.to_bytes(8, "big"))
  data[-1] |= honda_checksum(464, None, data)
  return bytes(data)


class TestSpeedBounds(unittest.TestCase):
  def test_honda_documented_range(self):
    self.assertEqual(decode(464, honda_wheels([250.] * 4)), 250.)
    self.assertIsNone(decode(464, honda_wheels([250.01] * 4)))
    self.assertIsNone(decode(464, honda_wheels([255.] * 4)))
    self.assertIsNone(decode(464, honda_wheels([240., 240., 240., 243.])))
    bad = bytearray(honda_wheels([240.] * 4))
    bad[-1] ^= 1
    self.assertIsNone(decode(464, bytes(bad)))
    self.assertEqual(observation(HONDA, 464, honda_wheels([250.] * 4), 1.), (250., 0, 0))

  def test_hyundai_fd_boundary_crc_and_spread(self):
    packer = CANPacker("hyundai_canfd_generated")

    def frame(values):
      return packer.make_can_msg("WHEEL_SPEEDS", 0, dict(zip(
        ("WHL_SpdFLVal", "WHL_SpdFRVal", "WHL_SpdRLVal", "WHL_SpdRRVal"), values, strict=True)))[1]

    data = frame([255.] * 4)
    self.assertEqual(decode(160, data), 255.)
    self.assertEqual(observation(HYUNDAI_FD, 160, data, 1.), (255., 0, 256))
    self.assertIsNone(decode(160, frame([255.03125] * 4)))
    self.assertIsNone(decode(160, frame([250., 250., 250., 253.])))
    bad = bytearray(data)
    bad[8] ^= 1
    self.assertIsNone(decode(160, bytes(bad)))
    self.assertIsNone(decode(160, data[:-1]))

  def test_hyundai_can_and_mqb_boundaries(self):
    def hyundai(value):
      return round(value * 32).to_bytes(2, "little") * 4

    def mqb(value):
      return round(value / .0075).to_bytes(2, "little") * 4

    self.assertEqual(observation(HYUNDAI_CAN, 902, hyundai(255.), 1.), (255., 0, 16))
    self.assertIsNone(observation(HYUNDAI_CAN, 902, hyundai(255.03125), 1.))
    self.assertEqual(observation(MQB, 178, mqb(255.), .32), (255., 0, 0))
    self.assertIsNone(observation(MQB, 178, mqb(255.0075), .32))
    self.assertIsNone(observation(HYUNDAI_CAN, 902, bytes.fromhex("0020")*3 + bytes.fromhex("6020"), 1.))

  def test_rivian_boundary_and_counter(self):
    def frame(value, counter=14):
      return bytes([0, counter, 0, 0, 0, 0]) + round(value * 100).to_bytes(2, "big")

    self.assertEqual(observation(RIVIAN, 520, frame(255.), 1.), (255., 14, 15))
    self.assertIsNone(observation(RIVIAN, 520, frame(255.01), 1.))
    self.assertIsNone(observation(RIVIAN, 520, frame(255., 15), 1.))
