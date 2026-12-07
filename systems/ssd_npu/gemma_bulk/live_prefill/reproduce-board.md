# Reproduce the three-worker physical KHH1 experiment

The December 8 target is Ubuntu on the KV260 with kernel `5.15.0-1070-xilinx-zynqmp`. Start in the original `k26-starter-kits` application with no active project job. The pre-existing `/home/ubuntu/gemma-kv260/bulk-v1` installation provides the reviewed routed 213⅓ MHz KHH1 bitstream, DTBO, KHH1 module/userspace, the ARM shared libraries and frozen prompts. `/home/ubuntu/gemma-kv260/model.gguf` must match the frozen Q8_0 SHA in the acquisition manifest. The measured model, libraries, clients and firmware are identified by SHA across this branch and the physical KHH1 release. The script requires an already provisioned target.

Copy `deploy213three.sh`, `retry213three.sh`, `replay213.py`, and `three-command.sh` from this directory to `/home/ubuntu/gemma-kv260/live-ffn-v1` as the target user. Place the SHA-checked affinity client under its `profiler/` subdirectory. The source and reproducible ARM build are on branch `experiment/kv260-ffn-worker-profile` at `30ed621`. The client SHA is `0a0e6fbe4c6392491b3c685a2ee746e34ef88f0bea3e5a28a19d73dc58387772`.

On the KV260 run:

```sh
cd /home/ubuntu/gemma-kv260/live-ffn-v1
bash three-command.sh
```

The command copies the fixed-hash deployment script into a private root-owned executable, checks all five artifacts, acquires the board lock, configures the temporary target, runs as the regular user and restores the starter application after proving DMA idle. It reports the raw evidence directory. After copying it to the host, run:

```sh
python3 compare_replay.py EVIDENCE_DIR/model/runs.jsonl
```

The active CPU and PL arms share `bulk-v1/khh1` libraries and the same affinity client. Both use `GEMMA_POOL=pinned GEMMA_POLL=0 GEMMA_BATCH_THREADS=3 GEMMA_FLASH=auto GEMMA_UBATCH=128 GEMMA_SAMPLER=neon`, plus decode thread argument 3. CPU 0, 1 and 2 each get one worker as verified by the client; CPU 3 is available to Linux. The head arm adds `KHH_ENABLE=1 KHH_VERIFY=0 LD_PRELOAD=.../bulk-v1/libkhh_user.so`; the prespecified shadow pass sets `KHH_VERIFY=1`. There is no need to change Linux services, clock settings or boot firmware.
