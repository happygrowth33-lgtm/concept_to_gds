# Claude cross-review

Provider opinion, archived for attribution. [Numerical corrections](README.md).

**FFN 옵션 (2) 교차검토 결론**

- **정정:** 64B/cycle × 32/34 = **60.24** MAC/cycle입니다 (60.16은 0.94 반올림). "prefill에서 activation만 재사용 가능"은 틀렸습니다. 가중치 타일을 한 번 스트리밍해 P개 위치에 적용하면 바이트당 P×32/34 MAC이고, 온칩에는 타일과 P개 activation만 있으면 됩니다.
- **II/roofline:** 시간 = max(가중치 바이트/(16B·f_mem), MAC/(M·f_cmp)). P≥2면 compute 바운드이고 가중치 스트림 II≈P입니다.
- **프레이밍:** 17비트=8블록 gearbox는 II=1에서 엔진당 15.06 MAC/cycle, 34→48B 패딩은 10.67이라 동률에 1.41배 클록(125→176MHz)이 필요합니다.
- **순위 (MAC/µs):** gearbox@200 (12.0k) > 패딩@200 (8.5k) > gearbox@125 (7.5k) > 패딩@125 (5.3k).
- **권고:** decode(P=1)는 gearbox, prefill은 타일 재사용으로 가면 패딩 손실이 가려집니다.

4엔진은 제 가정이고, 44.86의 출처는 확인하지 못했습니다.
