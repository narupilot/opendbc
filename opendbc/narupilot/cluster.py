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


# Explicit compatibility inventory. This does not qualify any vehicle for
# display. The caller must also require observed, fresh, valid frames and its
# independent per-platform display qualification.
HYUNDAI_FD_PLATFORMS = frozenset({
  "GENESIS_G80_2ND_GEN_FL", "GENESIS_GV60_EV_1ST_GEN", "GENESIS_GV70_1ST_GEN",
  "GENESIS_GV70_ELECTRIFIED_1ST_GEN", "GENESIS_GV80",
  "HYUNDAI_IONIQ_5", "HYUNDAI_IONIQ_6", "HYUNDAI_KONA_2ND_GEN",
  "HYUNDAI_KONA_EV_2ND_GEN", "HYUNDAI_SANTA_CRUZ_1ST_GEN", "HYUNDAI_SONATA_2024",
  "HYUNDAI_STARIA_4TH_GEN", "HYUNDAI_TUCSON_4TH_GEN",
  "KIA_CARNIVAL_4TH_GEN", "KIA_EV6", "KIA_K4_2025", "KIA_K5_2025", "KIA_K8_HEV_1ST_GEN",
  "KIA_NIRO_EV_2ND_GEN", "KIA_NIRO_HEV_2ND_GEN", "KIA_SORENTO_2024",
  "KIA_SORENTO_4TH_GEN", "KIA_SORENTO_HEV_4TH_GEN", "KIA_SPORTAGE_5TH_GEN",
})


def hyundai_fd_bus(cp) -> int | None:
  """Return the E-CAN receive bus for an explicitly supported DBC/platform.

  ALT_BUTTONS is inferred from absence of 0x1CF and does not establish the
  presence or validity of 0x1AA. The caller must verify actual frames on this
  bus. The bus selection follows the detected LKA steering and safety offset.
  """
  from opendbc.car import Bus
  from opendbc.car.hyundai.hyundaicanfd import CanBus
  from opendbc.car.hyundai.values import DBC, HyundaiFlags

  if (getattr(cp, "carFingerprint", None) not in HYUNDAI_FD_PLATFORMS
      or not getattr(cp, "flags", 0) & HyundaiFlags.CANFD
      or not getattr(cp, "safetyConfigs", None)):
    return None
  dbc = DBC.get(cp.carFingerprint)
  if not dbc or dbc.get(Bus.pt) != "hyundai_canfd_generated":
    return None
  return CanBus(cp).ECAN
