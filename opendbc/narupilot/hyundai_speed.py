"""Read-only raw signal projection for Hyundai CAN FD 0x1AA.

CLU_SPEED is a candidate name for the existing BYTE8 field. Its physical
meaning and units are not established for every vehicle or ECU state. This
projection does not change the DBC, packing, checksums, or control inputs.
"""
from collections.abc import Mapping
from types import MappingProxyType


def project_cruise_buttons_alt(values: Mapping[str, float]) -> Mapping[str, float]:
  """Expose the raw BYTE8 value as CLU_SPEED in an immutable copy of parsed values.

  Pass values from the CRUISE_BUTTONS_ALT parser. Reject missing, nonintegral,
  out-of-range, or conflicting values so callers cannot silently use a
  different signal. No unit conversion or validity inference is performed.
  """
  raw = values["BYTE8"]
  if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 <= raw <= 255 or int(raw) != raw:
    raise ValueError("BYTE8 must be an unsigned 8-bit integer")
  if "CLU_SPEED" in values and values["CLU_SPEED"] != raw:
    raise ValueError("CLU_SPEED differs from BYTE8")
  projected = dict(values)
  projected["CLU_SPEED"] = raw
  return MappingProxyType(projected)
