# Optional HP2 fused feed-forward DMA command

The combined image can enable the one-token fused Gemma FFN from source
`dbe58a25d3d0e7c630987c21f6d526ffcf15f754`. Keep the existing image as the
projection-only build by default. The fused variant reuses the PFL HP2 reader,
command validation, result banks and compact writeback engine.

| ID | Contract |
| --- | --- |
| FUS-1 | When built with the fused engine, `0x58` returns `0x46555301` and `0x5c` holds operation 0 for projection or 1 for fused FFN, defaulting to 0 after reset. A projection-only build returns zero and rejects an attempt to enable fusion. Write mode only while idle. |
| FUS-2 | For operation 1 require width 20 blocks, 640 output rows, one position, and START=3. Read exactly 4,178,608 bytes through the validated HP2 aperture. This is one 680-byte activation row padded to 688 bytes, then consecutive native gate, up, and down tensors of 1,392,640 bytes each. Ignore the eight activation pad bytes. |
| FUS-3 | Unpack native records through one ready/valid stream. Continue to hold decoded data while the FFN applies backpressure between stages. Reset the gearbox and all operation-local state before launch. Gate and up rows, GEGLU, Q8_0 requantization, and down execute in programmable logic. |
| FUS-4 | Return exactly 640 compact signed Q40 words, 5,120 bytes. Validate 43 activation beats, 261,120 weight beats, 640 ordered output rows, and the existing arithmetic and transport fault state before writeback. Publish successful DONE only after the final response. A failed read drains and writes no results. |
| FUS-5 | Compare real model fused outputs bit for bit against the independent same-token oracle through the integrated DMA shell. Verify hostile padding, a stalled final B and read/compute recovery. Keep the mixed-width projection test as a regression on both configurations. |

The fused image accepts a tiled native weight arena from the host. It does
not change the projection command or the board's KHH1 and PFL addresses.
Host software writes mode and width explicitly before each command. Native
FFN outputs and Q40 reference outputs are distinct numeric evidence.

Enable the Vivado module parameter with `KV260_FFN_RTL` set to the fused RTL
source directory. The compact ROM uses the Cortex-A53 calibrated values. Its
two hex files are pinned in the RTL directory. The LUT, weight-stationary
projection and pinned integer oracle can be replayed without a board.

```sh
BUILD=/absolute/path/to/new/fused-dma \
  designs/kv260_live_prefill/tb/check_fused_dma.sh \
  /path/to/fused-ffn-vectors /path/to/projection-control-vectors
```

Two complete captured Gemma batches of one position checked 640 result rows
each. The split addressed job took 369,129 simulated clocks and the
contiguous job took 369,066 clocks under the test's AXI stall schedule.
Projection controls and injected read and write faults were exercised on
the same elaboration without reset between jobs.
