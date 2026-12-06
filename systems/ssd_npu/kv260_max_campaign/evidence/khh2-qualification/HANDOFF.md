# Four-partition merge check (Claude, December 6, 2026)

Decision: four partitions can feed the existing top-four ABI and the existing
certificate with no model change. The merge must order entries by value, then
by lower global row index. Evidence: `fourway.py`, output in `run.log`.

## What was checked

`fourway.py` compares four partition results against one tile over all rows,
on 6,090 score sets and all 24 completion orders of each (146,160 orderings).
Scores are abstract signed 64-bit row values. Tile arithmetic was verified
separately in `designs/kv_q8_head`. No board or VM.

| Property | Result |
| --- | --- |
| Value-then-index merge equals the global top four | 6,090 of 6,090, every completion order |
| Pairwise merge of two pairs, then merge, equals the global top four | 6,090 of 6,090 |
| Certificate verdict and token equal the global oracle | 6,090 of 6,090 (629 certified, 5,461 refused) |
| A tie at the top is never certified | 4,881 tie cases, all refused |
| Compiled `kv_q8_head_certify` with four tiles equals the oracle | 6,084 of 6,084, two tile orders each |
| One injected fault (flag, row count, missing entry) refuses | 73,080 of 73,080 |

Cases include few-valued score sets that tie at every rank, partitions of 1
to 13 rows, separations of `2R - 1`, `2R` and `2R + 1` with the two best rows
in the same and in different partitions, and both ends of the int64 range.

## Hazards found

1. **Merging in completion order without an index compare is not
   deterministic.** Its reported entries differed from the oracle in 5,512 of
   6,090 tie-heavy cases. The certificate verdict never differed, because it
   uses only the two best values. So exactness holds either way, but the ABI
   contents then depend on timing and cannot be compared with a reference.
2. **64-bit wrapping arithmetic gives wrong verdicts.** Computing
   `best - second` or `2 * radius` in int64 changed 10 boundary verdicts. Use
   wider arithmetic, as `kv_q8_head.c` does with `__int128`.

## Conditions for the RTL and host

- Each partition has a fixed `row_base`. Do not assign it by completion order.
- Merge key: larger value first, then lower global index. A strictly-greater
  insert is correct only if partitions are merged in ascending row order.
- Check each partition's flags, `rows_done`, beat count and valid mask before
  merging. A missing entry is invisible after the merge.
- Keep one radius from the max-scale table over all rows. A per-partition
  table is not valid for comparing rows in different partitions.
- If the hardware merges partitions into one result window, the expected beat
  count is the sum over partitions, each `43 + ceil(680 * R / 16)`.
  `kv_q8_head_certify` assumes one stream per result and would refuse.
- Merged `checksum` is the wrapping sum and `flags` the OR of the partitions.

## Acceptance test for the integration RTL

Drive the four-way merge with a score set that ties across partitions at
rank one and at rank four, complete the partitions in at least two different
orders, and require identical result windows equal to a single-tile run over
the same rows. Then repeat with separation exactly `2 * radius` (refuse) and
`2 * radius + 1` (certify).

## Not covered

- Throughput. One tile already consumes 16 bytes per cycle, and the measured
  27.95 ms is at the two-stream ceiling of 27.85 ms. Four tiles help only
  with four independent streams or a wider one.
- The integration RTL itself. This checks the merge rule, not an
  implementation.

Reproduce: `python3 fourway.py` (add the path of a library built from
`designs/kv_q8_head/sw/kv_q8_head.c` to include the C check).
