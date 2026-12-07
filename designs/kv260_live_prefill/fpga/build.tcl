# Vivado 2022.2. Run in the directory that will receive image.bit and the reports.
if {[llength $argv] < 2 || [llength $argv] > 4} {
    error "usage: build.tcl kv260-board-repo fresh-project-dir ?prefill-rtl-dir? ?khh1-rtl-dir?"
}
lassign $argv board_repo out prefill_dir head_dir
set here [file dirname [file normalize [info script]]]
if {$prefill_dir eq ""} {set prefill_dir [file join $here .. rtl]}
if {$head_dir eq ""} {
    # Deployment may stage the immutable KHH1 and new PFL1 in a single directory.
    if {[file isfile [file join $prefill_dir kv260_hp_bench.v]]} {
        set head_dir $prefill_dir
    } else {
        set head_dir [file join $here .. .. kv260_hp_head rtl]
    }
}
if {![file isdirectory $board_repo] || [file exists $out]} {error "expected board repo and fresh project path"}
set rtl [glob [file join $prefill_dir *.v]]
if {[file normalize $head_dir] ne [file normalize $prefill_dir]} {
    foreach file [glob [file join $head_dir *.v]] {
        if {[file exists [file join $prefill_dir [file tail $file]]]} {
            error "duplicate RTL basename [file tail $file]; pass the combined RTL directory alone"
        }
        lappend rtl $file
    }
}
set_param board.repoPaths [list [file normalize $board_repo]]
set part xck26-sfvc784-2LV-c
set board [get_board_parts -quiet xilinx.com:kv260_som:part0:* -latest_file_version]
if {[llength $board] != 1 || [get_property PART_NAME $board] ne $part} {error "KV260 SOM definition missing"}
set_param general.maxThreads 2
create_project hp_bench [file normalize $out] -part $part
set_property board_part $board [current_project]
add_files $rtl
update_compile_order -fileset sources_1
create_bd_design hp_bench
create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.4 ps
apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {apply_board_preset "1"} [get_bd_cells ps]
set_property -dict {
    CONFIG.PSU__USE__M_AXI_GP0 1 CONFIG.PSU__USE__M_AXI_GP1 0 CONFIG.PSU__USE__M_AXI_GP2 0
    CONFIG.PSU__USE__S_AXI_GP2 1 CONFIG.PSU__SAXIGP2__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP3 1 CONFIG.PSU__SAXIGP3__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP4 1 CONFIG.PSU__SAXIGP4__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP5 1 CONFIG.PSU__SAXIGP5__DATA_WIDTH 128
    CONFIG.PSU__FPGA_PL0_ENABLE 1 CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ 100
} [get_bd_cells ps]
create_bd_cell -type module -reference kv260_hp_bench probe
# B4-1/B4-2: four independent single-token decode engines. An absent or ignored
# DECODE_ONLY parameter must stop the build rather than yield 8-token engines.
set bodies {body0 body1 body2 body3}
proc require_param {cell name expected} {
    set actual [get_property CONFIG.$name [get_bd_cells $cell]]
    if {$actual ne $expected} {error "$cell CONFIG.$name '$actual', expected $expected"}
    puts "PARAMETER $cell $name $actual"
}
foreach body $bodies {
    create_bd_cell -type module -reference kv260_live_prefill $body
    set_property CONFIG.DECODE_ONLY 1 [get_bd_cells $body]
    require_param $body DECODE_ONLY 1
}
# P5-1: a separate full B1-8 engine with its results requested in UltraRAM.
create_bd_cell -type module -reference kv260_live_prefill prefill
set_property -dict {CONFIG.DECODE_ONLY 0 CONFIG.RESULTS_IN_URAM 1} [get_bd_cells prefill]
require_param prefill DECODE_ONLY 0
require_param prefill RESULTS_IN_URAM 1
set engines [concat $bodies prefill]
proc interface {cell name} {
    foreach pin [get_bd_intf_pins -of_objects [get_bd_cells $cell]] {
        if {[string equal -nocase [file tail $pin] $name]} {return $pin}
    }
    error "$cell has no inferred $name"
}
create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 control
set_property -dict {CONFIG.NUM_SI 1 CONFIG.NUM_MI 6 CONFIG.NUM_CLKS 2} [get_bd_cells control]
connect_bd_intf_net [get_bd_intf_pins ps/M_AXI_HPM0_FPD] [get_bd_intf_pins control/S00_AXI]
foreach cell [concat probe $engines] port {M00_AXI M01_AXI M02_AXI M03_AXI M04_AXI M05_AXI} {
    connect_bd_intf_net [get_bd_intf_pins control/$port] [interface $cell S_AXI]
}
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:6.0 fabric_clock
set ps_hz [get_property CONFIG.FREQ_HZ [get_bd_pins ps/pl_clk0]]
set ps_mhz [expr {$ps_hz / 1000000.0}]
set_property -dict [list CONFIG.PRIM_IN_FREQ $ps_mhz CONFIG.PRIMITIVE MMCM CONFIG.USE_RESET false \
    CONFIG.CLKOUT1_REQUESTED_OUT_FREQ [expr {2*$ps_mhz}] \
    CONFIG.CLKOUT2_USED true CONFIG.CLKOUT2_REQUESTED_OUT_FREQ [expr {1.25*$ps_mhz}]] [get_bd_cells fabric_clock]
connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins fabric_clock/clk_in1]
set head_clk [get_bd_pins fabric_clock/clk_out1]
set prefill_clk [get_bd_pins fabric_clock/clk_out2]
foreach {rst clock} [list rst $head_clk rst_prefill $prefill_clk] {
    create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 $rst
    set_property CONFIG.C_EXT_RESET_HIGH 0 [get_bd_cells $rst]
    connect_bd_net $clock [get_bd_pins $rst/slowest_sync_clk]
    connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins $rst/ext_reset_in]
    connect_bd_net [get_bd_pins fabric_clock/locked] [get_bd_pins $rst/dcm_locked]
}
connect_bd_net $head_clk [get_bd_pins ps/maxihpm0_fpd_aclk] [get_bd_pins control/aclk] [get_bd_pins probe/clk]
connect_bd_net $prefill_clk [get_bd_pins control/aclk1]
connect_bd_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins control/aresetn]
connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins probe/resetn]
foreach engine $engines {
    connect_bd_net $prefill_clk [get_bd_pins $engine/clk]
    connect_bd_net [get_bd_pins rst_prefill/peripheral_aresetn] [get_bd_pins $engine/resetn]
}
set control_map {
    probe 0xA0020000 4K
    body0 0xA0100000 512K
    body1 0xA0180000 512K
    body2 0xA0200000 512K
    body3 0xA0280000 512K
    prefill 0xA0300000 512K
}
foreach {cell offset span} $control_map {
    set seg [get_bd_addr_segs -of_objects [interface $cell S_AXI]]
    if {[llength $seg] != 1} {error "missing $cell CSR segment"}
    assign_bd_address -target_address_space [get_bd_addr_spaces ps/Data] -offset $offset -range $span $seg
}
# B4-1: HPi carries head Mi at 200 MHz and body i's reader/writer at 125 MHz;
# each SmartConnect owns arbitration, CDC and response routing.
# P5-2: HP2 also carries the separate prefill engine at 125 MHz on S02.
set dma_masters {}
foreach i {0 1 2 3} {
    create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 dma$i
    set_property -dict [list CONFIG.NUM_SI [expr {$i == 2 ? 3 : 2}] CONFIG.NUM_MI 1 CONFIG.NUM_CLKS 2] [get_bd_cells dma$i]
    connect_bd_intf_net [interface probe M${i}_AXI] [get_bd_intf_pins dma$i/S00_AXI]
    connect_bd_intf_net [interface body$i M_AXI] [get_bd_intf_pins dma$i/S01_AXI]
    connect_bd_intf_net [get_bd_intf_pins dma$i/M00_AXI] [get_bd_intf_pins ps/S_AXI_HP${i}_FPD]
    connect_bd_net $head_clk [get_bd_pins ps/saxihp${i}_fpd_aclk] [get_bd_pins dma$i/aclk]
    connect_bd_net $prefill_clk [get_bd_pins dma$i/aclk1]
    connect_bd_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins dma$i/aresetn]
    lappend dma_masters probe M${i}_AXI $i body$i M_AXI $i
}
connect_bd_intf_net [interface prefill M_AXI] [get_bd_intf_pins dma2/S02_AXI]
lappend dma_masters prefill M_AXI 2
foreach {cell bus i} $dma_masters {
    set gp [expr {$i + 2}]
    assign_bd_address -target_address_space [get_bd_addr_spaces -of_objects [interface $cell $bus]] \
        -offset 0 -range 0x80000000 [get_bd_addr_segs ps/SAXIGP${gp}/HP${i}_DDR_LOW]
}
validate_bd_design

# K4-4: check what propagation and address assignment actually produced.
proc require_hz {pin expected} {
    set actual [get_property CONFIG.FREQ_HZ $pin]
    if {$actual eq "" || abs($actual - $expected) > 0.001 * $expected} {
        error "$pin FREQ_HZ '$actual', expected $expected"
    }
    puts "CLOCK $pin $actual Hz"
}
# Normalize 0x hex (optionally with _ separators) or decimal with an optional
# binary K/M/G suffix. Leading zeroes are never octal; anything else is fatal.
proc bytes {value} {
    set text [string map {_ ""} [string trim $value]]
    if {[regexp {^0[xX]([0-9a-fA-F]+)$} $text -> digits]} {
        scan $digits %llx n
        return $n
    }
    if {[regexp {^([0-9]+)([KMGkmg]?)$} $text -> digits unit]} {
        scan $digits %lld n
        return [expr {$n << [dict get {"" 0 K 10 M 20 G 30} [string toupper $unit]]}]
    }
    error "unrecognized address value '$value'"
}
set head_hz [expr {2.0 * $ps_hz}]
set body_hz [expr {1.25 * $ps_hz}]
foreach {cell bus i} $dma_masters {
    set master [interface $cell $bus]
    require_hz $master [expr {$cell eq "probe" ? $head_hz : $body_hz}]
    require_hz [get_bd_intf_pins ps/S_AXI_HP${i}_FPD] $head_hz
    # B4-1: the low DDR window must be the only aperture this master can reach.
    set mapped [get_bd_addr_segs -of_objects [get_bd_addr_spaces -of_objects $master]]
    if {[llength $mapped] != 1 || ![string match SEG_*HP${i}_DDR_LOW [file tail $mapped]] ||
        [bytes [get_property OFFSET $mapped]] != 0 ||
        [bytes [get_property RANGE $mapped]] != 0x80000000} {
        error "$cell/$bus lacks the 2 GiB HP${i}_DDR_LOW aperture at 0: '$mapped'"
    }
}
foreach body $bodies {require_param $body DECODE_ONLY 1}
require_param prefill DECODE_ONLY 0
require_param prefill RESULTS_IN_URAM 1
# Check each aperture's owner too: swapped worker windows must not pass.
set control_segs [get_bd_addr_segs -of_objects [get_bd_addr_spaces ps/Data]]
if {[llength $control_segs] != [llength $control_map] / 3} {
    error "unexpected control apertures: $control_segs"
}
foreach {cell offset span} $control_map {
    set mapped {}
    foreach seg $control_segs {
        if {[string match SEG_${cell}_* [file tail $seg]]} {lappend mapped $seg}
    }
    if {[llength $mapped] != 1 || [bytes [get_property OFFSET $mapped]] != [bytes $offset] ||
        [bytes [get_property RANGE $mapped]] != [bytes $span]} {
        error "$cell lacks its $span control aperture at $offset: '$mapped' in $control_segs"
    }
    puts "CONTROL $mapped [get_property OFFSET $mapped] [get_property RANGE $mapped]"
}
save_bd_design
set bd [get_files hp_bench.bd]
set_property synth_checkpoint_mode None $bd
generate_target all $bd
add_files [make_wrapper -files $bd -top]
set top hp_bench_wrapper
set_property top $top [current_fileset]
update_compile_order -fileset sources_1
synth_design -top $top -part $part
write_checkpoint synthesized.dcp
# P5-3: bind the memory style to post-synthesis physical primitives in the
# full batch engine. Per-primitive names remain in the archived report.
report_utilization -hierarchical -file synthesized-hierarchy.rpt
set urams [get_cells -quiet -hierarchical -filter {REF_NAME =~ URAM288*}]
set b8_urams {}
set memory_report [open b8-memory.rpt w]
foreach cell $urams {
    set path [get_property NAME $cell]
    puts $memory_report "[get_property REF_NAME $cell] $path"
    if {[string match */prefill/* $path]} { lappend b8_urams $cell }
}
puts $memory_report "B8 URAM count [llength $b8_urams]; full-design URAM count [llength $urams]"
close $memory_report
if {[llength $b8_urams] != 8} {
    error "Expected 8 URAM288 primitives in the four B8 result banks. Found [llength $b8_urams]. Inspect b8-memory.rpt and synthesized-hierarchy.rpt."
}
opt_design
set incremental_loaded 0
if {[info exists ::env(KV260_INCREMENTAL_DCP)]} {
    set reference [file normalize $::env(KV260_INCREMENTAL_DCP)]
    if {[catch {read_checkpoint -incremental $reference} detail]} {
        puts "Incremental reference rejected, continuing with normal placement: $detail"
    } else {
        set incremental_loaded 1
        puts "Incremental reference accepted: $reference"
    }
}
place_design
phys_opt_design
write_checkpoint placed.dcp
report_timing_summary -file placed-timing.rpt
route_design
write_checkpoint routed.dcp
if {$incremental_loaded} {report_incremental_reuse -file incremental-reuse.rpt}
report_route_status -file route.rpt
report_timing_summary -file timing.rpt
report_clock_interaction -file clock-interaction.rpt
report_clocks -file clocks.rpt
report_utilization -file utilization.rpt
report_utilization -hierarchical -file hierarchical-utilization.rpt
report_drc -file drc.rpt
set bad_drc [get_drc_violations -quiet -filter {SEVERITY == "Error" || SEVERITY == "Critical Warning"}]
if {[llength $bad_drc]} {error "Blocking DRC violations: $bad_drc"}
foreach {domain target_ns label} [list clk_out1_hp_bench_fabric_clock_0 [expr {500/$ps_mhz}] head \
                                       clk_out2_hp_bench_fabric_clock_0 [expr {800/$ps_mhz}] prefill] {
    set c [get_clocks -quiet $domain]
    if {[llength $c] != 1 || abs([get_property PERIOD $c] - $target_ns) > 0.02} {
        error "missing or incorrect routed $label clock ($domain expected period $target_ns)"
    }
    foreach delay {max min} {
        set path [get_timing_paths -from $c -to $c -delay_type $delay -max_paths 1]
        if {[llength $path] != 1 || [get_property SLACK $path] < 0} {error "$label timing failure for $delay"}
        puts "CLOSED $label $delay slack [get_property SLACK $path] ns; period [get_property PERIOD $c] ns"
    }
}
foreach delay {max min} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    if {[llength $path] != 1 || [get_property SLACK $path] < 0} {error "Full design timing failure for $delay"}
}
set routes [report_route_status -return_string]
if {![regexp {nets with routing errors[^:]*:\s*0\s*:} $routes] ||
    ![regexp {of routable nets[^:]*:\s*([0-9]+)\s*:} $routes -> total] ||
    ![regexp {of fully routed nets[^:]*:\s*([0-9]+)\s*:} $routes -> complete] ||
    $total == 0 || $complete != $total} {error "Incomplete routing"}
write_bitstream image.bit
