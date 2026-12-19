# ruff: noqa: INP001
"""Independent byte-level examples for CAN scaling, sign and byte order."""
import tempfile
import unittest
from pathlib import Path

from opendbc.can import CANPacker, CANParser

DBC = """BO_ 100 EXAMPLE: 8 ECU
 SG_ LITTLE : 0|12@1- (0.5,-10) [-1034|1013.5] "" ECU
 SG_ BIG : 23|16@0+ (0.25,3) [3|16386.75] "" ECU
"""


class TestVehicleBytes(unittest.TestCase):
  def test_known_bytes(self):
    with tempfile.TemporaryDirectory() as temp:
      path = Path(temp) / "example.dbc"
      path.write_text(DBC)
      packer = CANPacker(str(path))
      parser = CANParser(str(path), [("EXAMPLE", 0)], 0)
      # LITTLE raw -4 is 0xffc, BIG raw 0x1234.
      expected = bytes.fromhex("fc0f123400000000")
      address, data, bus = packer.make_can_msg("EXAMPLE", 0, {"LITTLE": -12, "BIG": 1168})
      self.assertEqual((address, data, bus), (100, expected, 0))
      parser.update([1, [(100, expected, 0)]])
      self.assertEqual(parser.vl["EXAMPLE"]["LITTLE"], -12)
      self.assertEqual(parser.vl["EXAMPLE"]["BIG"], 1168)

  def test_signed_boundaries(self):
    with tempfile.TemporaryDirectory() as temp:
      path = Path(temp) / "boundary.dbc"
      path.write_text(DBC)
      packer = CANPacker(str(path))
      parser = CANParser(str(path), [("EXAMPLE", 0)], 0)
      for raw, value in [(0x800, -1034), (0x7ff, 1013.5), (0, -10)]:
        data = raw.to_bytes(2, "little") + bytes(6)
        parser.update([1, [(100, data, 0)]])
        self.assertEqual(parser.vl["EXAMPLE"]["LITTLE"], value)
        self.assertEqual(packer.make_can_msg("EXAMPLE", 0, {"LITTLE": value})[1], data)


if __name__ == "__main__":
  unittest.main()
