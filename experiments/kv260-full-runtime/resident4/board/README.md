# FFN4 board launch

Use the v4 M4 READ_LINES=1 product from the independently reviewed binding procedure in the parent README. The release owner builds `gde1_ffn4.ko` from that product's driver source against the running KV260 kernel and supplies its SHA-256 separately. Keep the product manifest digest from the independent review. A fixture or an empty release allowlist fails before assembly.

Run the following on a staging machine with the Linux ARM inputs available. `PACKED` points to the original packed GGUF segment directory containing `projections.bin`, `vectors.bin` and `head.bin`. The four FFN ports address consecutive rows in the same projections file. `TABLES` contains the verified `gelu/target.bin` and `tables2048/rope-{local,global}.bin`. `PRIVATE` is a new directory. The module, client, baseline libraries, model and oracle paths refer to files accessible on the staging machine.

```sh
# For fresh weights. A verified v4 manifest using the four existing input files can also be passed directly.
python3 ../pack_arenas.py "$PACKED" "$TABLES" "$PRIVATE"
python3 package.py --product "$PRODUCT" --product-sha256 "$REVIEWED_PRODUCT_SHA" \
  --module "$MODULE" --module-sha256 "$REVIEWED_MODULE_SHA" \
  --arenas "$PRIVATE/arenas.json" --model "$BASE/model.gguf" \
  --client "$BASE/live-ffn-v1/profiler/affinity_client" --baseline-libs "$BASE/bulk-v1/khh1" \
  --oracles "$BASE/bulk-v1" --out "$STAGE"
```

The R25 img03 input-owner manifest SHA-256 is `8dc9c21aa643033e103eff8d2d28511b9172cdbf2d1b7ba82edc505fae448418`. The separate target readback receipt SHA-256 is `021c826c065cacc6e2273ea428c5a1ff4a4df31518e1ab362b0480f745c9f83b`. Before assembly, verify the manifest against that receipt. It references the four existing files, whose sizes and digests remain identical across v2, v3 and v4.

The packer records absolute source paths in the staging manifest. The assembler copies those files under `data/` and writes relative paths into the packaged `arenas.json`. The runtime resolves relative sources from the directory containing the manifest. Both staging and runtime accept absolute paths. The launcher starts each physical child with the bundle root as its working directory.

The assembler prints the digests of `SHA256SUMS` and `deploy.sh`. The board owner verifies both through the trusted channel. The complete tree includes the model, four arena binaries, both application/library stacks, oracle files, module, image, overlay, release receipts, and runner. Install it as root-owned regular files under a fresh `/var/lib/kv260-ffn4/<manifest-digest>/` with readable data and traversable directories. The deployment entry point checks every file, rejects extra files or writable paths, and rechecks the live firmware identity, compatible, clock binding, AFI and ABI. This root shell sequence installs the reviewed copy before invoking it. It assumes a trusted root-owned `/var/lib`.

```sh
set -eu
umask 022
install -d -m0755 /var/lib/kv260-ffn4
BUNDLE=/var/lib/kv260-ffn4/"$MANIFEST_SHA"
test ! -e "$BUNDLE"
install -d -m0755 "$BUNDLE"
cp -R --no-preserve=ownership -- "$STAGE/." "$BUNDLE/"
cd "$BUNDLE"
chmod 0755 .
test -z "$(find . \( ! -uid 0 -o -perm /022 -o ! \( -type f -o -type d \) \) -print -quit)"
printf '%s  deploy.sh\n%s  SHA256SUMS\n' "$RUNNER_SHA" "$MANIFEST_SHA" | sha256sum -c --strict -
sha256sum -c --strict SHA256SUMS
rc=0
env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/bash ./deploy.sh "$MANIFEST_SHA" rollback-test || rc=$?
test "$rc" -eq 86
env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/bash ./deploy.sh "$MANIFEST_SHA" measure
```

Both modes hold the same board lock from entry through starter restoration. The drill injects exit 86 after a successful executable/idle check and ACL grant. The recovery path revokes the grant, demands a drained fence and zero driver references, removes the module, unloads the candidate and confirms the sole operating starter overlay. An uncertain DMA state retains the bound image with a distinct failure exit. The installed firmware files and the root-owned run evidence under `/var/tmp/kv260-ffn4-run.*` remain available. The root coordinator passes only `CAP_SYS_RAWIO` to the fixed FFN4 child running as `nobody`. The CPU control runs with an empty capability set. Both children execute from the sealed tree, with output handles opened by the coordinator.

## Reading the result

Three interleaved pairs per prompt cover the two search cases and the held-out case. Each new child warms up on BOS before the measured request. The CPU control uses the archived `affinity_client` with source-pinned libraries, three individually observed prefill/decode workers on CPUs 0–2, zero polling and greedy sampling. Each arm must reproduce all 16 token IDs and delivered bytes. The manifest records settings, hardware identity, input digests, OS release, system libc/libm hashes and timing boundaries. The launcher rechecks both system library digests around every arm. Busy windows, active package maintenance, frequency changes or thermal throttling invalidate the affected pair. The launcher retains the diagnostic and retries the whole pair up to three attempts.

Per-arm outputs retain TTFT, prompt-to-final and post-first decode rates. Physical output also includes cold allocation/upload, vocabulary initialization and warm-up through the final delivered token. The control exposes request timing. Both arms have an outer process wall time that also includes startup and teardown. The incumbent KHH2 physical comparison requires a separate adjacent incumbent run. The reported medians compare FFN4 with the same-image CPU control only.

The GD4 audit checks raw issued, retired, stale, PC, cycles and drained/published fences against every scheduled command, and counts accepted immutable upload bytes. Expected FFN4 input bytes use 18 descriptor executions per model token and 4,178,608 bytes per descriptor. The v2 ABI exposes no per-port physical AXI byte counter. Shared PS traffic observations require their own attribution.

## Offline checks

```sh
bash -n deploy.sh
python3 test_board.py --fixture-product "$FIXTURE_PRODUCT" --search "$SEARCH_JSON" --heldout "$HOLDOUT_JSON"
```

The test executes the deployed rollback function with recorded device operations, rejects the actual disabled fixture, checks the three prompt traces and injects bad byte streams, counters, fences, staged bytes and CPU fallback. Physical loading, driver capability transition, rollback and timing require the reviewed bitstream and a subsequent board run.
