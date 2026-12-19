import unittest

from opendbc.narupilot.turn import SignalSource, StalkPosition, StalkSample, TurnInput, normalize_stalk


class TestStalkContract(unittest.TestCase):
  def sample(self, position=StalkPosition.NEUTRAL, source=SignalSource.PHYSICAL_STALK,
             hazards=False, timestamp=10.):
    return StalkSample(position, source, hazards, timestamp)

  def test_physical_positions(self):
    cases = (
      (StalkPosition.NEUTRAL, TurnInput(valid=True)),
      (StalkPosition.LEFT_TOUCH, TurnInput(touch=-1, valid=True)),
      (StalkPosition.RIGHT_TOUCH, TurnInput(touch=1, valid=True)),
      (StalkPosition.LEFT_FULL, TurnInput(full_stalk=True, valid=True)),
      (StalkPosition.RIGHT_FULL, TurnInput(full_stalk=True, valid=True)),
    )
    for position, expected in cases:
      with self.subTest(position=position):
        self.assertEqual(normalize_stalk(self.sample(position), now=10., max_age=0.5), expected)

  def test_lamps_unknown_and_missing_never_arm(self):
    for sample in (None, self.sample(source=SignalSource.LAMP_FEEDBACK),
                   self.sample(source=SignalSource.UNKNOWN), self.sample(StalkPosition.UNKNOWN),
                   self.sample(position=1), self.sample(hazards=1)):
      with self.subTest(sample=sample):
        self.assertEqual(normalize_stalk(sample, now=10., max_age=0.5), TurnInput())

  def test_hazards_suppress_direction(self):
    self.assertEqual(normalize_stalk(self.sample(StalkPosition.LEFT_TOUCH, hazards=True),
                                     now=10., max_age=0.5), TurnInput(hazards=True, valid=True))

  def test_freshness_and_invalid_clock(self):
    self.assertTrue(normalize_stalk(self.sample(), now=10.5, max_age=0.5).valid)
    for now, age, timestamp in ((10.51, 0.5, 10.), (9.99, 0.5, 10.), (10., 0., 10.),
                                (10., float("inf"), 10.), (float("nan"), 0.5, 10.),
                                (10., 0.5, float("nan")), (True, 0.5, 10.)):
      with self.subTest(now=now, age=age, timestamp=timestamp):
        self.assertFalse(normalize_stalk(self.sample(timestamp=timestamp), now=now, max_age=age).valid)


if __name__ == "__main__":
  unittest.main()
