# KV260 PL inference review

This is a static review of the supplied source only; nothing was compiled or run. `prefill_ws_proj`, the preload libraries, the `khh` driver and `khb_quiescent` were not supplied.

## Defects that follow from the source

**1. Medium: deadlock between `mmap` and `ioctl`**
`pfl1.c:130,168–183`; `pfl1_command.inc:98,110,114`

- `mmap` is entered with `mmap_lock` held and then takes `d->lock`.
- `ioctl` holds `d->lock` while `copy_*_user` can fault and take `mmap_lock`.
- **Trigger:** one thread runs an ioctl whose user page faults while another thread, sharing the fd, calls `mmap`.
- **Effect:** both can block permanently, so the file never releases and rollback cannot unload the driver. Single-open does not prevent this.
- **Fix:** do user copies outside `d->lock` (`pfl1.c:158,176` too), or keep `mmap` off that mutex with a safe separate scheme.

**2. Low: arithmetic faults return `-EIO`, never `-ERANGE`**
`kv260_live_prefill.v:293`; `pfl1_command.inc:67–73`

Any nonzero arithmetic flag also sets STATUS.FAULT. The driver tests FAULT first, so the `s->flags` branch is unreachable for this RTL.

**3. Medium: a pre-DMA probe failure prevents starter restoration**
`deploy_combo.sh:88–98,133–135,170`

- `insmod` can succeed although platform probe fails, for example on DMA/CMA allocation or the low-address check.
- Rollback then sees the module loaded, skips `insmod`, finds no device node and exits 72.
- The candidate image and the other driver stay loaded, even though no workload ran.

Failing closed is reasonable when DMA state is unknown. This path has no recovery that distinguishes "never bound" from "unattested".

## Conditional hazards

**4. Medium: STATUS can return the previous job's DONE after START**
`kv260_live_prefill.v:230–237,246–256,301–312`; `pfl1_command.inc:52–59`

- The RTL keeps `done=1, busy=0` through START acceptance and the `validating` cycle, while still accepting reads.
- AXI does not order the read channel against the write channel. `writel` does not wait for the write response.
- **Condition:** the interconnect lets the first STATUS read overtake or overlap START.
- **Effect:** the driver clears `pending` while the job is starting. It would likely then report `-EIO` from reset or partial counters. The open/mmap quarantine is lost, although later BUSY checks remain.
- **Fix:** add a job sequence or acknowledge register that completion must match. Clearing `done` earlier narrows the window but does not fix channel reordering.

I could not establish from these files whether your fabric actually reorders these accesses.

**5. Low to medium: rollback can die on SIGPIPE**
`deploy_combo.sh:8,126–129`

INT, TERM and HUP are ignored, but PIPE is not. If stderr is a pipe that has closed (such as a lost remote session), the first `stage` call can kill rollback before restoration. Ignore PIPE or log to a file.

**6. Low, theoretical: mutex lifetime on remove**
`pfl1.c:118–121,285–298`

`remove` can proceed once `release` unlocks, then let devres free `d`. Linux mutexes do not guarantee that the unlocker has stopped touching the mutex at that point. A refcount or completion is safer for lifetime.

## A/B comparability limits

- **Order** (`combo_trial.py:94–99`): `short` runs head-first 2 of 3 times, `storage` 1 of 3, and `holdout` always head-first with one pair.
- **CPU state** (`:40,50`): the governor is checked once and frequency only before each run, so throttling during a run can go unnoticed.
- **Head fallback** (`:73`): certified and fallback counts are not required to match within a pair. Differences could confound timing; compare them before attributing gains to prefill.
- **Provenance** (`:38,41–47`): hashes cover user-path files at the start, not the installed or loaded copies, and are not rechecked at the end.
- **Accounting:** `device_ns` and `return_ns` are only checked as positive. No summary calculation is supplied.

## Passing checks

- **DMA ordering:** `dma_wmb()` plus `writel` orders earlier buffer stores before the doorbell. Userspace must not modify the source during DMA.
- **Timeout and remove:** a timeout leaves `pending` set. Remove waits for the file and VMA references, then for hardware termination. A wedged job blocks unbind by design.
- **AXI drain:** an issued AR stays stable until accepted. Fault completion waits for all tracked bursts to reach RLAST, assuming a compliant slave. FIFO reservation and 4 KiB splitting are correct.
- **Bounds and widths:** the maximum length is 2,790,784 bytes, and legal values fit every RTL intermediate. Offset checks avoid overflow. The 33-bit end check and scatterlist check enforce low DDR.
- **Descriptor stability:** writes are blocked during validation and rejected while busy. Full 32-bit rows and batch values are range-checked.
- **Results:** addressing and bounds agree between driver and RTL. Low/high assembly preserves the signed 64-bit pattern. Correct lane mapping and Q40 sign generation depend on the missing kernel.
- **Same-image A/B:** both arms use the same image, preloads and head setting, toggling PFL (verification is off in paired runs). Launch byte, beat and result counts match the driver, and tokens and text are checked against the oracle.
- **Rollback:** grants are revoked first. Both devices must be idle before unload, and unexpected or uncertain images are retained.
