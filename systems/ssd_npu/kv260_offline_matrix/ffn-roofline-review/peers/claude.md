# Claude initial

Provider opinion, archived for attribution. [Numerical corrections](README.md).

**FFN roofline 리뷰 (계산만, 신규 실측 없음)**

**1. 달성치 vs 명목 피크**
- Q8_0는 1.0625 B/MAC이므로 4포트×16 B = 64 B/cycle → 피크 60.2 MAC/cycle.
- Layer0 실제: 2,621,440 MAC / 58,433 = **44.9 MAC/cycle (74.6%)**.
- 바이트 공급이 한계이며 8 DSP는 처리량 지표가 아닙니다.

**2. 타이밍 (II 유지)**
- Setup: 경로 7.6 ns 중 라우팅 84.5%라 논리가 아닌 팬아웃·배치 문제입니다. count를 타일별로 복제해 레지스터링하고, 조합 ready 대신 skid/credit을 쓰면 latency만 늘고 II는 유지됩니다.
- Hold: 주파수와 무관해 125 MHz로도 안 풀립니다. OOC 클록 스큐 아티팩트일 수 있으니 in-context 라우팅으로 재확인하고, 남으면 RAM 입력에 로컬 레지스터를 둡니다.

**3. 클록 vs 대역**
- 로컬 4포트 상한: 125 MHz에서 8 GB/s, 200 MHz에서 12.8 GB/s.
- 외부 10 GB/s와의 정합점은 **156.25 MHz**이고, 200 MHz의 실익은 1.6×가 아닌 1.25×입니다.
- Full FFN 하한: 75.2 MB / 10 GB/s = **7.52 ms** (125 MHz 이상적 9.40 ms, 현재 stall 기준 약 12.6 ms).
- 가중치 75 MB는 온칩 프리필이 불가능합니다. 재사용 대상은 gate/up이 공유하는 입력 activation뿐입니다.

**4. 대안 반박**
- 엔진/DSP 증설: 공급 한계라 이득이 0입니다.
- 200 MHz 강행: stall 제거(1.34×)가 더 크고 쌉니다.

**5. 다음 실험**
- 125 MHz에서 stall 제거 후 in-context로 setup/hold를 닫습니다.
- 보드에서 layer0 gate+up의 cycle counter와 bit-exact 체크섬을 측정합니다.
- 현재 CPU FFN을 같은 조건에서 재측정합니다.

**6. 가짜 token/s 방지**
- 208.696은 head 전용이므로 합산·외삽하지 않습니다.
- 구 CPU 19.746 ms가 유효하다는 가정에서도 decode는 16.21 → 최대 약 20 tok/s입니다. 보드 E2E 실측 전에는 "예상 상한"으로만 표기합니다.
