# Two-position prefill ordering contract

| ID | Check |
| --- | --- |
| S1 | Regenerate the exact frozen 2048-position ROM from its tensor directory. Preserve endpoint-visible opcode, operand geometry, gather selection, row lengths and byte ledgers. Keep the API's single begin epoch and contiguous position tags. |
| S2 | Check a descriptor-level two-position schedule against the serial program across all 18 layers. Preserve per-context scratch producer ranges and residual lifetimes; identify physical alias hazards. Validate against the original sequential retire trace and captured bytes. Separate structural provenance, directly observed bytes and independently recomputed numerics. No full-model throughput claim. |
| S3 | Fuse only pure same-weight op16/op17 operations on two known prompt positions. Serialize KV append followed by that query's completed attention before the second append at each layer, including the ring wrap. Track both tags and contents of physical KV rows. Validate against native masks at 510/511/512 and real sampled output words where available. Reject early eviction, future keys, stale epoch and aliased scratch. |
| S4 | A one-input prompt tail and each generated decode token follow the single-position ROM. Final gathering and host acknowledgments occur in source order. Preserve the public one-token admission protocol; an optional batch submission must explicitly define admission, position-private storage, failure, restart and publication. |
