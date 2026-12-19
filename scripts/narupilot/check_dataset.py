#!/usr/bin/env python3
"""Read a public commaCarSegments rlog and validate CAN frame structure."""
import argparse
from collections import Counter
import hashlib
import json
import tempfile
import urllib.request
from pathlib import Path

import capnp
import zstandard

# Only wire-compatible slots needed for can and sendcan are described.
# Event.can and Event.sendcan share pointer slot 0 and have discriminants 4 and 16.
SCHEMA = """
@0xe9c1f58a0a89c247;
struct CanData {
  address @0 :UInt32;
  busTime @1 :UInt16;
  dat @2 :Data;
  src @3 :UInt8;
}
struct Event {
  logMonoTime @0 :UInt64;
  union {
    initData @1 :Void;
    frame2 @2 :Void;
    frame3 @3 :Void;
    frame4 @4 :Void;
    can @5 :List(CanData);
    frame6 @6 :Void;
    frame7 @7 :Void;
    frame8 @8 :Void;
    frame9 @9 :Void;
    frame10 @10 :Void;
    frame11 @11 :Void;
    frame12 @12 :Void;
    frame13 @13 :Void;
    frame14 @14 :Void;
    frame15 @15 :Void;
    frame16 @16 :Void;
    sendcan @17 :List(CanData);
  }
}
"""


def verify(path):
  with tempfile.TemporaryDirectory() as temp:
    schema_path = Path(temp) / "can.capnp"
    schema_path.write_text(SCHEMA)
    schema = capnp.load(str(schema_path))
    with open(path, "rb") as source, zstandard.ZstdDecompressor().stream_reader(source) as reader:
      data = reader.read()
    if Path("opendbc/narupilot/speed.py").is_file():
      from opendbc.narupilot.speed import decode
    else:
      from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum

      def decode(address, payload):
        if (address, len(payload)) in ((160, 24), (426, 16)):
          if int.from_bytes(payload[:2], "little") == hkg_can_fd_checksum(address, None, bytearray(payload)):
            return payload[8]
        return None
    decoded = Counter()
    counts = {"can": 0, "sendcan": 0}
    addresses = set()
    for event in schema.Event.read_multiple_bytes(data, traversal_limit_in_words=2**28):
      try:
        kind = event.which()
      except capnp.KjException:
        # Other Event union variants are outside this CAN-only schema.
        continue
      if kind not in counts:
        continue
      for frame in getattr(event, kind):
        address, payload, bus = int(frame.address), bytes(frame.dat), int(frame.src)
        if address > 0x1fffffff or len(payload) > 64:
          raise ValueError(f"Invalid CAN frame address={address} length={len(payload)} bus={bus}")
        counts[kind] += 1
        if kind == "can":
          addresses.add(address)
          if address in (464, 777, 0xA0, 0x1AA) and decode(address, payload) is not None:
            decoded[address] += 1
    if counts["can"] < 100 or len(addresses) < 5:
      raise ValueError(f"Insufficient CAN data: {counts}, addresses={len(addresses)}")
    print(f"Public CAN log: {counts}, unique receive addresses={len(addresses)}, decoded={dict(decoded)}")
  return dict(decoded)


DATASET = "https://huggingface.co/datasets/commaai/commaCarSegments/resolve/main"
# Select the public segment by its manifest entry hash without storing device identifiers.
ROUTE_SHA256 = "8e6768fcbe597fb0399df18fed927accffd66b6cc21d8e9413f2640ac77d1b73"
LOG_SHA256 = "aaa694287d597efdf73cccd1580aaab5599eee9a0489839ae6331838229b1319"
EXPECTED = {160: 6000, 426: 3004}


def verify_public():
  with urllib.request.urlopen(DATASET + "/database.json", timeout=90) as response:
    manifest = json.load(response)
  matches = [route for routes in manifest.values() for route in routes
             if hashlib.sha256(route.encode()).hexdigest() == ROUTE_SHA256]
  if len(matches) != 1 or not matches[0].endswith("/s"):
    raise ValueError("Pinned public segment missing or ambiguous")
  with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "rlog.zst"
    url = DATASET + "/segments/" + matches[0].removesuffix("/s") + "/rlog.zst"
    urllib.request.urlretrieve(url, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != LOG_SHA256:
      raise ValueError("Public CAN log checksum changed")
    actual = verify(path)
    if actual != EXPECTED:
      raise ValueError(f"Decoded CAN counts differ from recorded totals: {actual}")


if __name__ == "__main__":
  parser = argparse.ArgumentParser()
  parser.add_argument("path", nargs="?")
  parser.add_argument("--public", action="store_true")
  args = parser.parse_args()
  if bool(args.path) == args.public:
    parser.error("provide a local rlog.zst or --public")
  if args.public:
    verify_public()
  else:
    verify(args.path)
