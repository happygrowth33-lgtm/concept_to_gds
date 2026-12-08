# HP0 write coalescing at the resident decoder boundary

The current HP0 interface cannot combine multiple writes while preserving each producer’s success, fault and retirement behavior. Its transport has one local operation outstanding and returns a write result only after AXI B. The embedding producer explicitly waits for that result before it advances the output address or increments its confirmed byte count. A command-end drain on the v2 coalescer therefore creates a circular wait on the first write. Draining each accepted operation preserves progress but retains one B response per write. [Bound source and replay receipt](receipt.json)

## Measured embedding command

The local Icarus test instantiates the production move endpoint, tensor mover and `READ_LINES=1` transport taken from RTL commit `692b0fa99a6774530a119c5d3be207e87f4090b2`. It drives the real decode-position-6 embedding command, PC 1, opcode 2, token 9079, with a 640-element output at `0x20002000`. The memory responder returns the first read beat 24 clocks after AR, subsequent read beats every clock, and B 12 clocks after WLAST. The boundary runs from command acceptance to asserted retirement. Address-derived input words keep private weights out of the evidence. [Testbench](lifecycle.sv)

| Configuration | Command cycles | Accepted writes | Physical AW / W / B | Acknowledged output bytes | Outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| Canonical control | 3,250 | 160 | 160 / 160 / 160 | 2,560 | Success |
| v2, immediate drain per write | 3,570 | 160 | 160 / 160 / 160 | 2,560 | Success |
| v2, drain at retirement only | 4,995 observed | 1 | 0 / 0 / 0 | 0 | First write held, producer waiting |
| Canonical control, SLVERR on B 7 | 183 | 7 | 7 / 7 / 7 | 96 | Fault |
| v2, immediate drain, SLVERR on B 7 | 197 | 7 | 7 / 7 / 7 | 96 | Fault |

The successful control reproduced the recorded full-device command’s 3,250 cycles, three ARs, 48 physical R beats, all 203 logical read/write transactions in order and all physical write counts. The successful v2 case produced the same 160 write payloads as the local control. Its 320 additional cycles amount to 9.85% for this command. The two failing runs acknowledged six writes and issued no eighth write. The experiment connects the canonical AW/W to the coalescer and passes its real B back to the canonical transport. Conservative handshaking joins AW/W at the coalescer input. This setup measures the cost of this adapter under an always-ready subordinate. Independent channel stalls and block-level properties have separate coverage. [Reproduction and assertions](replay.py)

## Contiguity and visibility

The decode-position-6 HP0 trace contains 42,463 logical writes in local commands and 42,463 measured B responses. The table counts possible INCR transactions from their addresses with a maximum of 16 beats, a fence at each descriptor and a 4 KiB boundary. These hypothetical counts assume a producer can enqueue a further write before learning the preceding physical response.

| Traffic | Measured B and per-operation lower bound with this producer | Address runs, also fence every logical read | Address runs, allow intervening reads |
| --- | ---: | ---: | ---: |
| PC 1 embedding | 160 | 43 | 10 |
| All traced HP0 local commands, decode position 6 | 42,463 | 4,907 | 2,679 |

For the embedding, the 43 read-fenced runs comprise one singleton, ten three-beat runs, 31 four-beat runs and one five-beat run. Ignoring intervening reads produces ten 16-beat runs. The latter bound has no hazard check or clock model. The end-to-end impact remains unmeasured. [Trace calculations](receipt.json)

An interface that treats enqueue as success could let the producer run ahead, but a later failed burst provides one status for the whole burst. In the measured command, an error on the seventh operation exposes a 96-byte confirmed prefix and cancels subsequent work. A combined response cannot identify that boundary. A producer redesign would need an explicit error/commit contract, ordered visibility to subsequent reads including read-line hits and a drain before descriptor or host ownership changes. Standalone burst throughput does not establish those properties.

Run `python3 -B replay.py` from this directory for the JSON receipt. The script checks the source commit, coalescer digest and saved R19 trace digests, compiles into a temporary directory and runs five bounded cases. This evidence uses local simulation only. The physical queue and board were untouched.
