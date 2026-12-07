# Board cohorts

The output-head repeat uses the archived KHH1 213⅓ MHz image. Its controls are the external CPU client and the matched runtime with head acceleration disabled. Three rotating rounds each contain a six-position and a 28-position prompt per arm, with four Arm threads, the 1.333333 GHz CPU setting and 16 greedy outputs per prompt. The separate held-out prompt and native shadow are additional correctness checks and contribute no tokens to the performance denominator.

For the FFN experiment, the intended like-for-like comparison uses the same new image (KHH1 at 200 MHz and PFL1 at 125 MHz), the same runtime and the same head setting, toggling FFN acceleration. Image or clock changes between cohorts require fresh matching controls. The previous KHH1 result is kept for calibration and historical comparison. The board operator records actual image, governor, clock, run order, restoration, and any input deviations in the run evidence.

The unpinned three-arm repeat timed out before completing a timed block. The new two-arm retry uses the same affinity-enabled executable in both arms with workers pinned and poll=0. It compares KHH1 head to CPU. Each run is checked against the same frozen outputs. This is a new cohort with changed scheduling and no patched-control arm. The original unpinned diagnostic runs before the main cohort, is recorded separately and has no contribution to its rate.

The first pinned retry paired the client with incompatible CPU shared libraries and ended with exit 127. The next retry loads the same KHH shared objects and pinned client for both modes. Only the latter complete set can provide the pinned head-versus-CPU comparison.
