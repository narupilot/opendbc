#!/usr/bin/env python3
"""Audit generated and static DBC layouts. Existing upstream anomalies are pinned."""
import hashlib
import json
import math
import os
from pathlib import Path
from collections import Counter

from opendbc import DBC_PATH, get_generated_dbcs
from opendbc.can.dbc import BO_RE, DBC, SG_RE, SGM_RE, VAL_RE
from opendbc.can.tests import ALL_DBCS
from opendbc.dbc.generator.generator import generate_all


def check_syntax(generated):
  invalid = []
  for name in ALL_DBCS:
    content = generated.get(name)
    if content is None:
      content = (Path(DBC_PATH) / (name + ".dbc")).read_text()
    for line in content.splitlines():
      line = line.strip()
      if (line.startswith("BO_ ") and not BO_RE.match(line)
          or line.startswith("SG_ ") and not (SG_RE.match(line) or SGM_RE.match(line))
          or line.startswith("VAL_ ") and not VAL_RE.match(line)):
        invalid.append((name, line))
  digest = hashlib.sha256(json.dumps(sorted(invalid), separators=(",", ":")).encode()).hexdigest()
  print(f"DBC unparsed syntax lines={len(invalid)} sha256={digest}")
  if digest != "d1e8324506c3be97585b51033710218395e59e27115790b3bdc2c4eb5ccb37dc":
    raise SystemExit("DBC syntax differs from pinned upstream exceptions")


def audit():
  issues = []
  for name in ALL_DBCS:
    dbc = DBC(name)
    for msg in dbc.msgs.values():
      occupied = {}
      for sig in msg.sigs.values():
        if not math.isfinite(sig.factor) or sig.factor == 0 or not math.isfinite(sig.offset):
          issues.append(("scale", name, msg.address, sig.name, repr(sig.factor), repr(sig.offset)))
        if sig.is_little_endian:
          bits = list(range(sig.lsb, sig.lsb + sig.size))
        else:
          bits = []
          bit = sig.msb
          for _ in range(sig.size):
            bits.append(bit)
            bit = bit - 1 if bit % 8 else bit + 15
        for bit in bits:
          if not 0 <= bit < msg.size * 8:
            issues.append(("bounds", name, msg.address, sig.name, bit))
          for other in occupied.get(bit, []):
            issues.append(("overlap", name, msg.address, *sorted((sig.name, other)), bit))
          occupied.setdefault(bit, []).append(sig.name)
  return sorted(issues)


def main():
  generated = generate_all()
  if len(ALL_DBCS) <= 20 or not generated or generated != get_generated_dbcs():
    raise SystemExit("DBC generation is empty or nondeterministic")
  check_syntax(generated)
  issues = audit()
  digest = hashlib.sha256(json.dumps(issues, separators=(",", ":")).encode()).hexdigest()
  print(f"DBC count={len(ALL_DBCS)} generated={len(generated)} issues={dict(Counter(i[0] for i in issues))} sha256={digest}")
  if digest != BASELINE:
    print(f"Expected anomaly signature {BASELINE}. Missing and new entries both require independent review.")
    if "GITHUB_STEP_SUMMARY" in os.environ:
      with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as report:
        print("### DBC layout verification failed", file=report)
        print(f"Expected {BASELINE}  \nObserved {digest}  \nCounts {dict(Counter(i[0] for i in issues))}", file=report)
    raise SystemExit("DBC layout differs from pinned upstream anomalies; inspect audit() before changing baseline")


# Exact upstream layout anomaly set, including individual affected bits.
BASELINE = "2e4ec81b2c4d21064bebdcd4f9bf875030d1e2faee5671f45bf0ea2c6ff7283a"

if __name__ == "__main__":
  main()
