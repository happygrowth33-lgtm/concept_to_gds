# Resident scratch visibility

SV-1 Identify the consumer at each release boundary using the admitted scalar host, RTL and acceptance source. Separate the user ABI, emulated DDR readback, endpoint error receipt and off-chip token write.

SV-2 Compare original single-beat DDR writes and the on-chip prefix against identical real BEGIN and embedding descriptors, exact Q8 data, independent FP32 oracle, and identical 24/12 external delay. Inject a noncommitting subordinate error before and inside a dense run. Require the original to stop at the failed PC with the precise prefix and rebind only on a subsequent valid BEGIN. Record how far the shadow advances and what an external observer actually reads. A mismatch rules out transparent promotion.

SV-3 Count successful dirty beats and aligned burst needs at each plausible visibility boundary. Check a held-out causal shape independently. Distinguish necessary payload from actual response obligations, and avoid assigning a board rate.
