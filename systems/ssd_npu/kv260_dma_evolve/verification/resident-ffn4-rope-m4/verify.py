"""Recompute the public R18 resource and panel summaries and check shared artifact identities."""
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = "cddbf3d8994523d876bcf92058f8ebfe21b98a84"
ARCHIVE = "824a866efe8cecdf4fd559e930e0e135320a32f41e5a642b49557b9da05b9e3f"
GEOMETRY = "1104d75e7e280566fa5beb4e93bcba52399a430ed9ba720daf8ff6149abf7aa8"


def read(path):
    return json.loads((ROOT / path).read_bytes())


def digest(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def maps():
    comparison = read("attention/area-comparison.json")["yosys_full_top_comparison"]
    variants = {
        "baseline": "baseline_45165b3_4lane_mux",
        "m4": "candidate_M4_4lane_counter",
        "s2-mux": "candidate_S2_Mux_2lane_mux",
        "s2-counter": "candidate_S2_Counter_2lane_counter",
    }
    counts = {}
    for name, key in variants.items():
        directory = Path("mapping") / name
        path = directory / "mapped.json"
        summary = read(directory / "resource.json")
        require(digest(path) == comparison[key]["mapped_json_sha256"], name + " map identity")
        cells = read(path)["design"]["num_cells_by_type"]
        counts[name] = sum(cells.get("LUT" + str(i), 0) for i in range(1, 7))
        require(counts[name] == summary["raw_lut1_6"] == comparison[key]["hierarchy"]["top"]["lut"], name + " LUT count")
        for resource, cell in (("dsp", "DSP48E2"), ("block_ram18", "RAMB18E2"), ("block_ram36", "RAMB36E2")):
            require(summary[resource] == cells[cell], name + " " + resource)
    require(counts["baseline"] - counts["m4"] == 24860, "M4 LUT reduction")
    return counts


def panels():
    receipt = read("attention/peer-oracle-check.json")
    words = 0
    ordered_names = {}
    for entry in receipt["scores"]:
        panel, mode = entry["panel"], entry["mode"]
        path = Path("attention") / f"{panel}-mode{mode}.csv"
        require(digest(path) == entry["csv_sha256"], "panel digest")
        with (ROOT / path).open() as data:
            rows = list(csv.reader(data))
        names = [row[0] for row in rows]
        require(len(set(names)) == len(names) == entry["names_in_order"], "case count or duplicate")
        require(names == ordered_names.setdefault(panel, names), "case order changed under stalls")
        require(all(int(row[4]) == 1024 for row in rows), "output count")
        total = sum(int(row[4]) for row in rows)
        require(total == entry["completed_compared_words"], "word count")
        words += total
        if panel == "r7-all" and mode == 0:
            for row in rows:
                keys = int(row[1])
                expected = 2762 if keys == 1 else 2157 + 609 * keys
                require(int(row[5]) == expected, "unstalled cycle count at " + row[0])
    require(words == 2359296, "M4 panel coverage")
    return words


def system_trace():
    receipt = read("system/receipt.json")
    require(receipt["result"] == "PASS" and receipt["comparison"]["whole_request_cycle_delta"] == 0, "M4 system result")
    scored = receipt["runs"]["m4"]
    for name in ("full.csv", "full.code", "full.err", "system-revision"):
        require(digest("system/raw/" + name) == scored["sha256"][name], "M4 run artifact " + name)
    require((ROOT / "system/raw/full.csv").read_bytes() == (ROOT.parent / "resident-ffn4-rope/replay/full.csv").read_bytes(), "M4 event stream differs")
    require(scored["a53"]["cases"] == 121 and scored["frozen_score"]["cycles"] == 29590016, "M4 A53 and cycle scope")
    require(receipt["validator_sha256"] == digest("system/validate_m4.py"), "M4 validator identity")
    return scored["frozen_score"]["commands"]


def release():
    freeze = read("freeze/preflight.json")
    queue = read("freeze/queue-cutoff.json")
    inputs = read("staging/arena-staging-r18-img02-public.json")
    binding = read("binding/r18-binding.json")
    package = read("binding/r18-package.json")
    profile = read("binding/profile.json")
    require(freeze["source_commit"] == inputs["physical_source_commit"] == SOURCE, "physical source")
    require(freeze["m4_hardware_commit"] == inputs["hardware_source_commit"] == profile["hardware"]["source_commit"], "RTL source")
    require(ARCHIVE == freeze["repeated_archive_sha256"] == queue["archive_sha256"] == inputs["physical_source_archive_sha256"] == binding["archive_sha256"], "frozen archive")
    require(GEOMETRY == inputs["geometry_sha256"] == binding["geometry_sha256"] == package["geometry_sha256"], "v3 geometry")
    require(inputs["profile_sha256"] == digest("binding/profile.json") and inputs["package_version"] == package["package_version"] == 3, "v3 profile")
    require(inputs["total_payload_bytes"] == sum(row["bytes"] for row in inputs["inputs"]) == 289212928, "staging")
    require(inputs["offline_verification"]["shard_receipt_sha256"] == digest("staging/verified-shards.json"), "shard receipt")
    require(not read("binding/release-allowlist.json")["releases"] and package["releases"] == binding["committed_releases"] == binding["fixture_programming_images"] == 0, "release cutoff")
    require(len(freeze["matches_replay_inputs"]) == 4 and freeze["staged_rtl_include_memory_files"] == 78, "replay input count")
    require(freeze["independent_replay_source_proof_sha256"] == digest("system/source-proof.json"), "source proof")
    return GEOMETRY


if __name__ == "__main__":
    print("Full-top raw LUT1–6", maps())
    print("M4 FP32 comparisons", panels())
    print("M4 integrated retirements", system_trace())
    print("V3 source, geometry, staging and empty allowlist verified", release())
