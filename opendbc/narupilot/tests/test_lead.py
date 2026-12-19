import random
import unittest

from opendbc.narupilot.lead import inspect_scc


def legacy_inspect_scc(data: bytes) -> tuple[int, int, int, int]:
  """Frozen reference from narupilot PR #150, 3c9b5a617d."""
  if len(data) != 32:
    raise ValueError("expected 32-byte SCC_CONTROL")
  raw = int.from_bytes(data, "little")
  lat = (raw >> 47) & 511
  return (raw >> 24) & 2047, ((raw >> 35) & 4095) - 1700, (lat if lat < 256 else lat - 512) - 200, (raw >> 108) & 7


class TestLeadInspection(unittest.TestCase):
  def test_recorded_vectors(self):
    for raw, expected in (("fef77f64", (2046, 2394, 0, 0)), ("1d203564", (29, 0, 0, 0))):
      data = bytes(3) + bytes.fromhex(raw) + bytes(25)
      self.assertEqual(inspect_scc(data), expected)

  def test_all_lat_codes_and_status(self):
    for lat in range(512):
      for state in range(8):
        raw = (lat << 47) | (state << 108)
        data = raw.to_bytes(32, "little")
        self.assertEqual(inspect_scc(data), legacy_inspect_scc(data))

  def test_random_legacy_equivalence(self):
    rng = random.Random(150)
    for _ in range(10000):
      data = rng.getrandbits(256).to_bytes(32, "little")
      self.assertEqual(inspect_scc(data), legacy_inspect_scc(data))

  def test_reject_wrong_lengths(self):
    for n in (0, 1, 8, 31, 33, 64):
      with self.assertRaisesRegex(ValueError, "expected 32-byte SCC_CONTROL"):
        inspect_scc(bytes(n))


if __name__ == "__main__":
  unittest.main()
