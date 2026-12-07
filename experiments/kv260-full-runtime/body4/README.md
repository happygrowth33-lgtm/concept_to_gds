# KHH2 + four B1 projection engines + optional fifth B8

This runtime relinks the frozen KHH2 CPU translation unit and retains its four-port khh2_head_raw certificate interface. Retain the board-qualified KHH2 client, graph library and remaining libraries. The body4-runtime.tgz delta contains libggml-cpu.so (83451e2af0fbc378464c5eb981193035bad9f3a751311578d87ea9df17d52d58) and libbody4_user.so (bd619424becce1aaa0229dd24826000a7937f089d0a048f4b9c585c7676415e4). Its archive SHA-256 is 2210a3ab9ab313fae7628ce087994f9b98cd7a4fe1597c5692fd342233cfcf43.

The target board owner uses an image-checked exclusive acquisition, the KHH2 head at A0020000, one aggregate four-register-window body driver spanning A0100000/A0180000/A0200000/A0280000, and the fifth PRG1 scalar worker at A0300000. Each worker's window is 512 KiB. The fifth is a separately owned driver with an exact expected address; previous A010 scalar modules must stay unloaded. Run application and raw fixture tests only with the matching image and three successfully probed devices, and drain all relevant devices before reconfiguration.

| FC_PROJECTION | Preload projection library | Routing |
| --- | --- | --- |
| native | No projection provider | Original Arm body, original KHH2 head if enabled |
| body4 | libbody4_user.so | One collective submit per input position; claim only active shards |
| prg | libprg_user.so | Fifth worker packs up to eight positions into one command |
| prg | libfc_hybrid.so | For each actual hardware tile, B1 selects the collective provider, B2–B8 selects the fifth provider |

For all measured modes pin KHH_ENABLE=1, KHH_VERIFY=0, PFL_ENABLE=0 and the identical libraries/worker assignment apart from the selected routing. The KHH2 provider must be present in LD_PRELOAD. FC_VERIFY=1 additionally checks the returned Q40, before publication, across three deterministic rows at every position of every body projection; use FC_VERIFY=0 for timed runs.

The hybrid DSO requires absolute FC_SCALAR_DSO and FC_FOUR_DSO paths. It dlopens those underlying DSOs privately and is the only preloaded projection provider. A one-position last-layer gather or residual tail also routes to four B1 workers. FC_ROUTE records the actual tile decision and the immediately following host FC_DMA record binds it to the graph tensor. The first collective version kernel-stages the actual source weights on each call; its counters include that cost. The four input DMA engines each read the same activation separately. The host waits for all active workers to finish, checks every child status/count/response mask before consuming exactly one complete read, and leaves native failure closed. The synchronous graph issues the KHH2 head separately after body completion. The board owner enforces exclusive occupancy across clients.

The isolated C provider mock verifies 42 combinations with 14 shape boundaries across K=640/1024/2048 and checks that three malformed/failing submissions cannot trigger a result read. Independent kernel double coverage is under driver/evidence. Unit route tests exercise every B=1–8 and reject B=9. qualify_hybrid.py provides a normal three-worker full-model host test with explicit software models for both paths and the four-port KHH2 integer head. Its simulated cycle counts have no physical performance meaning.

## Fifth-port qualification

The neighboring fifth/package.py creates the fifth-only module sources. Their SHA256 is fae3a2cabe4a8c2c760175f485128d642280be9a86f3b7e3491ddfddfc768fca for the delivered archive; check the recorded digest on each transport. The only difference from the base PRG1 module is the expected aperture A0300000. Load prg_image=1 and select the buffer size with the board acquisition script. The unprivileged production-user-provider cases in fifth/qualify.py compare independent exact signed gold for widths 20/32/64 blocks and B1/B3/B6 on the captured public Cortex-A53 inputs. The original Gen1 B8 and odd-tail fixtures remain applicable. The live board runner separately validates custom node addresses, devices, clocks, KHH2 authority, PRJ4 authority and all-device quiescence.
