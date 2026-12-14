# FPGA PUF Suite: Ring-Oscillator PUF and XOR PUF on Basys 3

Two Physical Unclonable Function (PUF) implementations for the **Digilent Basys 3** (Xilinx Artix-7 `XC7A35T-1CPG236C`), each with Verilog RTL, constraints, and a Python host script for collecting challenge-response pairs (CRPs) over UART.

This file is both the **project overview** and the **user manual**: Part A explains what is in the repo, and Part B walks through building, running and evaluating each design.

| | [`RO_puf`](RO_puf) | [`XOR_puf`](XOR_puf) |
|---|---|---|
| Type | Phase-detection ring-oscillator PUF (PDRO-PUF) | Cross-coupled XOR (bistable latch) PUF |
| PUF class | Strong-style: 2^20 challenges | Weak PUF: 128 fixed bits, re-indexed by the challenge |
| Challenge | 20 bits (four 5-bit selectors) | 32 bits (only bits [13:0] affect the output, giving 8,192 distinct selections, see [Known limitations](#8-known-limitations-and-things-to-be-aware-of)) |
| Response | 1 bit per challenge | 64 bits per challenge |
| Interaction | Board sweeps all challenges by itself and streams results out | PC sends a challenge, board answers (request/response) |
| UART | 921,600 baud, FPGA to PC only | 115,200 baud, both directions |
| Measured Intra-HD | 1.519 % (±0.0158 %) over 25 sweeps | 1.50 % |
| Measured uniformity | 66.06 % | 39.05 % |
| Uniqueness (Inter-HD) | not measured | 47.81 % (stated in the report abstract) |
| Reference design | Lee et al., ICTC 2018 | Della Sala et al., IEEE TCAS-II 2022; Samal et al., Eng. Proc. 118(1), 61 (2025) |

---

## Table of contents

**Part A: Overview**
1. [Repository layout](#1-repository-layout)
2. [Background in one minute](#2-background-in-one-minute)
3. [RO-PUF design](#3-ro-puf-design)
4. [XOR-PUF design](#4-xor-puf-design)

**Part B: User manual**
5. [What you need](#5-what-you-need)
6. [Running the RO-PUF](#6-running-the-ro-puf)
7. [Running the XOR-PUF](#7-running-the-xor-puf)
8. [Known limitations and things to be aware of](#8-known-limitations-and-things-to-be-aware-of)
9. [Troubleshooting](#9-troubleshooting)
10. [References](#10-references)

---

# Part A: Overview

## 1. Repository layout

```
PUF/
├── README.md                          <- this file
├── Develop a PUF-based mutual authentication framework for different.pptx
│
├── RO_puf/                            Phase-detection ring-oscillator PUF
│   ├── puf_uart_top.v                 Top level (synthesis top): sweep engine + PUF + UART
│   ├── crp_engine.v                   FSM: sweeps all 2^20 challenges, packs bits, feeds UART
│   ├── pdro_puf_top.v                 The PUF core (2 RO blocks, 2 phase detectors, 2 counters)
│   ├── acquisition_ctrl.v             Per-challenge timing FSM (IDLE/RUN/SETTLE/DONE)
│   ├── ro_block.v                     32 RO cells + two 32:1 muxes (target / reference)
│   ├── ro_cell.v                      One ring oscillator (AND + 5 inverters + /2 flip-flop)
│   ├── clk_divider.v                  Extra /4 clock divider
│   ├── phase_detector.v               D flip-flop: samples target clock on reference edge
│   ├── event_counter.v                Counts phase-detector hits, async clear per challenge
│   ├── uart_tx.v                      8N1 transmitter, 921,600 baud
│   ├── puf_basys3_fixed.xdc           Constraints file (pins + combinational-loop allowance)
│   ├── collect_crp.py                 Host script: receives sweeps, writes CSV files
│   ├── RO_puf_documentation.pdf       Project report with results
│   ├── Implementing_a_phase_detection_ring_oscillator_PUF_on_FPGA_H.pdf   Reference paper
│   └── Demo_RO_PUF.mp4                Demo video
│
└── XOR_puf/                           Cross-coupled XOR PUF
    ├── puf_uart_top.v                 Top level (synthesis top): UART <-> PUF controller
    ├── xor_puf_ctrl.v                 FSM: CLEAR -> EVAL -> SAMPLE -> DONE
    ├── xor_puf_pool.v                 128 xor_puf_cell instances
    ├── xor_puf_cell.v                 Two cross-coupled LUT3 gates (one PUF bit)
    ├── index_selector.v               Maps (challenge, bit position) to a pool cell
    ├── uart_rx.v / uart_tx.v          8N1 UART, 115,200 baud
    ├── basys3_puf.xdc                 Constraints
    ├── pc_crp_logger.py               Host script: sends challenges, logs responses
    ├── crps.csv                       Sample capture: 50 challenges x 10 repeats = 500 rows
    ├── XOR_PUF_documentation.pdf      Project report with results
    ├── engproc-118-00061 (1).pdf      Reference paper
    └── Demo_XOR_PUF.mp4               Demo video
```

Both folders contain a module called `puf_uart_top`. They are **independent Vivado projects**. Never add both folders' sources to the same project.

## 2. Background in one minute

A PUF turns tiny, uncontrollable manufacturing differences in silicon into a chip-unique digital fingerprint. You apply a **challenge**, and the chip returns a **response** that is repeatable on the same chip but different on other chips.

Three metrics are used throughout this repo:

| Metric | Meaning | Ideal |
|---|---|---|
| **Intra-HD** (reliability) | How often the same challenge gives a different response on the same chip. Steadiness = 100 % minus Intra-HD. | 0 % |
| **Uniformity** | Fraction of response bits that are `1`. | 50 % |
| **Uniqueness (Inter-HD)** | How different the responses of two different chips are for the same challenges. | 50 % |

## 3. RO-PUF design

### 3.1 Idea

A classical RO-PUF with 64 oscillators can only form C(64,2) = 2,016 pairs. This design splits the 64 oscillators into two blocks of 32 and selects **a target and a reference oscillator from each block** (4 × 5-bit selectors = 20-bit challenge). The two phase detectors are cross-wired, which yields 32⁴ = **1,048,576 challenges** from the same hardware.

### 3.2 Block diagram

```mermaid
flowchart LR
    subgraph B0[BLOCK 0: 32 RO cells]
        M0T[mux target_sel0] --> T0[T0]
        M0R[mux ref_sel0] --> R0[R0]
    end
    subgraph B1[BLOCK 1: 32 RO cells]
        M1T[mux target_sel1] --> T1[T1]
        M1R[mux ref_sel1] --> R1[R1]
    end
    T0 --> PD0[PD0: D-FF, clocked by R1]
    R1 --> PD0
    T1 --> PD1[PD1: D-FF, clocked by R0]
    R0 --> PD1
    PD0 --> C0[Counter 0, clocked by R1]
    PD1 --> C1[Counter 1, clocked by R0]
    C0 --> CMP{Counter0 > Counter1}
    C1 --> CMP
    CMP --> RESP[1-bit response]
```

- **Challenge decoding** (`pdro_puf_top.v`): `challenge[4:0]` = `target_sel0`, `[9:5]` = `ref_sel0`, `[14:10]` = `target_sel1`, `[19:15]` = `ref_sel1`.
- **Clock chain**: each `ro_cell` divides its ring by 2, then `clk_divider` (`DIV_STAGES=2`) divides by 4 more, for a total of ÷8 before the phase detectors.
- **Phase detector**: a D flip-flop with D = target clock and CLK = reference clock. The output is `1` if the target is high at the reference rising edge.
- **Response**: `1` if `counter0 > counter1`, else `0`.

### 3.3 Per-challenge timing (`acquisition_ctrl.v`)

| State | What happens | Duration |
|---|---|---|
| IDLE | Rings off. `start` pulse also asynchronously clears both counters. | until `start` |
| RUN | `osc_enable=1`, counters accumulate | `ACQ_CYCLES` = 5000 clocks (50 µs) |
| SETTLE | Rings off, wait so the ring-derived clocks go static | `SETTLE_CYCLES` = 5000 clocks (50 µs) |
| DONE | `sample` strobe latches the comparator result, `valid` pulses | 1 clock |

About 10,010 clocks (~100 µs) per challenge, so **one full sweep of 1,048,576 challenges takes about 105 seconds**.

### 3.4 Data format sent to the PC (`crp_engine.v`)

- 4 sync bytes: `0xAA 0x55 0xAA 0x55`
- 131,072 data bytes (1,048,576 bits ÷ 8)
- Byte `i`, bit `b` (0 = LSB) holds the response of challenge `8*i + b`.

### 3.5 Results (from `RO_puf_documentation.pdf`)

25 full sweeps = 26,214,400 evaluated bits.

| Metric | Measured | Ideal |
|---|---|---|
| Intra-HD | 1.5190 % (±0.0158 %) | 0 % |
| Steadiness | 98.4798 % | 100 % |
| Uniformity | 66.0649 % | 50 % |
| Uniqueness | not measured | 50 % |

The report attributes the bias towards `1` to Vivado's automatic placement: Block 0 ends up with shorter average wire delay than Block 1, so Counter 0 wins in about 66 % of challenges. Manual floorplanning (LOC/RLOC) is the suggested fix.

Resource use on the XC7A35T: 584 LUTs (2.80 %), 2,194 slice registers (0.52 %), 16 F7 muxes, 6 IOBs. Timing met: WNS 5.459 ns, WHS 0.170 ns.

## 4. XOR-PUF design

### 4.1 Idea

Each PUF cell is two cross-coupled LUT3 gates. With both excitation inputs tied to `1`, the cell is a bistable latch with two legal states, `(o1,o2) = (1,0)` or `(0,1)`. When `r_eval` rises from 0 to 1, tiny delay differences between the two LUTs decide which state wins. That outcome is chip-specific and, on the same chip, highly repeatable.

```
o1 = r_eval AND (1 XOR o2)      -> LUT3, INIT = 8'h60
o2 = r_eval AND (1 XOR o1)      -> LUT3, INIT = 8'h60
```

The cell must not use two **different** excitation values: that makes the loop a ring oscillator that never settles (explained in the comments of `xor_puf_cell.v`).

### 4.2 Block diagram

```mermaid
flowchart LR
    PC[PC: pc_crp_logger.py] -- 4 bytes challenge, MSB first --> RX[uart_rx]
    RX --> TOP[puf_uart_top FSM]
    TOP --> CTRL[xor_puf_ctrl]
    CTRL -- r_eval --> POOL[xor_puf_pool: 128 x xor_puf_cell]
    POOL -- resp_raw 128 bits --> CTRL
    SEL[index_selector] -- index --> CTRL
    CTRL -- 64-bit response --> TOP
    TOP --> TX[uart_tx]
    TX -- 8 bytes response, MSB first --> PC
```

### 4.3 Controller FSM (`xor_puf_ctrl.v`)

| State | `r_eval` | Duration | Purpose |
|---|---|---|---|
| S_IDLE | 0 | until `start` | wait |
| S_CLEAR | 0 | `CLEAR_CYCLES` = 4 | force every cell to a known state before **every** challenge |
| S_EVAL | 1 | `SETTLE_CYCLES` = 16 | let all 128 races resolve |
| S_SAMPLE | 1 | 64 clocks | shift 64 selected bits into the response register |
| S_DONE | 0 | 1 | publish `response`, pulse `resp_valid` |

### 4.4 Challenge to response (`index_selector.v`)

The 128 cell outputs are a fixed fingerprint. The challenge only decides **which cell feeds each of the 64 response bits**:

```
index(bit_index) = ((challenge[6:0] + bit_index) XOR challenge[13:7])  mod 128
```

`bit_index` runs 0..63; the first selected bit becomes the MSB of the response.

### 4.5 UART protocol (`puf_uart_top.v`)

1. PC sends **4 bytes** (32-bit challenge, **MSB first**).
2. The board evaluates the PUF.
3. The board replies with **8 bytes** (64-bit response, **MSB first**).
4. The board returns to waiting for a challenge. Bytes sent while it is still replying are ignored.

### 4.6 Results (from `XOR_PUF_documentation.pdf`, reproduced from `crps.csv`)

| Metric | Measured | Ideal |
|---|---|---|
| Intra-HD (BER) | 1.50 % | 0 % |
| Reliability | 98.50 % | 100 % |
| Uniformity | 39.05 % | 50 % |
| Uniqueness (Inter-HD) | 47.81 % (abstract) | 50 % |

The sample capture [`XOR_puf/crps.csv`](XOR_puf/crps.csv) (50 challenges × 10 repeats) gives Intra-HD = 1.50 % and uniformity = 39.05 % when recomputed with the snippet in section 7.5, which matches the report.

Resource use: 527 LUTs (2.53 %), 298 slice registers (0.71 %), 4 IOBs. Timing met: WNS 3.087 ns, WHS 0.140 ns.

---

# Part B: User manual

## 5. What you need

**Hardware**
- Digilent Basys 3 board and a micro-USB cable. The USB port provides power, programming and the serial port.

**Software**
- Xilinx Vivado with Artix-7 support. The sources use the UNISIM primitives `LUT1`, `LUT2` and `LUT3`, so they are Xilinx-specific.
- Python 3.8 or newer.
- `pyserial`: `python3 -m pip install pyserial`

**Basys 3 controls used**

| Control | Pin | RO-PUF | XOR-PUF |
|---|---|---|---|
| 100 MHz clock | W5 | `clk` | `clk` |
| BTNC (centre) | U18 | `rst` (active high) | `rst` (active high) |
| BTNU (up) | T18 | `run`: start a sweep | not used |
| LED0 | U16 | `done_led` | not used |
| LED1 | E19 | `busy_led` | not used |
| USB-UART, FPGA to PC | A18 | `uart_tx_pin` | `tx` |
| USB-UART, PC to FPGA | B18 | not used | `rx` |

## 6. Running the RO-PUF

### 6.1 Build the bitstream in Vivado

1. Create a new RTL project. Select part **`xc7a35tcpg236-1`** (Basys 3).
2. Add every `.v` file from `RO_puf/` as design sources.
3. Set **`puf_uart_top`** as the top module.
4. Add **`puf_basys3_fixed.xdc`** as the constraints file. It sets the pins and `ALLOW_COMBINATORIAL_LOOPS` (note the spelling) on the 64 ring loops.
5. Recommended Vivado settings to stop the inverter chains being merged or retimed:
   - Synthesis, More Options: `-keep_equivalent_registers -no_lc`
   - Implementation, `opt_design` directive: `Explore`
6. Run Synthesis, Implementation, Generate Bitstream.
7. Check the Messages and DRC reports. The rings are intentional combinational loops, so any `LUTLP-1` error means the loop constraint did not match any nets. See [Troubleshooting](#9-troubleshooting).

### 6.2 Program the board

Open Hardware Manager, connect to the board, and program the generated `.bit` file.

### 6.3 Find the serial port

| OS | How |
|---|---|
| Windows | Device Manager, Ports, "USB Serial Port (COMx)" |
| Linux | `ls /dev/ttyUSB*` (the Basys 3 exposes two; the UART is usually the second) |
| macOS | `ls /dev/cu.usbserial-*` |

### 6.4 Configure the host script (one-time edit)

[`collect_crp.py`](RO_puf/collect_crp.py) has an `OUTPUT_DIR` variable near the top that is left blank (`" "`). The script exits with an error until you set it:

```python
OUTPUT_DIR = " "   # set this to your output folder
```

Set it to a folder on your machine before the first run, for example `OUTPUT_DIR = "./Outputs"`. The script creates the folder if it does not exist.

### 6.5 Collect data

```bash
cd RO_puf
python3 collect_crp.py <PORT>
# examples
python3 collect_crp.py COM3
python3 collect_crp.py /dev/ttyUSB1
```

The script runs **once** and collects the **complete** CRP set of all 1,048,576 challenges in a single sweep:

1. It prints `Press BTNU on Basys3 to start the sweep...`
2. **Press BTNU** on the board. LED1 (busy) lights up and the script locks onto the `AA 55 AA 55` header.
3. A progress line shows CRP count, rate and ETA. Expect **about 105 s for the sweep**.
4. When the sweep ends, LED0 (done) lights, LED1 turns off, and the script writes `OUTPUT_DIR/crp_all.csv` and exits.

The FSM stays in `DONE` until reset, so press **BTNC (reset)** before starting another sweep.

Limits built into the script: it waits up to 300 s for the header and 60 s for each data read. If either is exceeded it exits with an error. An existing `crp_all.csv` is overwritten, so move or rename it first if you want to keep it (for example when repeating the sweep for Intra-HD, see 6.7).

### 6.6 Output format

`crp_all.csv` has 1,048,576 rows:

```
challenge,response
0,1
1,0
...
```

`challenge` is the 20-bit value described in section 3.2.

### 6.7 Evaluating reliability and uniformity

The repo has no analysis script for the RO-PUF. **Uniformity** can be computed from the single `crp_all.csv`. **Intra-HD** compares the same challenges across repeated sweeps, so it needs at least two sweeps. To get them, run the script again after each sweep (reset the board first) and rename the output between runs, for example `sweep_1.csv`, `sweep_2.csv`. The report used 25 sweeps.

This snippet computes uniformity and the average pairwise Intra-HD over the CSV files you pass it:

```python
import glob
import numpy as np

files = sorted(glob.glob("Outputs/sweep_*.csv"))     # or ["Outputs/crp_all.csv"] for uniformity only
runs = np.stack([np.loadtxt(f, delimiter=",", skiprows=1, usecols=1, dtype=np.uint8)
                 for f in files])                    # shape: (num_files, 1048576)
n = len(runs)

print(f"Uniformity: {100 * runs.mean():.4f} %")
if n > 1:
    intra = [np.mean(runs[i] != runs[j]) for i in range(n) for j in range(i + 1, n)]
    print(f"Intra-HD  : {100 * np.mean(intra):.4f} %")
else:
    print("Intra-HD  : needs at least two sweeps")
```

Inter-HD needs the same sweep from a **second physical board**: compare the CSV files from the two boards.

### 6.8 Changing parameters

| What | Where | Notes |
|---|---|---|
| Acquisition window | **Two** literals `32'd5000` in `puf_uart_top.v` (the `.acq_cycles` ports of `u_engine` and `u_puf`) | The `ACQ_CYCLES` parameter in the same file is **not connected**, so editing it alone has no effect. Longer window means lower Intra-HD but longer sweeps. |
| Settle time | `SETTLE_CYCLES` in `acquisition_ctrl.v` | Not exposed at the top level. |
| Baud rate | `BAUD_RATE` in `puf_uart_top.v` **and** `BAUD_RATE` in `collect_crp.py` | Lower both to 115200 if your adapter or OS cannot do 921,600. |
| Number of rings or inverters | `N`, `SEL_BITS`, `NUM_INV` | `SEL_BITS` must equal log2(N), and the challenge width becomes `4*SEL_BITS`. The top level passes `CHW = 4*SEL_BITS` to the engine, but the `acq_cycles` and `challenge` plumbing was only tested at the defaults (32, 5, 5). `NUM_INV` must be odd. |
| Counter width | `CNT_WIDTH` | Must hold the maximum count within the acquisition window. |

## 7. Running the XOR-PUF

### 7.1 Build the bitstream in Vivado

1. Create a new RTL project with part **`xc7a35tcpg236-1`**.
2. Add every `.v` file from `XOR_puf/` as design sources.
3. Set **`puf_uart_top`** as the top module.
4. Add **`basys3_puf.xdc`** as the constraints file.
5. Run Synthesis, Implementation, Generate Bitstream.
6. **Check the Messages tab.** The constraints use wildcards (`*u_pool/gen_cell*u_cell/o1`) that depend on the synthesized hierarchy names. Confirm that the `ALLOW_COMBINATORIAL_LOOPS` line matched real nets. If not, correct the pattern after viewing the actual names in the Schematic or Device view.
7. **Check placement** (see [limitations](#8-known-limitations-and-things-to-be-aware-of)).

### 7.2 Program the board

Open Hardware Manager and program the `.bit` file. After programming, press **BTNC** once to reset the FSM.

### 7.3 Collect CRPs

One run of the script collects the **complete** CRP set. It sends every challenge that can influence the response, once each, and writes the responses to one CSV:

```bash
cd XOR_puf
python3 pc_crp_logger.py --port <PORT> --out crps_all.csv
```

Only `challenge[13:0]` matters (2^14 = 16,384 values, see [limitations](#8-known-limitations-and-things-to-be-aware-of)), and those 16,384 values produce only 8,192 distinct selections because challenges pair up. The script sends all 16,384 as `0x00000000` to `0x00003FFF`, which covers every distinct response. Challenges that differ only in bits [31:14] give identical responses, so sending them would add no new CRPs.

| Option | Default | Meaning |
|---|---|---|
| `--port` | required | `COMx`, `/dev/ttyUSB1`, `/dev/cu.usbserial-…` |
| `--repeats` | 1 | times each challenge is sent. Leave at 1 for a plain CRP database; use 2 or more only if you want Intra-HD from the same capture |
| `--out` | `crps_all.csv` | output CSV |
| `--timeout` | 1.0 s | per-response read timeout |

The script waits 2 s after opening the port, then sends the challenges in order and prints one line per exchange. Responses are 8 bytes; a shorter read raises a `TimeoutError`.

Each exchange takes about 1 ms. The UART dominates: 12 bytes at 115,200 baud, versus a PUF evaluation of under 100 clocks. The full 16,384-challenge pass therefore takes on the order of 20 seconds.

> Running the script with an existing file name **overwrites** it. The sample capture [`crps.csv`](XOR_puf/crps.csv) is not touched unless you pass `--out crps.csv`.

### 7.4 Output format

```
challenge_hex,trial,response_hex,response_bin64
00000000,0,...,...
00000001,0,...,...
...
00003FFF,0,...,...
```

### 7.5 Evaluating reliability and uniformity

This snippet computes uniformity from any capture, and Intra-HD whenever a challenge appears more than once (a `--repeats N` capture with N > 1, or several single-pass files concatenated). Point it at your CSV. It reproduces the report numbers from the sample capture `crps.csv`:

```python
import csv
from collections import defaultdict
from itertools import combinations

groups = defaultdict(list)
for row in csv.DictReader(open("crps_all.csv")):    # or "crps.csv" for the sample capture
    groups[row["challenge_hex"]].append(int(row["response_hex"], 16))

ones = [bin(r).count("1") / 64 for v in groups.values() for r in v]
print(f"Uniformity: {100 * sum(ones) / len(ones):.2f} %")

dist = [bin(a ^ b).count("1") / 64 for v in groups.values() for a, b in combinations(v, 2)]
if dist:
    print(f"Intra-HD  : {100 * sum(dist) / len(dist):.2f} %")
else:
    print("Intra-HD  : needs repeated responses for the same challenge (use --repeats N)")
```

For **Inter-HD (uniqueness)**, program a second board, send the **same** challenges, and compute the average Hamming distance between the two boards' responses. The target is about 50 %.

### 7.6 Changing parameters

| Parameter | Default | Where | Effect |
|---|---|---|---|
| `POOL_N` | 128 | `puf_uart_top.v` | Number of cells. Must be a power of two (`index_selector` relies on mod-2^k wraparound). |
| `RESP_WIDTH` | 64 | `puf_uart_top.v` | Response length. A multiple of 8 is required for the byte framing, and the `bit_index` counter in `xor_puf_ctrl.v` is 6 bits wide, so 64 is the maximum without further edits. |
| `CLEAR_CYCLES` | 4 | `puf_uart_top.v` | Clear time before each evaluation. |
| `SETTLE_CYCLES` | 16 | `puf_uart_top.v` | Evaluate time. If Intra-HD gets *worse* when you raise it, suspect placement or clearing, not the value. |
| `CLKS_PER_BIT` | 868 | `uart_rx.v`, `uart_tx.v` | 868 gives 115,200 baud at 100 MHz. If you change it, change `BAUD` in `pc_crp_logger.py` too. |

## 8. Known limitations and things to be aware of

These are observations from reading the code and reports, not criticisms. Knowing them avoids wasted debugging time.

**Both designs**
- **Placement controls the quality.** Both PUFs rely on matched physical delays. Vivado's automatic placement introduces a systematic bias (RO uniformity 66 %, XOR uniformity 39 %). Neither folder contains RLOC/LOC constraints; `basys3_puf.xdc` explains why and what to do. Check the Device view before trusting a uniqueness result.
- **Behavioural simulation cannot validate either PUF.** Simulated gates have no real delay variation, so the race outcome is deterministic. Simulation only proves the FSM and UART framing.
- **Uniqueness has only been reported for the XOR-PUF**, and only as a number in the report abstract. The RO-PUF report lists it as not measured.
- **Raw PUF output is biased and not error-corrected.** Using it as a cryptographic key needs a fuzzy extractor or other error correction plus hashing, as the RO report suggests as future work.

**RO-PUF**
- The `ACQ_CYCLES` parameter in `puf_uart_top.v` is unused (see section 6.8).
- `collect_crp.py` requires you to set `OUTPUT_DIR` before the first run (section 6.4).
- The ~937 counts per counter estimate in the `puf_uart_top.v` header comment is a design estimate, not a measurement.
- The board does not accept a new `run` until it has been reset after finishing.

**XOR-PUF**
- **Only challenge bits [13:0] influence the response.** `index_selector` uses `challenge[6:0]` and `challenge[13:7]`; bits [31:14] are accepted over UART and ignored. Only 2^14 = 16,384 challenge values differ, and they give just **8,192 distinct index selections**: flipping `challenge[6]` and `challenge[13]` together leaves the selection unchanged (adding 64 mod 128 and XOR-ing with 64 both flip index bit 6 and cancel). This is a limitation of the mapping function, not a speed or area issue. Using all 32 bits would need a different mapping, and would still draw on the same 128 physical bits. `XOR_PUF_documentation.pdf` describes a 32-bit challenge and gives the formula (equation 1), but does not say the upper bits are ignored.
- It is a **weak PUF**: 128 fixed bits in total. Every response is a re-ordered subset of the same fingerprint, so different challenges are *not* independent. Enrol and use only as many CRPs as you need.
- `index_selector` is a simple, auditable mixing function, **not a cryptographic hash**.
- The board ignores bytes sent while it is returning a response. Always read all 8 response bytes before sending the next challenge (the Python logger does this).
- `basys3_puf.xdc` describes a false-path for the cell race but contains no `set_false_path` command. Timing met in the report; add one only if your Vivado run complains.

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Vivado DRC error `LUTLP-1` (combinational loop) | The loop constraint matched no nets | RO: make sure `puf_basys3_fixed.xdc` is the active constraints file. XOR: check wildcard names against the real hierarchy. The property is spelled `ALLOW_COMBINATORIAL_LOOPS`. |
| Synthesis removes or merges inverters (RO) | Optimisation of the combinational loop | Keep the `DONT_TOUCH` / `KEEP` attributes in `ro_cell.v`; apply the recommended synthesis options in 6.1. |
| `collect_crp.py` prints "Set OUTPUT_DIR..." | `OUTPUT_DIR` is still blank | Set it (6.4). |
| RO script prints "Sync header timed out" | Run not started, wrong port, wrong baud | Press BTNU, check the port, confirm both sides use 921,600 baud. |
| RO script: "Timed out waiting for data" or incomplete data | USB adapter cannot sustain 921,600 baud, or board was reset mid-sweep | Lower the baud rate on both sides, do not press BTNC during a sweep. |
| A second RO sweep never starts | FSM is in `DONE` until reset | Press BTNC, then BTNU. |
| XOR logger: `TimeoutError: Expected 8 bytes` | Board not in `S_RX_CHAL`, wrong port or baud, bytes lost | Press BTNC to reset, check `--port`, make sure baud is 115,200. The 2 s wait after opening the port lets the board settle. |
| Responses identical for every challenge, or Intra-HD near 0 % / Inter-HD near 0 % or 100 % | Bias from asymmetric placement, or a loop optimised away | Inspect cell placement in the Device view; add RLOC or Pblock constraints (UG903). |
| XOR Intra-HD gets worse with larger `SETTLE_CYCLES` | Clear/placement problem, not a timing one | Check `CLEAR_CYCLES` and placement before tuning further. |
| Serial port busy / permission denied | Another program owns the port, or missing group rights on Linux | Close terminal programs; add yourself to `dialout` on Linux. |

## 10. References

1. S. Lee, M.-K. Oh, Y. Kang, D. Choi, "Implementing a phase detection ring oscillator PUF on FPGA," *2018 International Conference on Information and Communication Technology Convergence (ICTC)*, Jeju, 2018, pp. 845-847, doi:10.1109/ICTC.2018.8539624. (PDF in `RO_puf/`)
2. L. Samal, R. Kori, K. Mahapatra, "A Secure FPGA-Based IoT Gateway for Smart Home Automation Using PUF-Based Authentication," *Engineering Proceedings*, vol. 118, no. 1, p. 61, 2025, doi:10.3390/ECSA-12-26512. (PDF in `XOR_puf/`)
3. Della Sala, Bellizia, Scotti, "A Lightweight FPGA Compatible Weak-PUF Primitive Based on XOR Gates," *IEEE TCAS-II*, 2022. (cited in `xor_puf_cell.v`)
4. R. Harshavardhan, *Design, Implementation, and Evaluation of a 20-bit Phase-Detection Ring Oscillator PUF*, `RO_puf/RO_puf_documentation.pdf`.
5. R. Harshavardhan, *Design, Implementation, and Evaluation of a Lightweight Cross-Coupled XOR PUF*, `XOR_puf/XOR_PUF_documentation.pdf`.
6. Demo videos: `RO_puf/Demo_RO_PUF.mp4`, `XOR_puf/Demo_XOR_PUF.mp4`.
