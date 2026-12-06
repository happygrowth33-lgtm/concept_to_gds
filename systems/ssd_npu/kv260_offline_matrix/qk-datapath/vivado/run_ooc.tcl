# Out-of-context synth / opt / place / route of qk_score_unit on the K26 SOM.
#
#   vivado -mode batch -source vivado/run_ooc.tcl -tclargs P 8 DSP 1 CLK_MHZ 200
#
# Scope: the qk_score_unit module alone (QK dot products). No wrapper logic
# is added. Every port is timed against the single clock with ordinary
# input/output delays. No false paths, multicycle paths or clock groups.
#
# Options (key value pairs after -tclargs):
#   P          coordinates per beat            (8)
#   D, H       vector length, heads            (256, 4)
#   DSP        1 = allow DSP48E2, 0 = LUT multipliers (-max_dsp 0)   (1)
#   CLK_MHZ    target clock                    (200)
#   IO_FRAC    input and output max delay as a fraction of the period (0.30)
#   IN_MIN_NS  input min delay                 (0.200)
#   OUT_MIN_NS output min delay                (0.000)
#   UNC_NS     extra clock uncertainty         (0.100)
#   CLK_SRC    BUFGCE site for HD.CLK_SRC, "none" to skip (BUFGCE_X0Y0)
#   PART       device                          (xck26-sfvc784-2LV-c)
#   OUT        output directory                (build/vivado_p<P>_<dsp|nodsp>_<MHz>mhz)
#
# This script has not been run by its author. Exit code 1 means the run
# completed but failed timing or routing; see metrics.json.

set script_dir [file dirname [file normalize [info script]]]
set root       [file dirname $script_dir]

array set opt {
    P 8  D 256  H 4  DSP 1  CLK_MHZ 200  IO_FRAC 0.30
    IN_MIN_NS 0.200  OUT_MIN_NS 0.000  UNC_NS 0.100
    CLK_SRC BUFGCE_X0Y0  PART xck26-sfvc784-2LV-c  OUT ""
}
foreach {key value} $argv {
    set key [string toupper $key]
    if {![info exists opt($key)]} { error "unknown option $key" }
    set opt($key) $value
}

set period [format %.3f [expr {1000.0 / $opt(CLK_MHZ)}]]
set io_max [format %.3f [expr {$period * $opt(IO_FRAC)}]]
set tag    [expr {$opt(DSP) ? "dsp" : "nodsp"}]
if {$opt(OUT) eq ""} {
    set opt(OUT) [file join $root build "vivado_p$opt(P)_${tag}_$opt(CLK_MHZ)mhz"]
}
set out [file normalize $opt(OUT)]
file mkdir $out

# ---------------------------------------------------------------- synthesis
read_verilog -sv [list \
    [file join $root rtl qk_lane.sv] \
    [file join $root rtl qk_head.sv] \
    [file join $root rtl qk_fx2fp32.sv] \
    [file join $root rtl qk_score_unit.sv]]

set synth_args [list -top qk_score_unit -part $opt(PART) -mode out_of_context \
    -generic P=$opt(P) -generic D=$opt(D) -generic H=$opt(H) \
    -verilog_define SYNTHESIS]
if {!$opt(DSP)} { lappend synth_args -max_dsp 0 }
synth_design {*}$synth_args

# -------------------------------------------------------------- constraints
create_clock -name clk -period $period [get_ports clk]
set_clock_uncertainty $opt(UNC_NS) [get_clocks clk]

set clk_src_applied 0
if {$opt(CLK_SRC) ne "none"} {
    if {[catch {set_property HD.CLK_SRC $opt(CLK_SRC) [get_ports clk]} msg]} {
        puts "WARNING: HD.CLK_SRC not applied: $msg"
    } else {
        set clk_src_applied 1
    }
}

set in_ports  [get_ports -filter {DIRECTION == IN && NAME != clk}]
set out_ports [get_ports -filter {DIRECTION == OUT}]
set_input_delay  -clock clk -max $io_max         $in_ports
set_input_delay  -clock clk -min $opt(IN_MIN_NS) $in_ports
set_output_delay -clock clk -max $io_max          $out_ports
set_output_delay -clock clk -min $opt(OUT_MIN_NS) $out_ports

write_xdc -force [file join $out constraints_applied.xdc]
report_utilization -file [file join $out util_synth.rpt]

# ----------------------------------------------------------- implementation
opt_design
place_design
phys_opt_design
route_design

write_checkpoint -force [file join $out post_route.dcp]

# ------------------------------------------------------------------ reports
report_timing_summary -delay_type min_max -max_paths 10 -report_unconstrained \
    -check_timing_verbose -file [file join $out timing_summary.rpt]
check_timing -verbose -file [file join $out check_timing.rpt]
report_exceptions -file [file join $out exceptions.rpt]
report_route_status -file [file join $out route_status.rpt]
report_utilization -file [file join $out util_route.rpt]
report_utilization -hierarchical -file [file join $out util_route_hier.rpt]
report_clock_utilization -file [file join $out clock_util.rpt]
report_methodology -file [file join $out methodology.rpt]
report_power -file [file join $out power.rpt]

# ------------------------------------------------------------------ metrics
proc worst_slack {type} {
    set paths [get_timing_paths -$type -max_paths 1 -nworst 1]
    if {[llength $paths] == 0} { return "null" }
    return [get_property SLACK [lindex $paths 0]]
}
proc count_cells {pattern} {
    return [llength [get_cells -hierarchical -quiet \
        -filter "IS_PRIMITIVE && REF_NAME =~ $pattern"]]
}

set wns [worst_slack setup]
set whs [worst_slack hold]
set bad_nets [llength [get_nets -hierarchical -quiet -top_net_of_hierarchical_group -filter {
    ROUTE_STATUS == UNROUTED || ROUTE_STATUS == PARTIAL ||
    ROUTE_STATUS == CONFLICTS || ROUTE_STATUS == ANTENNAS}]]

set pass [expr {$wns ne "null" && $whs ne "null" && $wns >= 0 && $whs >= 0 && $bad_nets == 0}]

set fh [open [file join $out metrics.json] w]
puts $fh "{"
puts $fh "  \"scope\": \"qk_score_unit OOC, QK dot products only\","
puts $fh "  \"part\": \"$opt(PART)\","
puts $fh "  \"vivado\": \"[version -short]\","
puts $fh "  \"P\": $opt(P), \"D\": $opt(D), \"H\": $opt(H), \"dsp_allowed\": $opt(DSP),"
puts $fh "  \"clk_mhz\": $opt(CLK_MHZ), \"period_ns\": $period,"
puts $fh "  \"io_max_delay_ns\": $io_max, \"in_min_delay_ns\": $opt(IN_MIN_NS),"
puts $fh "  \"out_min_delay_ns\": $opt(OUT_MIN_NS), \"clk_uncertainty_ns\": $opt(UNC_NS),"
puts $fh "  \"hd_clk_src_applied\": $clk_src_applied,"
puts $fh "  \"wns_ns\": $wns, \"whs_ns\": $whs,"
puts $fh "  \"nets_unrouted_partial_conflict\": $bad_nets,"
puts $fh "  \"cells\": {\"lut\": [count_cells LUT*], \"ff\": [count_cells FD*],"
puts $fh "            \"dsp48e2\": [count_cells DSP48E2], \"carry8\": [count_cells CARRY8],"
puts $fh "            \"ram_primitives\": [count_cells RAM*], \"srl\": [count_cells SRL*]},"
puts $fh "  \"pass\": [expr {$pass ? "true" : "false"}]"
puts $fh "}"
close $fh

puts "qk_score_unit OOC: WNS=$wns WHS=$whs bad_nets=$bad_nets pass=$pass -> $out"
if {!$pass} { exit 1 }
exit 0
