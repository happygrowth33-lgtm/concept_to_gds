# Out-of-Context (OOC) Vivado Synthesis + Place/Route + 125/150/175/200 MHz STA Script
# Target part: xck26-sfvc784-2LV-c (Kria KV260)
# Usage:
#   vivado -mode batch -source ooc_timing.tcl -tclargs prefill_ws_timing ../ooc_rtl MAX_BATCH=8 TOK_LANES=1
#   vivado -mode batch -source ooc_timing.tcl -tclargs prefill_ws_timing ../ooc_rtl MAX_BATCH=8 TOK_LANES=4

if {[llength $argv] < 2} {
    error "usage: ooc_timing.tcl <top> <rtl_dir> ?NAME=VALUE ...?"
}
set top     [lindex $argv 0]
set rtl_dir [lindex $argv 1]
set options {}
for {set idx 2} {$idx < [llength $argv]} {incr idx} {
    set g [lindex $argv $idx]
    if {![regexp {^[A-Za-z_][A-Za-z_0-9]*=[0-9]+$} $g]} {
        error "invalid integer generic: $g"
    }
    lappend options -generic $g
}

set_param general.maxThreads 2
set part xck26-sfvc784-2LV-c
create_project -in_memory -part $part

set fs [lsort [glob -nocomplain $rtl_dir/*.v]]
if {![llength $fs]} {
    error "no Verilog sources found in $rtl_dir"
}
foreach f $fs {
    read_verilog $f
}

proc apply_clock {period} {
    create_clock -name core_clk -period $period [get_ports clk]
}

set fp [open boundary.xdc w]
puts $fp {create_clock -name core_clk -period 8.000 [get_ports clk]}
puts $fp {set_property HD.CLK_SRC BUFGCE_X0Y76 [get_ports clk]}
close $fp
read_xdc boundary.xdc

synth_design -mode out_of_context -top $top -part $part {*}$options
opt_design
place_design
phys_opt_design
write_checkpoint placed-125.dcp
report_timing_summary -file placed.rpt

route_design -directive Default
write_checkpoint routed-125.dcp
report_route_status -file route.rpt
report_drc -file drc.rpt
report_utilization -file utilization.rpt
report_utilization -hierarchical -file hierarchy.rpt

if {[string match "*_timing" $top]} {
    report_utilization -cells [get_cells dut] -file kernel-utilization.rpt
}
check_timing -verbose -file coverage.rpt
report_timing_summary -report_unconstrained -file timing-125.rpt

set table [open sweep.tsv w]
puts $table [join {period_ns MHz WNS_ns WHS_ns R2R_setup_ns R2R_hold_ns} "\t"]
foreach period {8.000 6.667 5.714 5.000} {
    apply_clock $period
    update_timing
    set a [get_timing_paths -delay_type max -max_paths 1]
    set b [get_timing_paths -delay_type min -max_paths 1]
    set q [all_registers -output_pins]
    set d [all_registers -data_pins]
    set c [get_timing_paths -delay_type max -from $q -to $d -max_paths 1]
    set h [get_timing_paths -delay_type min -from $q -to $d -max_paths 1]
    puts $table [join [list $period [expr {1000.0/$period}] [get_property SLACK $a] [get_property SLACK $b] [get_property SLACK $c] [get_property SLACK $h]] "\t"]
    flush $table
    set tag [string map {. _} $period]
    report_timing_summary -report_unconstrained -file timing-$tag.rpt
}
close $table
puts "FINISHED_OOC $top"
