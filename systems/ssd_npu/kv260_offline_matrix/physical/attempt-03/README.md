# Synthesis helper cleanup

Four-port synthesis completed with zero errors and zero critical warnings. The Vivado parent then waited beyond the synthesis phase for two already exited helper processes. The guest reported both as zombies under container PID 1 (`sleep`). The syscall sample records the parent repeatedly finding both PIDs still present. There was no synthesized checkpoint available to resume from. The run was stopped before placement.

Subsequent jobs use the standard Tini 0.19.0 child subreaper in the same container. Tini collects adopted child processes when they exit. The Vivado binary, clock constraint, implementation RTL and nine-source digest manifest are unchanged.

Original guest input archive SHA-256 `fbc8ac4cbcb646539b7ee19d65617a5d3d09d4f1347213cc5012aa3b1f79d57e`. This checkout includes `project-source.tar.gz`, containing the exact nine source files from that archive and omitting macOS metadata. Check them against `sources.sha256` after extraction.
