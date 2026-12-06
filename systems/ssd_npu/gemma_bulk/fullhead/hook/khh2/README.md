# Four-port Gemma output head

Build the pinned Gemma 3 270M greedy-only runtime with four contiguous vocabulary partitions. Each 640-element input is quantized by the original ggml operator. The new callback returns the four highest signed Q40 scores for each 65,536-row port. Host code validates the partitions and compares all sixteen candidates, then passes the global best two to the existing certificate. The ordinary context and CPU fallback keep their original behavior.

The device plug-in exports `khh2_head_raw` using [the C ABI](khh2_user.h) and checks the KHH2 hardware ID, mode and features. The shared graph's KHH magic marks a private software operation. The driver checks the image identity. The production bundle contains the dedicated client and ggml/llama libraries. The software mock is built separately.

Run on ARM64 Linux using the pinned llama.cpp and checkpoint from the [Gemma board specification](../../../../gemma_board/spec.md). Start with a fresh output directory.

```sh
./build.sh /path/to/pristine/llama.cpp /tmp/khh2
python3 qualify.py /tmp/khh2/build/bin /path/to/gemma.gguf /tmp/khh2/mock.so \
  ../../../../gemma_board/evidence/ollama.json ../../../../gemma_evolution/holdout.json mock-evidence.json
```

Use the checked board runner with `LD_PRELOAD=libkhh2_user.so`, `KHH_ENABLE=1`, `GEMMA_SAMPLER=neon` and `KHH_VERIFY=1` for qualification or `KHH_VERIFY=0` for timing. A normal CPU control omits the enable flag. In the 16-token runs the client marks one warm-up, one prefill and fifteen decode submissions. See the [fixed acceptance contract](spec.md).
