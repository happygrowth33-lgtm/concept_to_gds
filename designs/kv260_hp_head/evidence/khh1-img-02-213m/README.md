# KHH1 physical clock experiment

The initial integrated KHH1 route at 5.000 ns had +0.344 ns worst setup slack. The second image keeps the same routed logic. It programs `CLKOUT0_DIVIDE_F=5.625` in the physical MMCM primitive using the clock ECO script at Git commit `943f135`. The implemented clock changes from PL0 × 2 to PL0 × 32/15. Vivado propagated 4.687 ns, closed setup at +0.032 ns and hold at +0.011 ns, and rechecked the default DRC and entire route before producing a new bitstream. The DRC report lists the same four DSP pipelining advisories as the 200 MHz image. The FPGA module's 99,999,999 Hz PL0 reference corresponds to 213,333,331 Hz rounded for this image.

```sh
vivado -mode batch -nojournal -log vivado.log -source /absolute/repo/designs/kv260_hp_bench/fpga/clock_eco.tcl -tclargs /absolute/khh1-img-01/out/routed.dcp 5.625
echo 'all: { [destination_device = pl] image.bit }' > firmware.bif
bootgen -arch zynqmp -image firmware.bif -process_bitstream bin
```

Input and output checkpoint SHA-256 values are `609813b62af13f5a262888663e59f9b8c7a2b9ffb3bf1e8378fcc301de0aad51` and `3b8dd910a53e69d4a22fe83a86d05c93190e24f5228280a07a817cf87d16e914`. The application name and DTBO are shared with the first KHH1 image. Bind board measurements to the specific firmware SHA-256 and formula above.
