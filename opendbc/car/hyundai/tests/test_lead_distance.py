import unittest
from types import SimpleNamespace

from opendbc.can.packer import CANPacker
from opendbc.car.hyundai.hyundaicanfd import LeadDistanceFilter, create_acc_control


class TestLeadDistance(unittest.TestCase):
  def test_precision(self):
    for dm in range(1, 2046):
      f = LeadDistanceFilter()
      self.assertEqual(f.update(0, SimpleNamespace(status=True, dRel=dm / 10, vRel=0), True), dm / 10)

  def test_filter(self):
    f = LeadDistanceFilter()
    lead = SimpleNamespace(status=True, dRel=15.9, vRel=0, radarTrackId=1)
    self.assertEqual(f.update(0, lead, True), 15.9)
    lead.dRel = 16.1
    self.assertTrue(15.9 < f.update(20_000_000, lead, True) < 16.1)
    lead.radarTrackId = 2
    self.assertEqual(f.update(40_000_000, lead, True), 16.1)
    lead.dRel = 17.2
    self.assertEqual(f.update(500_000_000, lead, True), 17.2)
    lead.status = False
    self.assertIsNone(f.update(520_000_000, lead, True))
    lead.status = True
    lead.dRel = 16.9
    self.assertEqual(f.update(540_000_000, lead, True), 16.9)
    self.assertIsNone(f.update(550_000_000, lead, False))

  def test_invalid(self):
    for d in (0, -1, 204.6, 205, float("nan"), float("inf")):
      self.assertIsNone(LeadDistanceFilter().update(0, SimpleNamespace(status=True, dRel=d, vRel=0), True))

  def test_loss_and_overflow_on_wire(self):
    from binascii import crc_hqx
    packer = CANPacker("hyundai_canfd_generated")
    f = LeadDistanceFilter()
    for i, d in enumerate([35.7, 0, 0, 205, 204.6, 204.7, -1, float("nan"), float("inf"), 16.9]):
      lead = SimpleNamespace(status=d != 0, dRel=d, vRel=0)
      distance = f.update(i * 20_000_000, lead, True)
      data = SimpleNamespace(lead_distance=d, lead_rel_speed=0, lead_visible=True)
      tuning = SimpleNamespace(stopping=False, actual_accel=0, jerk_lower=1, jerk_upper=1)
      addr, raw, _ = create_acc_control(packer, SimpleNamespace(ECAN=1), True, 0, 0, False, False, 80,
                                        SimpleNamespace(leadDistanceBars=2), data, True, tuning, display_distance=distance)
      bits = int.from_bytes(raw, "little")
      valid = i in (0, 9)
      self.assertEqual((bits >> 24) & 2047, round(d * 10) if valid else 2046)
      self.assertEqual((bits >> 46) & 1, int(not valid))
      self.assertEqual((bits >> 108) & 7, 2 if valid else 0)
      self.assertEqual(bits & 65535, crc_hqx(raw[2:] + addr.to_bytes(2, "little"), 0) ^ 0x9F5B)
