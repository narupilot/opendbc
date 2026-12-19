"""Regression tests for the read-only 0x1AA raw-byte projection."""
import unittest
from typing import Any, cast

from opendbc.can import CANPacker, CANParser
from opendbc.can.dbc import DBC
from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum
from opendbc.narupilot.hyundai_speed import project_cruise_buttons_alt


class TestHyundaiSpeedProjection(unittest.TestCase):
  def test_existing_dbc_layout(self):
    msg = DBC("hyundai_canfd_generated").addr_to_msg[0x1AA]
    self.assertEqual((msg.name, msg.size), ("CRUISE_BUTTONS_ALT", 16))
    sig = msg.sigs["BYTE8"]
    self.assertEqual((sig.lsb, sig.msb, sig.size, sig.is_little_endian,
                      sig.is_signed, sig.factor, sig.offset), (64, 71, 8, True, False, 1, 0))
    self.assertNotIn("CLU_SPEED", msg.sigs)

  def test_projection_is_read_only_and_preserves_raw_values(self):
    original = {"BYTE8": 42.0, "COUNTER": 7.0}
    projected = project_cruise_buttons_alt(original)
    self.assertEqual(projected["CLU_SPEED"], 42)
    self.assertNotIn("CLU_SPEED", original)
    original["BYTE8"] = 43
    self.assertEqual(projected["BYTE8"], 42)
    with self.assertRaises(TypeError):
      cast(Any, projected)["CLU_SPEED"] = 0
    self.assertEqual(project_cruise_buttons_alt({"BYTE8": 42, "CLU_SPEED": 42})["CLU_SPEED"], 42)

  def test_invalid_or_conflicting_values(self):
    with self.assertRaises(KeyError):
      project_cruise_buttons_alt({"CLU_SPEED": 42})
    for value in (-1, 256, 0.5, float("nan"), float("inf"), True, "42"):
      with self.subTest(value=value), self.assertRaises(ValueError):
        project_cruise_buttons_alt({"BYTE8": cast(Any, value)})
    with self.assertRaises(ValueError):
      project_cruise_buttons_alt({"BYTE8": 42, "CLU_SPEED": 43})

  def test_existing_packing_checksum_and_parser(self):
    packer = CANPacker("hyundai_canfd_generated")
    parser = CANParser("hyundai_canfd_generated", [("CRUISE_BUTTONS_ALT", 0)], 0)
    for value in range(256):
      frame = packer.make_can_msg("CRUISE_BUTTONS_ALT", 0, {"BYTE8": cast(Any, value)})
      address, data, bus = frame
      self.assertEqual((address, len(data), bus, data[8]), (0x1AA, 16, 0, value))
      self.assertEqual(int.from_bytes(data[:2], "little"),
                       hkg_can_fd_checksum(address, None, bytearray(data)))
      parser.update([value * 10_000_000 + 1, [frame]])
      values = parser.vl["CRUISE_BUTTONS_ALT"]
      self.assertEqual(values["BYTE8"], value)
      self.assertEqual(project_cruise_buttons_alt(values)["CLU_SPEED"], value)
    bad = bytearray(data)
    bad[8] ^= 1
    parser.update([3_000_000_000, [(address, bytes(bad), bus)]])
    self.assertEqual(parser.vl["CRUISE_BUTTONS_ALT"]["BYTE8"], 255)


if __name__ == "__main__":
  unittest.main()
