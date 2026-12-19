"""Read-only speed observations from narupilot/narupilot 708ede3. No control inputs."""


def decode(address: int, data: bytes):
  if address in (464, 777):
    from opendbc.car.honda.hondacan import honda_checksum
    if len(data) != 8 or honda_checksum(address, None, bytearray(data)) != data[-1] & 15:
      return None
    if address == 777:
      return data[3] if data[3] < 255 else None
    packed = int.from_bytes(data, 'big')
    wheels = [((packed >> shift) & 0x7fff) * .01 for shift in (49, 34, 19, 4)]
    return sum(wheels) / 4 if max(wheels) <= 250 and max(wheels)-min(wheels) < 3 else None
  from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum
  if (address, len(data)) not in ((0xA0, 24), (0x1AA, 16)):
    return None
  if hkg_can_fd_checksum(address, None, bytearray(data)) != int.from_bytes(data[:2], "little"):
    return None
  if address == 0x1AA:
    from opendbc.narupilot.hyundai_speed import project_cruise_buttons_alt
    # BYTE8 is an unsigned raw byte. Its candidate km/h interpretation is
    # independent of DISTANCE_UNIT (which can indicate mph on the cluster).
    # The caller still requires platform-specific qualification.
    code = project_cruise_buttons_alt({"BYTE8": data[8]})["CLU_SPEED"]
    return int(code) if code < 255 else None
  values = [(int.from_bytes(data[i:i+2], 'little') & 0x3fff) / 32 for i in (8, 10, 12, 14)]
  return sum(values) / 4 if max(values) <= 255 and max(values)-min(values) < 3 else None
