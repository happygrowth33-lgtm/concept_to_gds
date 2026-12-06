# KHH1 integrated routed image

Vivado 2022.2 build 3671981 routed all 20,295 routable nets for the twin Q8 output-head filter on the K26 commercial SOM. The post-route 5.000 ns constraint passed with +0.344 ns worst setup slack and +0.011 ns worst hold slack. TNS and THS were zero across 28,730 endpoints. The worst setup path starts at the HP0 reader's outstanding-length FIFO read pointer and ends at its returned-beat counter.

The integrated design used 13,954 CLB LUTs, 9,117 CLB registers, four BRAM tiles and four DSP blocks. DRC recorded two DPOP-3 and two DPOP-4 advisory warnings concerning internal pipeline registers in the scaled-product DSPs. There were no DRC errors or critical warnings.

Original source commit `ad8a60391f712c1e2ed85e0df8a6fc00731b3d38`, source tar SHA-256 `2b5b4cfaab8cb50e1c9af058e7578150ba2a9f96f4b6de116f3ff7d7c2fc2b0e`, routed DCP SHA-256 `609813b62af13f5a262888663e59f9b8c7a2b9ffb3bf1e8378fcc301de0aad51`. The firmware's physical clock ratio is PL0 × 12 / 6. Device identity is KHH1 (0x4b484831).

```sh
designs/kv260_hp_bench/fpga/build.sh /absolute/kv260-board-repo /absolute/fresh-build kv260-head "$PWD/designs/kv260_hp_head/rtl"
```

Board inference qualification uses the package digests in this directory, model hash, endpoint reference, both result counts and the separately recorded Linux clock measurement.
