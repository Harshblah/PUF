#!/usr/bin/env python3
"""
pc_crp_logger.py

Sends every challenge that can influence the response to the Basys 3 over
UART, once each, and logs the 64-bit PUF responses to a CSV. This is the
complete CRP set of the design.

index_selector.v only uses challenge bits [13:0], so there are 2**14 =
16,384 effective challenges (8,192 distinct index selections, because
flipping challenge bits 6 and 13 together changes nothing). They are sent
as 32-bit values 0x00000000 .. 0x00003FFF (upper bits zero).

Usage:
    pip install pyserial
    python pc_crp_logger.py --port COM5 --out crps_all.csv

Optional: --repeats N sends each challenge N times (default 1). Repeats are
only needed if you want to measure Intra-HD (bit-flip rate for a fixed
challenge) from the log.
"""
import argparse
import csv
import struct
import sys
import time

import serial

BAUD = 115200
CHAL_BYTES = 4
RESP_BYTES = 8
EFFECTIVE_CHAL_BITS = 14   # index_selector.v uses challenge[13:0] only


def send_challenge(ser: serial.Serial, challenge: int) -> int:
    ser.write(struct.pack(">I", challenge))
    resp = ser.read(RESP_BYTES)
    if len(resp) != RESP_BYTES:
        raise TimeoutError(
            f"Expected {RESP_BYTES} bytes, got {len(resp)}. "
            "Check baud rate / cable / that the FSM is in S_RX_CHAL."
        )
    return int.from_bytes(resp, "big")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="e.g. COM5 or /dev/ttyUSB1")
    ap.add_argument("--repeats", type=int, default=1,
                     help="times each challenge is sent (default 1; >1 only for Intra-HD measurement)")
    ap.add_argument("--out", default="crps_all.csv")
    ap.add_argument("--timeout", type=float, default=1.0)
    args = ap.parse_args()

    ser = serial.Serial(args.port, BAUD, timeout=args.timeout)
    time.sleep(2.0)  # let the FPGA UART settle / board reset from DTR toggle

    challenges = range(1 << EFFECTIVE_CHAL_BITS)

    with open(args.out, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["challenge_hex", "trial", "response_hex", "response_bin64"])

        for c in challenges:
            for trial in range(args.repeats):
                r = send_challenge(ser, c)
                writer.writerow([
                    f"{c:08X}", trial, f"{r:016X}", f"{r:064b}"
                ])
                print(f"challenge={c:08X} trial={trial} response={r:016X}")

    ser.close()
    print(f"\nWrote {len(challenges) * args.repeats} rows to {args.out}")
    if args.repeats > 1:
        print("Next: compute Intra-HD from repeated rows for the SAME challenge "
              "before trusting uniformity/uniqueness numbers.")


if __name__ == "__main__":
    sys.exit(main())
