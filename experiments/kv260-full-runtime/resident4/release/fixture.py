"""Explicitly nonprogrammable Vivado fixture adapted from GDE1 test_release_bridge.py at 7201f042efc96c282c15ea399a81c0204a1c365b."""
import json
import struct
from pathlib import Path
from . import physical_gates as BR

def make_tlv_bit(design: str, part: str, date_s: str, time_s: str, raw_stream: bytes) -> bytes:
    assert len(raw_stream) % 4 == 0
    out = bytearray(BR.XILINX_BIT_PREAMBLE)
    for tag, val in (("a", design), ("b", part), ("c", date_s), ("d", time_s)):
        enc = val.encode("ascii") + b"\x00"
        out.append(ord(tag))
        out.extend(struct.pack(">H", len(enc)))
        out.extend(enc)
    out.append(ord("e"))
    out.extend(struct.pack(">I", len(raw_stream)))
    out.extend(raw_stream)
    return bytes(out)


def swap32(raw_stream: bytes) -> bytes:
    swapped = bytearray(len(raw_stream))
    swapped[0::4] = raw_stream[3::4]
    swapped[1::4] = raw_stream[2::4]
    swapped[2::4] = raw_stream[1::4]
    swapped[3::4] = raw_stream[0::4]
    return bytes(swapped)


def build_valid_wrapper_v(stage_dir: Path) -> str:
    ports = json.loads((stage_dir / "board-ports.json").read_text())
    decls = [f"    {io} wire [{width - 1}:0] {name}" for name, (io, width) in ports.items()]
    return "module gemma_resident_wrapper(\n" + ",\n".join(decls) + "\n);\nendmodule\n"


def populate_synthetic_vivado_out(stage_dir: Path, out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=False)
    sums_lines = (stage_dir / "SHA256SUMS").read_text().splitlines()
    verified_rows = [f"{ln.split('  ', 1)[1]}: OK" for ln in sums_lines]
    (out_dir / "source-verified.log").write_text("\n".join(verified_rows) + "\n")

    (out_dir / "generated_wrapper.v").write_text(build_valid_wrapper_v(stage_dir))
    (out_dir / "bd-port-check.log").write_text("153 generated BD port declarations verified\n")

    vivado_lines = [
        "# Vivado v2022.2 synthetic offline test fixture log (" + BR.SYNTHETIC_PART + ")",
        "THREADS general.maxThreads 1",
        "THREADS synth.maxThreads 1",
        "CLOCK /ps/pl_clk0 99999001 Hz",
        "DRIVER decoder_resetn /rst/peripheral_aresetn",
        "DRIVER decoder_clk /fabric_clock/clk_out1",
        "ADDRESS /ps/Data /csr/SEG_csr_Reg 0xA0800000 64K",
        "CLOCK /csr 124998751 Hz",
    ]
    for lane in range(4):
        gp = lane + 2
        vivado_lines.extend(
            [
                f"CLOCK /hp{lane} 124998751 Hz",
                f"CLOCK /ps/S_AXI_HP{lane}_FPD 124998751 Hz",
                f"ADDRESS /hp{lane} /ps/SAXIGP{gp}/HP{lane}_DDR_LOW/SEG_ps_HP{lane}_DDR_LOW 0x00000000 2G",
            ]
        )
    vivado_lines.extend(
        [
            "PS_ONLY 153 generated BD port declarations verified",
            "INFO: [Synth 8-3876] $readmem data file 'deck.hex' is read successfully",
            "INFO: [Synth 8-3876] $readmem data file 'gelu_groups.hex' is read successfully",
            "INFO: [Synth 8-3876] $readmem data file 'gelu_shapes.hex' is read successfully",
            "MEMORY_IMAGES 3 reported read, 0 diagnostics",
            "PS_ONLY actual native RTL synthesized as decoder",
            "CLOSED decoder max 0.618 ns",
            "CLOSED decoder min 0.041 ns",
            "CLOSED global max 0.512 ns",
            "CLOSED global min 0.019 ns",
        ]
    )
    (out_dir / "vivado.log").write_text("\n".join(vivado_lines) + "\n")

    (out_dir / "route.rpt").write_text(
        "Design Route Status\n"
        "                                               :      # nets :\n"
        "   ------------------------------------------- : ----------- :\n"
        "   # of logical nets.......................... :      142310 :\n"
        "       # of nets not needing routing.......... :       51200 :\n"
        "       # of routable nets..................... :       91110 :\n"
        "           # of fully routed nets............. :       91110 :\n"
        "       # of nets with routing errors.......... :           0 :\n"
        "   ------------------------------------------- : ----------- :\n"
    )

    check_timing_rows = "\n".join(
        f"{idx}. checking {cat} (0)" for idx, cat in enumerate(BR.CHECK_TIMING_CATEGORIES, start=1)
    )
    (out_dir / "timing.rpt").write_text(
        "| Tool Version      : Vivado v.2022.2 (lin64)\n"
        "| Design            : gemma_resident_top\n"
        "| Device            : xck26-sfvc784\n\n"
        "check_timing report\n"
        f"{check_timing_rows}\n\n"
        "| Design Timing Summary\n"
        "    WNS(ns)      TNS(ns)  TNS Failing Endpoints  TNS Total Endpoints      "
        "WHS(ns)      THS(ns)  THS Failing Endpoints  THS Total Endpoints     "
        "WPWS(ns)     TPWS(ns)  TPWS Failing Endpoints  TPWS Total Endpoints\n"
        "    -------      -------  ---------------------  -------------------      "
        "-------      -------  ---------------------  -------------------     "
        "--------     --------  ----------------------  --------------------\n"
        "      0.512        0.000                      0               184220        "
        "0.019        0.000                      0               184220        "
        "3.500        0.000                       0                 74112\n\n"
        "All user specified timing constraints are met.\n"
    )

    (out_dir / "clocks.rpt").write_text(
        "Clock Report\n"
        "Clock                                      Period(ns)  Waveform(ns)   Attributes  Sources\n"
        "clk_pl_0                                   10.000      {0.000 5.000}  P           {fabric/gemma_resident_i/ps/inst/PS8_i/PLCLK[0]}\n"
        "fabric/gemma_resident_i/fabric_clock/clk   10.000      {0.000 5.000}  P           {fabric/gemma_resident_i/fabric_clock/inst/clk_in1}\n"
        "clk_out1_gemma_resident_fabric_clock_0     8.000       {0.000 4.000}  P,G,A       {fabric/gemma_resident_i/fabric_clock/inst/mmcme4_adv_inst/CLKOUT0}\n"
    )

    (out_dir / "clock-interaction.rpt").write_text(
        "Clock Interaction Table\n"
        "From Clock                              To Clock                                Clock Edges  WNS(ns)  TNS(ns)    Endpoints    Endpoints  Requirement(ns)  Classification  Constraints\n"
        "clk_out1_gemma_resident_fabric_clock_0  clk_out1_gemma_resident_fabric_clock_0  rise - rise     0.51     0.00            0       184220             8.00  Clean           None\n"
    )

    (out_dir / "drc.rpt").write_text(
        "| Tool Version : Vivado v.2022.2 (lin64)\n"
        "| Design       : gemma_resident_top\n"
        f"| Device       : {BR.SYNTHETIC_PART}\n"
        "| Design State : Fully Routed\n\n"
        "+-----------+----------+------------------------+------------+\n"
        "| Rule      | Severity | Description            | Violations |\n"
        "+-----------+----------+------------------------+------------+\n"
        "| DPOP-3    | Warning  | PREG Output pipelining | 2          |\n"
        "+-----------+----------+------------------------+------------+\n"
    )

    (out_dir / "utilization.rpt").write_text(
        "+----------------------------+-------+-------+------------+-----------+-------+\n"
        "|          Site Type         |  Used | Fixed | Prohibited | Available | Util% |\n"
        "+----------------------------+-------+-------+------------+-----------+-------+\n"
        "| CLB LUTs                   | 68412 |     0 |          0 |    117120 | 58.41 |\n"
        "| CLB Registers              | 52310 |     0 |          0 |    234240 | 22.33 |\n"
        "+----------------------------+-------+-------+------------+-----------+-------+\n"
    )

    (out_dir / "hierarchical-utilization.rpt").write_text(
        "+--------------------+--------------------+------------+------------+---------+------+-------+--------+--------+------+------------+\n"
        "| Instance           | Module             | Total LUTs | Logic LUTs | LUTRAMs | SRLs |  FFs  | RAMB36 | RAMB18 | URAM | DSP Blocks |\n"
        "+--------------------+--------------------+------------+------------+---------+------+-------+--------+--------+------+------------+\n"
        "| gemma_resident_top | (top)              |      68412 |      65100 |    1900 | 1412 | 52310 |    116 |     12 |   32 |         84 |\n"
        "|   decoder          | gemma_decoder_kv260|      61204 |      58312 |    1720 | 1172 | 44812 |    116 |     12 |   32 |         84 |\n"
        "+--------------------+--------------------+------------+------------+---------+------+-------+--------+--------+------+------------+\n"
    )

    (out_dir / "bootgen.log").write_text(
        "****** Xilinx Bootgen v2022.2.0\n"
        "[INFO]   : Bootimage generated successfully\n"
    )

    raw_payload = (
        b"\xff" * 32
        + BR.XILINX_RAW_SYNC
        + BR.SYNTHETIC_MARKER
        + b"\x00" * (256 - 32 - len(BR.XILINX_RAW_SYNC) - len(BR.SYNTHETIC_MARKER))
    )
    assert len(raw_payload) == 256
    bit_bytes = make_tlv_bit(
        "gemma_resident_top;UserID=0XFFFFFFFF;Version=2022.2",
        BR.SYNTHETIC_PART,
        "2026/12/08",
        "07:30:00",
        raw_payload,
    )
    bin_bytes = swap32(raw_payload)
    (out_dir / "image.bit").write_bytes(bit_bytes)
    (out_dir / "image.bit.bin").write_bytes(bin_bytes)
    bit_sha = BR.sha256_bytes(bit_bytes)
    bin_sha = BR.sha256_bytes(bin_bytes)
    (out_dir / "payload.sha256").write_text(f"{bit_sha}  image.bit\n{bin_sha}  image.bit.bin\n")
    return {"bit_sha": bit_sha, "bin_sha": bin_sha}
