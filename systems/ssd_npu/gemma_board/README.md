# KV260 full-model baseline

On December 6, 2026, Gemma 3 270M Q8_0 generated **8.87 output tokens/s** on the KV260's four Cortex-A53 cores, measured across two fixed prompts with 16 output tokens each. This is the fastest of the three CPU configurations tested. The three four-thread runs delivered 8.876, 7.118 and 8.866 tokens/s. These are warm, batch-one, application-local rates including tokenization, prefill, greedy selection, detokenization and delivery to an in-process string.

| CPU threads | Median two-prompt tokens/s | Median short / storage TTFT, ms | Median short / storage decode-only tokens/s |
| ---: | ---: | ---: | ---: |
| 1 | 2.470 | 829 / 3106 | 3.34 / 3.31 |
| 2 | 4.729 | 422 / 1568 | 6.33 / 6.22 |
| 4 | 8.866 | 225 / 804 | 11.71 / 11.63 |

The single-user storage prompt used 28 input tokens including BOS, and the short prompt used six. Each generated 16. Each round's throughput is 32 divided by the sum of both prompt latencies. The decode-only column counts the 15 tokens delivered after the first. Data remain limited to two short continuations and three repeats. The spread in the four-thread runs is part of the result.

## Execution and validation

The 291,543,744-byte GGUF is on the board SD card at ext4 partition /dev/mmcblk1p2. llama.cpp uses mmap and a one-token BOS warm-up before the timer. Each subsequent query starts with cleared KV state. During timing the model reads weights from the warm memory mapping. Storage read bandwidth, cold start, NVMe commands, programmable logic, NAND latency and network delivery were outside the measurement. Device clocks were sampled at 1.333 GHz under the userspace governor. There is no physical power measurement.

The board ran 18 timed decodes and two reserved single-thread reference decodes. All 18 exactly matched the corresponding prompt IDs, output IDs and UTF-8 output bytes. Independently, an Apple M1 running Ollama 0.31.1 with the same GGUF and greedy decoding generated matching output bytes on both prompts. Its returned context tokenization agreed with both board sequences after omitting board BOS. The Ollama response's token count and length limit also matched. Both engines use the same quantized checkpoint, so this verifies reproducibility across runtimes for these prompts. Higher-precision model accuracy and application quality require separate measurements.

- [Raw board timings and token IDs](evidence/runs.jsonl)
- [Reserved one-thread references](evidence/reference.json)
- [Independent Ollama responses](evidence/ollama.json)
- [Board identity, storage and hashes](evidence/board.txt)
- [Runtime diagnostic excerpt](evidence/runtime.txt)
- [Measurement contract](spec.md) and [frozen comparison identity](contract.json)

## Reproduce

Obtain the two pinned source artifacts and build on an ARM64 Linux environment ABI-compatible with Ubuntu 22.04.5. The measured client and shared libraries were built with GCC 11.4 in an ARM64 Ubuntu VM. Run the following from this directory.

```sh
git clone https://github.com/ggml-org/llama.cpp.git llama-source
git -C llama-source checkout 5f7e166cbf7b9ca928c7fad990098ef32358ac75
./build.sh "$PWD/llama-source" "$PWD/llama-build"
curl -fL https://huggingface.co/ggml-org/gemma-3-270m-GGUF/resolve/360e988e4c99209d62d171ca1a46aceb4b224791/gemma-3-270m-Q8_0.gguf -o model.gguf
```

Copy the CPU client and its four shared libraries from llama-build/bin, along with run.py, prompts.json and the model to the target. On the board, supply the client/library directory and an unused output directory.

```sh
python3 run.py --runtime ./cpu --model model.gguf --output run-001
```

To reproduce the independent check, import the pinned GGUF in Ollama 0.31.1 with a Modelfile consisting of `FROM ./model.gguf`. Start the local Ollama server and submit the two fixed prompts.

```sh
ollama create kv260-reference -f Modelfile
python3 check_ollama.py http://127.0.0.1:11434 kv260-reference run-001/reference.json > ollama.json
```

To publish verified, aggregated pairs to the live monitor, pass the exact source revision that built the candidate and the event directory used by that monitor. This archived CPU binary corresponds to source git revision 90729b9d87c5450328a3702e1e7ea957778878e8.

```sh
python3 publish.py run-001/runs.jsonl ollama.json /path/to/campaign/board-runs 90729b9d87c5450328a3702e1e7ea957778878e8
```

A patched backend can run the same workload against an external reference with
`--threads 4 --reference reference.json --paired-dot` and its `KV260_DOT_ROWS`
environment variable enabled. Each prompt then runs on both paths using the
same client and libraries. The runner alternates which path goes first by round.
It clears the backend's offload variables for controls and saves both control
and experimental timing rows, plus each process's diagnostics. Offload counts
and bitstream identity require inspection before publishing a physical result.
