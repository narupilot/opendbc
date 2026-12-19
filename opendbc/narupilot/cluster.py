"""Receive-only cluster observations. Values are codes, never control inputs."""
from dataclasses import dataclass
import math

from opendbc.narupilot.speed import decode

MPH = 1.609344


@dataclass(frozen=True)
class Layout:
  wheel: int
  cluster: int
  max_age: float
  unit: int | None = None


HONDA = Layout(464, 777, .15, 777)
HYUNDAI_FD = Layout(160, 426, .08)
HYUNDAI_CAN = Layout(902, 1322, .23, 1265)
MQB = Layout(178, 779, .08)
RIVIAN = Layout(520, 1265, .15, 1265)


def quantum(layout: Layout, data: bytes) -> float | None:
  if layout == HONDA:
    if decode(777, data) is None:
      return None
    return MPH if data[7] & 128 else 1.
  if layout == HYUNDAI_CAN:
    return (MPH if data[2] & 2 else 1.) if len(data) == 4 else None
  if layout == RIVIAN:
    return (MPH if data[0] & 128 else 1.) if len(data) == 6 and data[1] != 255 else None
  if layout == MQB:
    return .32
  return 1. if layout == HYUNDAI_FD else None


def observation(layout: Layout, address: int, data: bytes, step: float, *, sorento: bool = False) -> tuple[float, int, int] | None:
  """Return wheel km/h or cluster code, counter, modulus (zero where no counter is used)."""
  if address not in (layout.wheel, layout.cluster):
    return None
  if layout.unit in (None, address) and quantum(layout, data) != step:
    return None
  if layout in (HYUNDAI_FD, HONDA):
    value = decode(address, data)
    if value is None:
      return None
    if layout == HYUNDAI_FD:
      return value, data[2], 256
    return (value, (data[7] >> 4) & 3, 4) if address == 777 else (value, 0, 0)
  if layout == RIVIAN:
    if address == 1265:
      return data[1], 0, 0
    if len(data) == 8:
      speed = int.from_bytes(data[6:], 'big') * .01
      if speed <= 200 and (data[1] & 15) < 15:
        return speed, data[1] & 15, 15
    return None
  if len(data) != 8 or layout not in (HYUNDAI_CAN, MQB):
    return None
  if layout == HYUNDAI_CAN and step not in (1., MPH):
    return None
  if address == layout.cluster:
    if layout == MQB:
      raw = int.from_bytes(data[6:], 'little') & 1023
      return (raw, 0, 0) if raw <= 1016 else None
    if data[0] == 255:
      return None
    # CLU15 stays in km/h on imperial dashboards, except Sorento.
    shown = math.floor((data[0] + 1) / MPH) if step == MPH and not sorento else data[0]
    return shown, 0, 0
  words = [int.from_bytes(data[i:i+2], 'little') for i in range(0, 8, 2)]
  values = [(w & 16383)/32 if layout == HYUNDAI_CAN else w*.0075 for w in words]
  if max(values) > 200 or max(values)-min(values) >= 3:
    return None
  if layout == HYUNDAI_CAN:
    return sum(values)/4, (words[0] >> 14) | ((words[1] >> 14) << 2), 16
  return sum(values)/4, 0, 0
