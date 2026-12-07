"""Vivado 2022.2 and Bootgen evidence checks shared with the GDE1 release bridge.

Source snapshot SHA256 acf5cf260e9724171b6a6270f16c71e2acad70d85dd03ff7b73af302110ad376
from resident/release/bind_release.py at 7201f042efc96c282c15ea399a81c0204a1c365b. The CSR compatible is supplied by the caller.
"""
import hashlib
import re
import struct
import subprocess
from pathlib import Path

TARGET_PART = "xck26-sfvc784-2LV-c"
SYNTHETIC_PART = "synthetic-fixture-do-not-deploy"
SYNTHETIC_MARKER = b"SYNTHETIC_FIXTURE_DO_NOT_DEPLOY"
XCK26_BIN_BYTES = 7797692
XILINX_BIT_PREAMBLE = bytes.fromhex("00090ff00ff00ff00ff0000001")
XILINX_RAW_SYNC = bytes.fromhex("000000bb11220044ffffffffffffffffaa995566")
XILINX_BIN_SYNC = bytes.fromhex("bb00000044002211ffffffffffffffff665599aa")


CSR_BASE = 0xA0800000
CSR_BYTES = 0x10000
DDR_LOW_BYTES = 0x80000000
PL0_CLK_ID = 71
PL0_REF_HZ = 100_000_000
DECODER_CLK_HZ = 125_000_000
DECODER_PERIOD_NS = 8.0
EXPECTED_AFI_PAIRS = tuple((port, 0) for port in range(4, 12))
EXPECTED_WRAPPER_PORTS = 153

REQUIRED_VIVADO_FILES = (
    "source-verified.log",
    "vivado.log",
    "bd-port-check.log",
    "generated_wrapper.v",
    "route.rpt",
    "timing.rpt",
    "clocks.rpt",
    "clock-interaction.rpt",
    "utilization.rpt",
    "hierarchical-utilization.rpt",
    "drc.rpt",
    "bootgen.log",
    "payload.sha256",
    "image.bit",
    "image.bit.bin",
)

CHECK_TIMING_CATEGORIES = (
    "no_clock",
    "constant_clock",
    "pulse_width_clock",
    "unconstrained_internal_endpoints",
    "no_input_delay",
    "no_output_delay",
    "multiple_clock",
    "generated_clocks",
    "loops",
    "partial_input_delay",
    "partial_output_delay",
    "latch_loops",
)


class ReleaseError(ValueError):
    """Raised when any post-route or release-binding evidence check fails."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise ReleaseError(message)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_sha256(text: object) -> bool:
    return isinstance(text, str) and bool(re.fullmatch(r"[0-9a-f]{64}", text))


def parse_vivado_bytes(token: str) -> int:
    cleaned = token.strip().replace("_", "")
    m_hex = re.fullmatch(r"0[xX]([0-9a-fA-F]+)", cleaned)
    if m_hex:
        return int(m_hex.group(1), 16)
    m_unit = re.fullmatch(r"(\d+)([KMGkmg]?)", cleaned)
    if m_unit:
        shifts = {"": 0, "K": 10, "M": 20, "G": 30}
        return int(m_unit.group(1)) << shifts[m_unit.group(2).upper()]
    raise ReleaseError(f"unrecognized Vivado byte token: {token!r}")



def parse_xilinx_bit_tlv(bit_bytes: bytes) -> dict[str, object]:
    require(
        bit_bytes.startswith(XILINX_BIT_PREAMBLE),
        "image.bit missing standard Xilinx .bit TLV preamble",
    )
    pos = len(XILINX_BIT_PREAMBLE)
    fields: dict[str, bytes] = {}
    while pos < len(bit_bytes):
        tag = chr(bit_bytes[pos])
        pos += 1
        if tag == "e":
            require(pos + 4 <= len(bit_bytes), "truncated Xilinx .bit 'e' length")
            (length,) = struct.unpack(">I", bit_bytes[pos : pos + 4])
            pos += 4
            require(pos + length == len(bit_bytes), "image.bit 'e' payload length does not match file end")
            fields["e"] = bit_bytes[pos:]
            break
        require(tag in ("a", "b", "c", "d") and pos + 2 <= len(bit_bytes), f"unexpected Xilinx .bit TLV tag {tag!r}")
        (length,) = struct.unpack(">H", bit_bytes[pos : pos + 2])
        pos += 2
        require(pos + length <= len(bit_bytes), f"truncated Xilinx .bit field {tag!r}")
        fields[tag] = bit_bytes[pos : pos + length]
        pos += length
    for req_tag in ("a", "b", "c", "d", "e"):
        require(req_tag in fields, f"missing Xilinx .bit TLV field {req_tag!r}")
    return {
        "design": fields["a"].rstrip(b"\x00").decode("ascii", errors="strict"),
        "part": fields["b"].rstrip(b"\x00").decode("ascii", errors="strict"),
        "date": fields["c"].rstrip(b"\x00").decode("ascii", errors="strict"),
        "time": fields["d"].rstrip(b"\x00").decode("ascii", errors="strict"),
        "raw_stream": fields["e"],
    }


def verify_payload(vivado_out: Path, synthetic_test_only: bool) -> dict[str, object]:
    payload_lines = [ln.strip() for ln in (vivado_out / "payload.sha256").read_text().splitlines() if ln.strip()]
    require(len(payload_lines) == 2, "payload.sha256 must list exactly image.bit and image.bit.bin")
    recorded: dict[str, str] = {}
    for row in payload_lines:
        parts = re.split(r"\s+", row, maxsplit=1)
        require(len(parts) == 2 and is_sha256(parts[0]), f"malformed payload.sha256 line: {row!r}")
        name = parts[1].lstrip("*")
        recorded[name] = parts[0]
    require(set(recorded) == {"image.bit", "image.bit.bin"}, "payload.sha256 filenames mismatch")

    bit_path = vivado_out / "image.bit"
    bin_path = vivado_out / "image.bit.bin"
    bit_bytes = bit_path.read_bytes()
    bin_bytes = bin_path.read_bytes()
    bit_sha = sha256_bytes(bit_bytes)
    bin_sha = sha256_bytes(bin_bytes)
    require(bit_sha == recorded["image.bit"], "image.bit SHA-256 does not match payload.sha256")
    require(bin_sha == recorded["image.bit.bin"], "image.bit.bin SHA-256 does not match payload.sha256")

    bootgen_log = (vivado_out / "bootgen.log").read_text()
    require(
        "Xilinx Bootgen v2022.2" in bootgen_log
        and "[INFO]   : Bootimage generated successfully" in bootgen_log
        and "[ERROR]" not in bootgen_log.upper(),
        "bootgen.log missing clean v2022.2 Bootimage generation confirmation",
    )

    tlv = parse_xilinx_bit_tlv(bit_bytes)
    design_info = str(tlv["design"])
    part_name = str(tlv["part"])
    raw_stream = bytes(tlv["raw_stream"])
    require(
        design_info.startswith("gemma_resident_top;") and "Version=2022.2" in design_info,
        f"unexpected image.bit design header: {design_info!r}",
    )
    require(len(raw_stream) > 0 and len(raw_stream) % 4 == 0, "unaligned configuration stream in image.bit")
    require(len(bin_bytes) == len(raw_stream), "image.bit.bin byte length differs from image.bit configuration stream")

    swapped = bytearray(len(raw_stream))
    swapped[0::4] = raw_stream[3::4]
    swapped[1::4] = raw_stream[2::4]
    swapped[2::4] = raw_stream[1::4]
    swapped[3::4] = raw_stream[0::4]
    require(
        bytes(swapped) == bin_bytes,
        "image.bit.bin is not the exact 32-bit word-swapped ZynqMP Bootgen image of image.bit",
    )

    if synthetic_test_only:
        require(
            part_name == SYNTHETIC_PART and SYNTHETIC_MARKER in raw_stream,
            "--synthetic-test-only accepts only explicit non-deployable synthetic fixtures",
        )
    else:
        for fname in REQUIRED_VIVADO_FILES:
            raw_content = (vivado_out / fname).read_bytes()
            require(
                SYNTHETIC_MARKER not in raw_content and SYNTHETIC_PART.encode() not in raw_content,
                f"synthetic test fixture marker rejected in production mode: {fname}",
            )
        require(part_name == TARGET_PART, f"production image.bit part must be {TARGET_PART}, got {part_name!r}")
        require(
            len(bin_bytes) == XCK26_BIN_BYTES,
            f"production XCK26 image.bit.bin must be {XCK26_BIN_BYTES} bytes, got {len(bin_bytes)}",
        )
        require(
            XILINX_RAW_SYNC in raw_stream[:512] and XILINX_BIN_SYNC in bin_bytes[:512],
            "production bitstream missing Xilinx XCK26 configuration sync header",
        )

    return {
        "image_bit_sha256": bit_sha,
        "bitstream_bin_sha256": bin_sha,
        "image_bit_bytes": len(bit_bytes),
        "bitstream_bin_bytes": len(bin_bytes),
        "bit_design_header": design_info,
        "bit_part": part_name,
        "bit_build_date": tlv["date"],
        "bit_build_time": tlv["time"],
        "bootgen_word_swap_verified": True,
    }


def verify_routed_io_clocks_and_timing(stage: Path, vivado_out: Path, synthetic_test_only: bool, compatible: str) -> dict[str, object]:
    wrapper = vivado_out / "generated_wrapper.v"
    tcl_proc = subprocess.run(
        ["tclsh", str(stage / "ports.tcl"), str(wrapper), str(stage / "board-ports.txt")],
        capture_output=True,
        text=True,
    )
    require(
        tcl_proc.returncode == 0 and tcl_proc.stdout.strip() == f"{EXPECTED_WRAPPER_PORTS} generated BD port declarations verified",
        f"generated_wrapper.v failed Tcl BD port verification: {tcl_proc.stderr or tcl_proc.stdout}",
    )
    bd_check_log = (vivado_out / "bd-port-check.log").read_text().strip()
    require(
        bd_check_log == f"{EXPECTED_WRAPPER_PORTS} generated BD port declarations verified",
        f"unexpected bd-port-check.log: {bd_check_log!r}",
    )

    vivado_log = (vivado_out / "vivado.log").read_text()
    bad_mem = re.findall(
        r"^(?:WARNING|CRITICAL WARNING|ERROR).*(?:readmem|[Cc]ould not open|[Cc]annot open).*$",
        vivado_log,
        flags=re.M,
    )
    require(not bad_mem, f"Vivado memory-image diagnostics detected: {bad_mem}")
    for thread_gate in ("THREADS general.maxThreads 1", "THREADS synth.maxThreads 1"):
        require(re.search(rf"^{re.escape(thread_gate)}$", vivado_log, flags=re.M), f"missing {thread_gate} in vivado.log")
    require(
        re.search(r"^MEMORY_IMAGES \d+ reported read, 0 diagnostics$", vivado_log, flags=re.M),
        "missing clean MEMORY_IMAGES verification in vivado.log",
    )
    require(
        re.search(rf"^PS_ONLY {EXPECTED_WRAPPER_PORTS} generated BD port declarations verified$", vivado_log, flags=re.M),
        "missing PS_ONLY wrapper port check in vivado.log",
    )
    m_decoder = re.search(r"^PS_ONLY actual native RTL synthesized as (\S+)$", vivado_log, flags=re.M)
    require(m_decoder is not None and "decoder" in m_decoder.group(1), "missing synthesized native decoder cell in vivado.log")

    for sink, driver in (("decoder_resetn", "/rst/peripheral_aresetn"), ("decoder_clk", "/fabric_clock/clk_out1")):
        require(
            re.search(rf"^DRIVER {re.escape(sink)} {re.escape(driver)}$", vivado_log, flags=re.M),
            f"missing BD driver proof for {sink} -> {driver}",
        )

    clock_targets = {
        "/ps/pl_clk0": PL0_REF_HZ,
        "/csr": DECODER_CLK_HZ,
        **{f"/hp{lane}": DECODER_CLK_HZ for lane in range(4)},
        **{f"/ps/S_AXI_HP{lane}_FPD": DECODER_CLK_HZ for lane in range(4)},
    }
    observed_bd_clocks: dict[str, float] = {}
    for obj, expected_hz in clock_targets.items():
        m_clk = re.search(rf"^CLOCK {re.escape(obj)} ([0-9.eE+-]+) Hz$", vivado_log, flags=re.M)
        require(m_clk is not None, f"missing BD CLOCK attestation for {obj}")
        actual_hz = float(m_clk.group(1))
        require(abs(actual_hz - expected_hz) <= 0.001 * expected_hz, f"BD clock out of tolerance on {obj}: {actual_hz}")
        observed_bd_clocks[obj] = actual_hz

    addr_rows = re.findall(r"^ADDRESS (\S+) (\S+) (\S+) (\S+)$", vivado_log, flags=re.M)
    csr_ok = False
    hp_ok = [False, False, False, False]
    for space, seg, raw_off, raw_rng in addr_rows:
        off = parse_vivado_bytes(raw_off)
        rng = parse_vivado_bytes(raw_rng)
        tail = seg.rsplit("/", 1)[-1]
        if space == "/ps/Data" and tail == "SEG_csr_Reg":
            require((off, rng) == (CSR_BASE, CSR_BYTES), f"unexpected CSR map: {off:#x} {rng:#x}")
            csr_ok = True
        for lane in range(4):
            if space.startswith(f"/hp{lane}") and re.fullmatch(rf"SEG_.*HP{lane}_DDR_LOW", tail):
                require((off, rng) == (0, DDR_LOW_BYTES), f"unexpected HP{lane} DDR map: {off:#x} {rng:#x}")
                hp_ok[lane] = True
    require(csr_ok and all(hp_ok), "missing verified BD address maps for CSR 0xA0800000/64K or HP0..HP3 2G low DDR")

    closed_slacks: dict[str, float] = {}
    for scope in ("decoder", "global"):
        for delay in ("max", "min"):
            m_cl = re.search(rf"^CLOSED {scope} {delay} ([+-]?\d+(?:\.\d+)?) ns$", vivado_log, flags=re.M)
            require(m_cl is not None, f"missing CLOSED {scope} {delay} gate in vivado.log")
            val = float(m_cl.group(1))
            require(val > 0.0, f"non-positive CLOSED {scope} {delay} slack: {val} ns")
            closed_slacks[f"{scope}_{delay}_ns"] = val

    route_txt = (vivado_out / "route.rpt").read_text()
    m_logical = re.search(r"# of logical nets[^:]*:\s*(\d+)\s*:", route_txt)
    m_routable = re.search(r"# of routable nets[^:]*:\s*(\d+)\s*:", route_txt)
    m_routed = re.search(r"# of fully routed nets[^:]*:\s*(\d+)\s*:", route_txt)
    m_rerr = re.search(r"# of nets with routing errors[^:]*:\s*(\d+)\s*:", route_txt)
    require(all((m_logical, m_routable, m_routed, m_rerr)), "incomplete route.rpt summary fields")
    logical_nets = int(m_logical.group(1))
    routable_nets = int(m_routable.group(1))
    fully_routed = int(m_routed.group(1))
    route_errors = int(m_rerr.group(1))
    require(
        logical_nets > 0 and routable_nets > 0 and fully_routed == routable_nets and route_errors == 0,
        f"incomplete or failed routing: {fully_routed}/{routable_nets} routed, {route_errors} errors",
    )

    timing_txt = (vivado_out / "timing.rpt").read_text()
    if not synthetic_test_only:
        require("Vivado v.2022.2" in timing_txt and "Device            : xck26-sfvc784" in timing_txt, "timing.rpt header mismatch")
    for category in CHECK_TIMING_CATEGORIES:
        m_cat = re.search(rf"^\d+\.\s+checking\s+{re.escape(category)}\s+\((\d+)\)", timing_txt, flags=re.M)
        require(m_cat is not None and int(m_cat.group(1)) == 0, f"timing.rpt check_timing {category} non-zero or missing")
    require("All user specified timing constraints are met." in timing_txt, "timing.rpt constraints not met")

    m_tsum = re.search(
        r"WNS\(ns\)\s+TNS\(ns\)\s+TNS Failing Endpoints\s+TNS Total Endpoints\s+"
        r"WHS\(ns\)\s+THS\(ns\)\s+THS Failing Endpoints\s+THS Total Endpoints\s+"
        r"WPWS\(ns\)\s+TPWS\(ns\)\s+TPWS Failing Endpoints\s+TPWS Total Endpoints\s*\n"
        r"\s*-+[^\n]*\n"
        r"\s*([+-]?\d+\.\d+)\s+([+-]?\d+\.\d+)\s+(\d+)\s+(\d+)\s+"
        r"([+-]?\d+\.\d+)\s+([+-]?\d+\.\d+)\s+(\d+)\s+(\d+)\s+"
        r"([+-]?\d+\.\d+)\s+([+-]?\d+\.\d+)\s+(\d+)\s+(\d+)",
        timing_txt,
    )
    require(m_tsum is not None, "missing Design Timing Summary numeric row in timing.rpt")
    wns, tns = float(m_tsum.group(1)), float(m_tsum.group(2))
    tns_fail, tns_total = int(m_tsum.group(3)), int(m_tsum.group(4))
    whs, ths = float(m_tsum.group(5)), float(m_tsum.group(6))
    ths_fail, ths_total = int(m_tsum.group(7)), int(m_tsum.group(8))
    wpws, tpws = float(m_tsum.group(9)), float(m_tsum.group(10))
    tpws_fail, tpws_total = int(m_tsum.group(11)), int(m_tsum.group(12))
    require(
        wns > 0.0 and tns == 0.0 and tns_fail == 0 and tns_total > 0
        and whs > 0.0 and ths == 0.0 and ths_fail == 0 and ths_total > 0
        and wpws > 0.0 and tpws == 0.0 and tpws_fail == 0 and tpws_total > 0,
        f"timing summary failed: WNS={wns} (fail={tns_fail}), WHS={whs} (fail={ths_fail}), WPWS={wpws} (fail={tpws_fail})",
    )

    clocks_txt = (vivado_out / "clocks.rpt").read_text()
    m_pl0 = re.search(
        r"^(\S+)\s+(\d+\.\d+)\s+\{[^}]+\}\s+(\S+)\s+\{[^}]*/ps/inst/PS8_i/PLCLK\[0\]\}",
        clocks_txt,
        flags=re.M,
    )
    require(m_pl0 is not None, "clocks.rpt missing PS8 PLCLK[0] reference clock")
    pl0_period_ns = float(m_pl0.group(2))
    require(abs(pl0_period_ns - 10.0) <= 0.02 and "P" in m_pl0.group(3), f"unexpected PL0 clock period {pl0_period_ns} ns")

    mmcm_clocks = re.findall(
        r"^(\S+)\s+(\d+\.\d+)\s+\{[^}]+\}\s+(\S+)\s+\{[^}]*fabric_clock/inst/mmcme4_adv_inst/CLKOUT\d+\}",
        clocks_txt,
        flags=re.M,
    )
    require(len(mmcm_clocks) == 1, f"expected single MMCM output clock in clocks.rpt, found {len(mmcm_clocks)}")
    dec_clk_name, dec_period_raw, dec_attrs = mmcm_clocks[0]
    dec_period_ns = float(dec_period_raw)
    require(
        abs(dec_period_ns - DECODER_PERIOD_NS) <= 0.02 and "P" in dec_attrs and "G" in dec_attrs,
        f"unexpected routed decoder clock {dec_clk_name}: period={dec_period_ns} ns attrs={dec_attrs}",
    )

    ci_txt = (vivado_out / "clock-interaction.rpt").read_text()
    require("Unsafe" not in ci_txt, "unsafe clock interaction reported in clock-interaction.rpt")
    ci_rows = re.findall(
        r"^\S+\s+\S+\s+rise - rise\s+[+-]?\d+\.\d+\s+[+-]?\d+\.\d+\s+(\d+)\s+\d+",
        ci_txt,
        flags=re.M,
    )
    require(ci_rows and all(int(f) == 0 for f in ci_rows), "clock-interaction.rpt missing clean clock-pair table or has failing endpoints")

    drc_txt = (vivado_out / "drc.rpt").read_text()
    require("Design State : Fully Routed" in drc_txt, "drc.rpt design state is not Fully Routed")
    if not synthetic_test_only:
        require(f"Device       : {TARGET_PART}" in drc_txt, "drc.rpt device mismatch")
    require(
        not re.search(r"\|\s*(?:Critical Warning|Error)\s*\|", drc_txt, flags=re.I),
        "blocking Error or Critical Warning found in drc.rpt",
    )

    hier_txt = (vivado_out / "hierarchical-utilization.rpt").read_text()
    m_hier = re.search(
        r"^\|\s*decoder\s*\|\s*gemma_decoder_kv260\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|",
        hier_txt,
        flags=re.M,
    )
    require(m_hier is not None, "hierarchical-utilization.rpt missing gemma_decoder_kv260 instance 'decoder'")
    decoder_luts, decoder_ffs = int(m_hier.group(1)), int(m_hier.group(5))
    decoder_ramb36, decoder_ramb18, decoder_uram, decoder_dsp = (
        int(m_hier.group(6)),
        int(m_hier.group(7)),
        int(m_hier.group(8)),
        int(m_hier.group(9)),
    )
    require(decoder_luts > 0 and decoder_ffs > 0, "gemma_decoder_kv260 utilization is empty")

    util_txt = (vivado_out / "utilization.rpt").read_text()
    m_top_lut = re.search(r"^\|\s*CLB LUTs\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)\s*\|", util_txt, flags=re.M)
    m_top_ff = re.search(r"^\|\s*CLB Registers\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)\s*\|", util_txt, flags=re.M)
    require(m_top_lut is not None and m_top_ff is not None, "utilization.rpt missing CLB LUT/Register summary")
    require(
        int(m_top_lut.group(1)) <= int(m_top_lut.group(2)) and int(m_top_ff.group(1)) <= int(m_top_ff.group(2)),
        "top-level CLB utilization exceeds XCK26 capacity",
    )

    return {
        "wrapper_sha256": sha256_file(wrapper),
        "verified_bd_ports": EXPECTED_WRAPPER_PORTS,
        "csr_aperture": {"base": f"0x{CSR_BASE:08x}", "bytes": CSR_BYTES, "compatible": compatible},
        "pl0_clock": {"dt_cell": PL0_CLK_ID, "name": "pl0_ref", "period_ns": pl0_period_ns, "bd_hz": observed_bd_clocks["/ps/pl_clk0"]},
        "decoder_clock": {
            "name": dec_clk_name,
            "period_ns": dec_period_ns,
            "frequency_mhz": round(1000.0 / dec_period_ns, 6),
            "bd_hz": observed_bd_clocks["/csr"],
        },
        "reset": {"port": "decoder_resetn", "driver": "/rst/peripheral_aresetn", "polarity": "ACTIVE_LOW"},
        "hp_ports": [
            {
                "lane": lane,
                "ps_port": f"S_AXI_HP{lane}_FPD",
                "data_width_bits": 128,
                "ddr_low_base": "0x00000000",
                "ddr_low_bytes": f"0x{DDR_LOW_BYTES:08x}",
                "bd_hz": observed_bd_clocks[f"/hp{lane}"],
            }
            for lane in range(4)
        ],
        "afi_128bit_config": [[port, width] for port, width in EXPECTED_AFI_PAIRS],
        "routing": {
            "logical_nets": logical_nets,
            "routable_nets": routable_nets,
            "fully_routed_nets": fully_routed,
            "routing_errors": route_errors,
        },
        "timing": {
            "wns_ns": wns,
            "tns_ns": tns,
            "tns_failing_endpoints": tns_fail,
            "tns_total_endpoints": tns_total,
            "whs_ns": whs,
            "ths_ns": ths,
            "ths_failing_endpoints": ths_fail,
            "ths_total_endpoints": ths_total,
            "wpws_ns": wpws,
            "tpws_ns": tpws,
            "tpws_failing_endpoints": tpws_fail,
            "tpws_total_endpoints": tpws_total,
            **closed_slacks,
        },
        "decoder_utilization": {
            "total_luts": decoder_luts,
            "ffs": decoder_ffs,
            "ramb36": decoder_ramb36,
            "ramb18": decoder_ramb18,
            "uram": decoder_uram,
            "dsp": decoder_dsp,
        },
        "report_sha256": {name: sha256_file(vivado_out / name) for name in REQUIRED_VIVADO_FILES},
    }
