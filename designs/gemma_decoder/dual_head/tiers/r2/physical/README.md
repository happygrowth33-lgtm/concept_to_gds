# Tier1-200 full physical queue

The selected source commit is `a9b9aa4ea71bd1d7895fccd6bc050046f65fa493`. The controller uses the R2-based Tier1 archive already distributed at that commit. The scalar physical owner and the coordinator assigned the next successful handoff to this run on December 8, 2026. The controller rechecks the R25 OOC preflight receipt and the guest process list before dispatch.

The control and build directory is `build/kv260-gemma-dma-evolve/physical/resident-r2-tier1-200-full01`. Its `status.json` and append-only `events.jsonl` distinguish actual stage, predecessor, launch, exit and inspection states. The guest work directory uses the same basename under `/opt/vivado-installer` in container `vivado-kv260-tools`. Inspect `out/stdout.log` there during a running build. The local `out/` appears during collection. Guest checkpoints stay in the unique guest work directory. The scalar controller and reviewer use separate paths.

For this assigned host, run these checks from this directory. Only the second command claims a new run.

```sh
python3 -B negative.py
python3 -B controller.py
```

The process runs once and refuses an existing output. An owner can create `HOLD` in the queue directory before dispatch to withdraw the reservation. The durable controller uses no FPGA interfaces. A held result records the specific reason in `status.json`; terminal runs preserve their outputs.

The bundled Vivado Python passed the exact tar and structural checks in the real tool container. The negative fixtures exercised controller admission, real Tcl port comparison and the routed-log parser offline. The 171-port make_wrapper check on the real design first runs inside the full job, immediately after BD generation. The controller verifies that specific generated file against the archive again after transfer. The receipt separately binds clocks, routing, skew, reset coverage and the bootgen payload to source-container hashes. Scoping the bundled Python to the verifier leaves Vivado's own runtime library selection intact. A routed package awaits independent review of the CDC, exceptions and route reports.
