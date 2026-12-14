#!/usr/bin/env python3
"""
collect_crp.py – Collect all 1,048,576 PUF challenge-response pairs (CRPs)
                 from the Basys3 board in a single sweep and save them
                 to OUTPUT_DIR/crp_all.csv

Usage:
    python collect_crp.py <PORT>

Example:
    python collect_crp.py COM3
"""

import serial
import sys
import os
import time

# ── Configuration & Constants ────────────────────────────────────────────────
BAUD_RATE        = 921_600
HEADER           = bytes([0xAA, 0x55, 0xAA, 0x55])
TOTAL_CHALLENGES = 1 << 20                  # 1,048,576
TOTAL_BYTES      = TOTAL_CHALLENGES // 8     # 131,072 bytes

HDR_TIMEOUT_S    = 300
DATA_TIMEOUT_S   = 60

OUTPUT_DIR       = " "   # <-- set this to the folder where crp_all.csv should be saved
CSV_FILENAME     = "crp_all.csv"


def find_header(ser: serial.Serial) -> bool:
    """Wait for sync header (0xAA 0x55 0xAA 0x55)."""
    buf = bytearray()
    deadline = time.time() + HDR_TIMEOUT_S
    while time.time() < deadline:
        b = ser.read(1)
        if not b:
            continue
        buf.extend(b)
        if buf[-4:] == bytearray(HEADER):
            return True
    return False


def receive_data(ser: serial.Serial) -> bytes:
    """Read exactly TOTAL_BYTES with progress display."""
    data = bytearray()
    ser.timeout = DATA_TIMEOUT_S
    t0 = time.time()

    while len(data) < TOTAL_BYTES:
        remaining = TOTAL_BYTES - len(data)
        chunk = ser.read(min(4096, remaining))
        if not chunk:
            print("\nERROR: Timed out waiting for data.")
            return bytes()
        data.extend(chunk)

        pct       = 100.0 * len(data) / TOTAL_BYTES
        crps_done = len(data) * 8
        elapsed   = time.time() - t0
        rate      = crps_done / elapsed if elapsed > 0 else 0
        eta       = (TOTAL_CHALLENGES - crps_done) / rate if rate > 0 else 0
        print(f"\r  {pct:5.1f}%  {crps_done:>10,} / {TOTAL_CHALLENGES:,} CRPs"
              f"   {rate/1e3:5.1f} kCRP/s   ETA {eta:4.0f}s",
              end='', flush=True)

    print()
    return bytes(data)


def decode_and_save_csv(raw: bytes, csv_path: str) -> None:
    """Unpack raw byte stream into challenge,response CSV."""
    lines = []
    with open(csv_path, 'w', buffering=1 << 20) as f:
        f.write("challenge,response\n")
        for i, byte in enumerate(raw):
            for b in range(8):
                challenge = i * 8 + b
                response  = (byte >> b) & 1
                lines.append(f"{challenge},{response}\n")
            if len(lines) >= 100_000:
                f.writelines(lines)
                lines.clear()
        if lines:
            f.writelines(lines)


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    port = sys.argv[1]

    if not OUTPUT_DIR.strip():
        print("ERROR: Set OUTPUT_DIR at the top of collect_crp.py before running.")
        sys.exit(1)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Opening {port} at {BAUD_RATE} baud...")
    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=1)
    except serial.SerialException as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    csv_path = os.path.join(OUTPUT_DIR, CSV_FILENAME)

    print("=" * 65)
    print(f" Ready to collect all {TOTAL_CHALLENGES:,} CRPs (one sweep).")
    print(" Output file:", csv_path)
    print("=" * 65)

    ser.reset_input_buffer()
    print("\nPress BTNU on Basys3 to start the sweep...")

    if not find_header(ser):
        print("ERROR: Sync header timed out. Exiting.")
        ser.close()
        sys.exit(1)

    t_start = time.time()
    raw = receive_data(ser)
    ser.close()

    if len(raw) != TOTAL_BYTES:
        print(f"ERROR: Incomplete data ({len(raw)} / {TOTAL_BYTES} bytes).")
        sys.exit(1)

    elapsed = time.time() - t_start
    print(f"  Received in {elapsed:.2f}s. Decoding & saving to {CSV_FILENAME}...")
    decode_and_save_csv(raw, csv_path)

    print("\n" + "=" * 65)
    print(f" Successfully collected all {TOTAL_CHALLENGES:,} CRPs → {csv_path}")
    print("=" * 65)


if __name__ == "__main__":
    main()