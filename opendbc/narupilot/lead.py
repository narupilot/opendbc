"""Read-only SCC display-layout hypothesis for offline analysis only."""

def inspect_scc(data: bytes) -> tuple[int, int, int, int]:
  """Raw dm, dm/s, dm and untouched object state, including reserved codes."""
  if len(data) != 32:
    raise ValueError("expected 32-byte SCC_CONTROL")
  raw = int.from_bytes(data, "little")
  lat = (raw >> 47) & 511
  return (raw >> 24) & 2047, ((raw >> 35) & 4095) - 1700, (lat if lat < 256 else lat - 512) - 200, (raw >> 108) & 7
