"""Offline physical turn stalk input contract.

A future vehicle decoder must independently establish that its samples come
from the physical stalk. Lamp feedback cannot establish driver intent.
No vehicle decoder, CAN messages, or actuator interface is provided here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
import math


class StalkPosition(Enum):
  UNKNOWN = auto()
  NEUTRAL = auto()
  LEFT_TOUCH = auto()
  RIGHT_TOUCH = auto()
  LEFT_FULL = auto()
  RIGHT_FULL = auto()


class SignalSource(Enum):
  UNKNOWN = auto()
  PHYSICAL_STALK = auto()
  LAMP_FEEDBACK = auto()


@dataclass(frozen=True)
class StalkSample:
  position: StalkPosition
  source: SignalSource
  hazards: bool
  timestamp: float


@dataclass(frozen=True)
class TurnInput:
  touch: int = 0
  full_stalk: bool = False
  hazards: bool = False
  valid: bool = False


def normalize_stalk(sample: StalkSample | None, *, now: float, max_age: float) -> TurnInput:
  """Reject missing, stale, future, or nonphysical samples.

  Times must use the same monotonic clock. max_age is supplied by the
  caller and requires vehicle specific validation before any future use.
  """
  def finite_time(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

  if (not isinstance(sample, StalkSample) or sample.source is not SignalSource.PHYSICAL_STALK
      or type(sample.hazards) is not bool or not finite_time(sample.timestamp)
      or not finite_time(now) or not finite_time(max_age) or max_age <= 0
      or not 0 <= now - sample.timestamp <= max_age):
    return TurnInput()
  if sample.position not in (StalkPosition.NEUTRAL, StalkPosition.LEFT_TOUCH, StalkPosition.RIGHT_TOUCH,
                              StalkPosition.LEFT_FULL, StalkPosition.RIGHT_FULL):
    return TurnInput()
  if sample.hazards:
    return TurnInput(hazards=True, valid=True)
  touch = {StalkPosition.LEFT_TOUCH: -1, StalkPosition.RIGHT_TOUCH: 1}.get(sample.position, 0)
  full = sample.position in (StalkPosition.LEFT_FULL, StalkPosition.RIGHT_FULL)
  return TurnInput(touch=touch, full_stalk=full, valid=True)
