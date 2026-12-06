# Gemma on KV260

| ID | Contract |
| --- | --- |
| G1 | Run every layer of ggml-org/gemma-3-270m-GGUF Q8_0 on a physical KV260 with one request, greedy selection, default model BOS handling and at most 16 generated tokens. Stop on end-of-generation. |
| G2 | Evaluate the exact two UTF-8 prompts in prompts.json in file order. For each prompt match output IDs, delivered bytes and tokenizer input IDs against a reserved one-thread board reference. A mismatch invalidates the comparison. |
| G3 | Primary rate is delivered output token count divided by board monotonic elapsed time from accepting the prompt string for tokenization until the final token bytes are appended to a process-local consumer. Include prompt processing, model forward, greedy selection and detokenization. Exclude RPC, model initialization and serialization of the result. |
| G4 | Report prefill forward time, time to first delivered token and inter-token throughput separately. Compare 1, 2 and 4 CPU threads with identical inputs and a model-resident warm-up. Use three rotated rounds, aggregate the two prompts by total tokens / total elapsed time per round, then take the median. |
| G5 | Retain raw records, runtime and artifact hashes, board characteristics, governor, mount backing the model, source commit and build flags. Run no other benchmark on the physical board during timing. |
| G6 | GPU offload disabled. Local CPU-only execution is the reference. A future CPU+PL candidate must use identical boundaries and supply a bitstream identity plus in-path evidence of the operator. |

The fixed prompts approximate short completion and storage-document continuation. They do not establish representative customer traffic. No reset or clock controls are modified. Context size is 256, batch cap 128 and one sequence. The oracle checks consistency with this particular quantized implementation. It does not measure accuracy against a higher precision model. The primary boundary ends inside the on-board application.

## Inputs

- Model revision 360e988e4c99209d62d171ca1a46aceb4b224791, file gemma-3-270m-Q8_0.gguf, SHA-256 e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881.
- llama.cpp revision 5f7e166cbf7b9ca928c7fad990098ef32358ac75. CPU architecture armv8-a, OpenMP and BLAS disabled. GCC release build.
