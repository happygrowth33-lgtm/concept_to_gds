# Preregistered second generation

## Parent selection and feedback

Freeze this extension before the first panel is measured. Select H1 among the three original policies with zero first-panel clean failures, ordering by (1) most distinct detected faults across designs and seeds, (2) most mean detected faults per seed, (3) smallest restricted mean first observation edge over every faulty case/seed including misses at 640, and (4) prespecified order H0, HC, HA. If none qualifies, halt adaptation. This ranking selects a research parent, regardless of phase-one follow-up qualification. H1 is the exact schedule selected, including its slot order.

Give the proposal author only H1 and first-panel aggregate feedback, consisting of each policy's per-design detection counts, times, and missed fault families. H2 is a single descendant schedule. Freeze it and its provenance before accessing its second-panel simulator outputs. If a provider or generation attempt fails, retain its provenance and disclose any replacement. The panel author seals separately witnessed held-out variants before receiving any first-panel measurement or provider schedules.

## Evaluation

On the second panel evaluate H0, H1, and H2 under common seeds 53, 71 and 89, even if H0 and H1 are identical. Use the same 640 compared edges per case/seed including 128 drain edges, the same Icarus runner and independent scoring. The primary endpoint remains distinct faults after unioning seed results. Report seed-wise counts, clean alarms, restricted mean first edge, paired wins and losses, and execution cost as in phase one. H2 qualifies for independent follow-up relative to H1 only with zero false-positive controls, strictly higher mean count of pooled detected cases per seed, and no per-design mean regression. Also report H2 relative to H0 and H1 relative to H0. Judge all three comparisons on the same held-out panel. One feedback-dependent proposal and one held-out comparison measure one update. Cross-panel score differences do not measure improvement. Report ties, regressions, selection bias and panel restrictions.
