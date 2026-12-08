# Optional paired prefill decoder candidate

J1. Preserve scalar BEGIN/TOKEN register interface and img03 ROM. An optional pair command carries two known valid consecutive tokens, one session epoch, final gather only on the second, and a separate, aligned, nonoverlapping 90,112-byte scratch allocation. Invalid pair input causes no work. Ordinary odd tails and decode remain scalar.

J2. Execute the 18-layer a8c522b2 order. Issue scalar local commands independently. Share four tagged physical arithmetic lanes for the Q/K/V/O projections and fused FFN. Completion checks include both tags, byte ledgers, faults and quiescence. Select shape and matrix addresses from the actual ROM.

J3. Order each private KV append immediately before its own attention. Provide read-your-writes for new rows and preserve older sliding-ring data until its earlier query finishes. Publish each position only after all 18 private rows have been fenced and committed, in position order. Record failure behavior; never acknowledge a failed prefix. Synchronous reset invalidates pending work and the session.

J4. Exercise a bounded joined path on real hardware RTL and native operands under a single epoch. Separate complete executed numerical checks from command-only, source elaboration and independent endpoint tests. Board access, clock/area claims and a new full-chip replay are outside the bounded run.
