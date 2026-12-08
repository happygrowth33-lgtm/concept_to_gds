#!/bin/sh
# Run in the physical build container after the controller finishes, through stdin.
# Capture stdout separately from the controller's bulk artifact collection.
set -eu
test "$PWD" = /opt/vivado-installer/resident-ffn4-rope-m4-img03
(cd stage && sha256sum -c SHA256SUMS >/dev/null)
sha256sum stage/SHA256SUMS out/source-verified.log out/vivado.log out/bd-port-check.log \
    out/generated_wrapper.v out/route.rpt out/timing.rpt out/clocks.rpt out/clock-interaction.rpt \
    out/utilization.rpt out/hierarchical-utilization.rpt out/drc.rpt out/bootgen.log \
    out/payload.sha256 out/image.bit out/image.bit.bin out/stdout.log out/placed-timing.rpt \
    out/synthesized-utilization.rpt out/synthesized-hierarchy.rpt
