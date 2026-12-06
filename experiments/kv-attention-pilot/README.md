# KV page assembly experiment

**Question.** Can the host-visible completion arrive sooner if the controller
issues the next SRAM word address while collecting the previous registered
word? The physical memory remains single-port. The kernel, memory map, 100 MHz
constraint and fixed host polling schedule are shared.

**Frozen inputs.** System commit `47d32bdebb821cc00fa102441b320fb979d913fa`
contains the evaluator, register map, oracle vectors and board wrapper.
Candidate `0c61faad5cbb927deedabb11cd59f781868f3216` changes the page
controller. The 36 Gemma cases cover three prompts, four decode steps and
three layers using four quantized lanes from one head. The other 14 queries
check extremes, masks and seeded cases.

**Acceptance.** Every case must return the expected error, denominator,
numerators and identity, and every timed query must finish once. Sum the
accepted START-to-observed-DONE response cycles on the fixed Gemma workload.
The score excludes host loading and result collection. Use the nonnegative
setup and hold slack and detailed routing checks for ASIC physical acceptance.

**Result.** Baseline and candidate both passed. The aggregate fell from 2,844
to 2,628 cycles. For one four-page query, FETCH fell from 28 to 4 cycles,
COLLECT stayed at 28, SEND rose from 22 to 40, and WAIT_RESULT stayed at 21.
The complete observed interval fell from 103 to 97 cycles. The SEND state holds
the assembled page until the kernel is ready. Measure kernel state occupancy
during that handshake before changing its input buffering.

**Physical evidence.** The baseline KV260 bitstream passed 50 queries at a
runtime clock of 99,999,999 Hz. Its routed slack was +4.244 ns setup and
+0.017 ns hold, with 1,452 LUTs and 2,328 registers. Bitgen reported a
SmartConnect no-routable-loads warning. The deployed bitstream payload SHA-256
was `ac4886f37d0e6d9bc34dc1ec3deb1b16c5fad2c1e4847f89417f15e3b8273a0c`.
The candidate has an independent ASIC gate-level functional replay of all
50 queries. Its physical FPGA comparison and workload-activity power
measurement remain open.

**Reproduce.** Use the trusted system checkout and fetch the experiment branch.
Run the qualifier with the two exact commits above, selecting `--target rtl`,
`gds` or `kv260` and a fresh output directory. Set `--state-profile` to
reproduce the tables for this controller. See the [workflow](../../scripts/agent-harness/README.md).
