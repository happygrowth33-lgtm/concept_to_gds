# R26 corrected study replay

The original timing snapshot is exactly the first **483 bytes** of the completed 720-byte short trace. It contains the CSV header and positions 0–13, including the final LF byte (0a). The verifier hashes every possible byte prefix and finds exactly one matching the R26 commitment, `3407abc8c318d92a36e2e6a9ab5cd5fdfd90633e31b7581d3ccdb7937e0a0b54`. The recovered bytes also equal the previously archived cutoff. [Frozen cutoff](../study-corrected/position-timing.csv) · [Completed trace](final-short-position-timing.csv)

A clean run with all nine original inputs reproduced the original `result-v2.json` byte for byte with SHA-256 `33a3ed71a7ab8bd8a545cb9a723433fa348f33eb66effc4f4ce90d3b5ef51acf`. Each input and its availability are recorded in the verification receipt. The verifier first runs the unchanged v1 program. With the private v1 result supplied, restoring its two original path strings regenerates the exact v1 result consumed by v2, SHA-256 `f7dfd81eee5c12d2aa55987891797a1912e5ee7993e9dea0bf224fbe29e46a5d`. [Nine-input verification](nine-input-check.json) · [Producer's R26 v2 result](../study-corrected/result-v2.json)

From this directory, run the public verification in an evidence checkout.

```sh
shasum -a 256 -c SHA256SUMS
python3 -I -B verify.py
```

Seven original inputs are public. The remaining two are the original v1 JSON with machine-local paths and the original storage queue plan with private runner metadata. Public mode uses the archived v1 numerical result and the storage prompt/output IDs from the released Ollama oracle. It runs the unchanged v2 program in a new temporary directory, compares every numerical field, and reports the actual digest of every supplied input. Its two substituted input digests differ from the producer's hashes. [Public-only verification](public-check.json)

An owner with the original files can reproduce the nine-input check.

```sh
python3 -I -B verify.py \
  --private-v1-result /path/to/original-v1-result.json \
  --private-queue-plan /path/to/original-storage-queue-plan.json
```

## Final short-request observation

For the six-input, 16-output short request on RTL `692b0fa` with 24/12 simulated AXI latency and G=1, v2 predicted **133,021,974 cycles** using 14 observed intervals and seven extrapolated intervals. The completed 21-interval trace measured **133,032,596 cycles**, or **10,622 cycles higher (+0.00798515%)**. Both durations start with the first prompt token call and end with the final MMIO token read. The separate 1,072 startup cycles precede that boundary. This comparison measures the G=1 short run. G=2 savings, storage estimates and board throughput retain their original evidentiary status in the R26 study. [Final selected-source timing evidence](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8/designs/gemma_decoder/tb/ffn4/evidence/short16-lines1-24-12/result.json)
