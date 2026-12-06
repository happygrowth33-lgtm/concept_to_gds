# Fix 2 guarded command framing

G2-01. Preserve Fix 2 rev1 in its original directory. Allow continuous valid across descriptor boundaries. For each command accept exactly 43 activation beats plus ceil(rows × 680 / 16) weight beats. Hold ready low once the final beat is accepted until the next command starts. A zero-row command consumes only 43 activation beats. Padding at activation and final command boundaries is permitted; weight rows remain contiguous.
G2-02. Match the original revision's complete Q40 values, 1/2/4-engine output order and cycle counts, seeded stalls and input byte counts on bounded source fixtures. On over-offer, require exact counts and results from an independent multiple-command fixture with both stalls and idle gaps.
G2-03. Preserve data and numeric behavior, establish the LUT/FF/DSP difference under the original Yosys settings. This standalone revision has no inherited placed/routed frequency claim.

G2-01 to G2-03 passed in the simulation and mapping evidence. The local final-handshake invariant passed temporal induction, and 0–3 rows with continuously asserted valid passed the 184-cycle exact-budget check. The original rev1 physical route has no bearing on rev2 closure.
