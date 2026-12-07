# `gde1_ffn4` Linux driver

Platform driver for the resident decoder built from hardware source `361f3f6` (four-port in-place FFN). It exposes `/dev/kv260-gemma-decoder-ffn4` and binds only the DT compatible `nexus,kv260-gemma-decoder-ffn4-1.0`. The probe checks are those of the HP2 driver: the 64 KiB window at `0xa0800000`, non-snooping identity DMA, PL0 clock cell 71, device ID `0x47444501` and an idle fence.

**The release table (`release.h`) is empty. LOAD, BEGIN and TOKEN return `-EOPNOTSUPP` on every image.** INFO and QUIET work on a compatible idle device for inspection.

## Differences from `../../resident/driver`

The command, staging and completion logic is the HP2 driver's, with these changes:

- **Approval** (`approval.inc`). The overlay must carry `nexus,bitstream-sha256` listed in `release.h`, plus `nexus,rom-sha256` and `nexus,geometry-sha256` equal to this package's pins. The HP2 image reports the same ID, profile, mask and counts, so the CSRs cannot tell the images apart. The driver cannot read configuration memory; the match relies on a trusted loader.
- **Geometry** (`geometry.h`, generated). Arena seven is 16 bytes, has no digest and is not in the loadable mask (`0x4e`). The kernel allocates and zeroes one page for it and programs its base like the others.
- **Reservation order.** Arenas are reserved largest first. The overlap check covers every arena already reserved.
- **Interface** (`gde1_ffn4.h`). ABI 2, ioctls `'G'` 0x40 to 0x44, structure prefix `gd4_`. INFO is 160 bytes and adds `approved` and the driver's geometry and ROM digests, which the runtime compares with its own. The other structures keep the HP2 layout: 24, 40, 48 and 16 bytes.

`geometry.h` and `release.h` are written by `../generate.py`. Do not edit them.

## Verification and limits

- `python3 tests/run.py PRIVATE/arenas.json` compiles `command.inc`, `staging.inc` and `approval.inc` unchanged against a register and copy double under AddressSanitizer and UndefinedBehaviorSanitizer. It runs twice: with the committed empty table, and with a synthetic one-entry table that exists only in the second test binary. Results are in `../evidence/native-double.log`.
- `python3 tests/discovery.py ../../manifest.json` recompiles the ROM at the pinned commit and reads the control CSRs in simulation. Results are in `../evidence/csr-discovery.log`.
- The module builds with `W=1` and no warnings against AArch64 5.15.0-198 generic headers (`../evidence/arm-build.json`). That is not the board kernel.

Not covered: `reserve_one`, the probe path and the ioctl dispatcher run only in a real kernel. The module has never been inserted, and no build against the board's 5.15.0-1070-xilinx-zynqmp headers exists yet. Build `gde1-ffn4-target-source.tgz` on the board with:

```sh
nice -n 19 make -j1 -C /lib/modules/$(uname -r)/build M="$PWD" W=1 modules
```
