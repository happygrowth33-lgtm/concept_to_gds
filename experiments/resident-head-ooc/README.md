# Exact img03 resident-head OOC timing sweep

The input archive SHA-256 is `0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec`. Its physical commit is `cb952992c6248db7253c5cc91efaf6c4eefbde1d` and its decoder RTL commit is `692b0fa99a6774530a119c5d3be207e87f4090b2`.

The sweep measures three independent implementations of the exact op14/16/17 resident head on XCK26. A registered harness supplies the production inputs and captures the production outputs, preserving the parent’s disconnected diagnostic ports. The physical head retains its original numeric tables, four read lanes, FFN pairs, writeback and 262144-row vocabulary. The decoder’s three memory images are included in the deck. The isolated head actively uses the two compact GELU ROMs. The command ROM belongs to the enclosing decoder. The experiment uses the same production defines, Vivado 2022.2, standard implementation steps and one-worker synthesis settings. The wrapper is a timing measurement boundary outside the firmware. [Experiment requirements](spec.md)

## Reproduce the offline checks

From the isolated worktree’s `experiments/resident-head-ooc` directory, use a new directory for every output. The Python preparation needs Yosys for the port-interface extraction. The preflight also uses Tcl, Bash, Git, `sha256sum` and the repository’s archived KHH2 run for a parser control. The expected frozen recipe manifest SHA-256 is `e78b536e9a1e4ef96344ac9e5459ce832c0b09fb50708544bf1496ce80d0e106`.

```bash
image=../../../physical/resident-ffn4-rope-m4-img03-stage.tar
comparator=../../../../kv260-max-campaign/khh2-img-04-offline
work=$(mktemp -d)
python3 -B experiment.py prepare "$image" "$work/recipe"
python3 -B preflight.py "$work/recipe" "$image" "$comparator" "$work/check"
```

The preflight elaborates the real registered hierarchy, compares a second independently prepared recipe, exercises Tcl control flow for all three periods with offline command stubs, and tests single-input mutations before any invocation of the Vivado client. A separate fixture checks that the collector rejects unconstrained endpoints, duplicate timing groups and incomplete routing. Archive and file hashes authenticate the physical inputs.

## Execute later in an idle Vivado slot

The prepared recipe is portable. In a Linux environment with Vivado 2022.2, a supported XCK26 device installation and license, make the frozen bundle available as `recipe/` in the current directory. Source the usual Vivado toolchain environment and use an unused absolute results directory. No board or board repository is required. The runner checks the externally pinned recipe digest and input-file inventory before every point. It invokes three sequential batch processes in fresh directories and writes text reports without DCPs or bitstreams.

```bash
pin=e78b536e9a1e4ef96344ac9e5459ce832c0b09fb50708544bf1496ce80d0e106
bash recipe/run.sh "$pin" "$PWD/route-results"
python3 -B recipe/experiment.py collect recipe route-results "$pin" > resident-head-ooc.json
```

The collector can run on the host after copying the three result directories. Each point includes head-to-head, launch-to-head, head-to-capture, input-to-launch, capture-to-output and global setup/hold paths. It records worst endpoints, pulse width, uncovered timing sets, routing, DRC counts and separate utilization for the head and full timing wrapper. An independent archive or deployment claim would need its own production run binding.

## Comparator

The preflight verified nine archived KHH2 source files against Git `48451ded003bbdc7add0c57da73cc4fc79a352b5`, the routed checkpoint and both programming payloads against their origin hashes, and the route/timing/utilization reports against the archived img04 report digests. The KHH2 integrated shell had a 200 MHz output clock, +0.296 ns global setup slack, +0.011 ns global hold slack and 38,868 fully routed nets. That different integrated image used 27,505 LUTs, 17,282 registers, 9 DSPs, 8 BRAM tiles and 0 URAM. The programming payload SHA-256 is `baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d`. Resident-head timing, whole-img03 fit, cross-domain paths and board delivery rate still require their respective measurements.
