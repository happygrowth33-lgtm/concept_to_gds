# Claude numerical-review

Provider opinion, archived for attribution. [Numerical corrections](README.md).

**FFN 옵션 2 수치 사인오프**

- **최소 클록:** 10e9 ÷ (64 B × 0.8) = **195.3 MHz**
- **125 MHz (포트 한계):** 6.4 GB/s → W 1회 **11.75 ms**, 85.1 pass/s, 48.19 MAC/cycle
- **200 MHz (DDR 한계):** 10 GB/s → **7.52 ms**, 133 pass/s, 47.06 MAC/cycle
- **프리필 재사용:** 가능. 같은 가중치 블록을 타일 내 T개 토큰에 적용하면 처리량 ×T. 단일 토큰 디코드는 불가.
- **결정적 과제:** 가중치 고정형 토큰 배치 타일(640의 4블록 꼬리 포함). 타이밍 클로저는 미검증.
