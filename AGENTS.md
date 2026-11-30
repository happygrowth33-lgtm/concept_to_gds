# Spec-driven digital design workflow

For a new concept, create a design directory under `designs/` and follow the
`pulse_counter` example. Use the design directory name for the RTL top and use
`<design>_tb` for the simulation top.

1. Write `spec.md` first. Record interfaces, reset behavior, clock domains,
   cycle-level expectations, corner cases, and measurable targets. Give
   requirements stable IDs. Record assumptions and open questions.
2. Compare plausible microarchitectures when there is a meaningful tradeoff.
   Use a Python executable model for behavioral checks or workload estimates.
   Keep the expected results derived from the specification independently of
   the RTL. Include directed edge cases and reproducible randomized tests.
3. Implement RTL and timing constraints. Add formal properties for invariants
   and protocol behavior. Map verification evidence to requirement IDs. Record
   any assumptions and any properties checked only to a bounded depth.
4. Run `make DESIGN=<design> PLATFORM=<platform> check`. Address failures in
   the model, RTL, constraints or floorplan based on the specification and tool
   output. Change a requirement only when the design intent changes.
5. Use the post-route setup and hold slack, area, estimated power and router
   violations to compare implementations. Use a separate absolute `BUILD`
   directory for each experiment so configuration changes trigger a fresh run
   and the previous evidence stays available. Record the chosen design,
   measured tradeoffs, and remaining verification gaps in the spec.

Follow the target platform's requirements for physical verification and
manufacturing. The example checks timing, detailed routing and stream-out.

For accelerator work, start from the `gemm_tile` contract and its executable
workload, or use `scripts/draft-design.py` to create a new one. Record the
workload assumptions, numeric behavior, and cycle budgets before optimizing.
Run `scripts/campaign.py` with the same measured workload and constraints
across all candidates. Keep design decisions traceable to the archived
candidate, verification outcomes and post-route metrics.

For storage work, follow the [storage workflow](docs/storage-workflow.md).
Make the application-visible semantics, workload roles, percentile rules, and
measurement boundaries explicit before comparing candidates. Use deterministic
sweeps for straightforward alternatives and agent rounds for architecture
tradeoffs. Preserve the measured RTL and gate-level evidence for each release.

For a storage release, use the [concept-to-GDS program](docs/concept-to-gds.md).
Freeze the product boundary, executable contract and owner-controlled
acceptance inputs before exploration. Run independent trace closure and
recheck the release manifest before reporting a candidate as closed.
