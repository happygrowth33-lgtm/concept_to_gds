# Route a standalone synchronous RTL block, then re-time the same routed fabric.
# No PS, DMA, data source/sink, clock tree from the board, or bitstream is included.
if {[llength $argv] < 2 || [llength $argv] > 3} {error "usage: ooc_timing.tcl top immutable-rtl-directory ?NAME=integer?"}
lassign $argv top rtl parameter
set options {}
if {$parameter ne {}} {
    if {![regexp {^[A-Za-z_][A-Za-z_0-9]*=[0-9]+$} $parameter]} {error "invalid integer parameter"}
    set options [list -generic $parameter]
}
set_param general.maxThreads 2
set part xck26-sfvc784-2LV-c
create_project -in_memory -part $part
set fs [concat [glob -nocomplain $rtl/*.v] [glob -nocomplain $rtl/*.sv]]
if {![llength $fs]} {error "no candidate RTL"}
foreach f $fs {
    if {[file extension $f] eq ".sv"} {read_verilog -sv $f} else {read_verilog $f}
}
proc constraints {period} {
    return [string map [list PERIOD_NS $period] {
        create_clock -name core_clk -period PERIOD_NS [get_ports clk]
        set_input_delay -clock [get_clocks core_clk] -min 0.000 [get_ports -filter {DIRECTION == IN && NAME != clk}]
        set_input_delay -clock [get_clocks core_clk] -max 0.500 [get_ports -filter {DIRECTION == IN && NAME != clk}]
        set_output_delay -clock [get_clocks core_clk] -min 0.000 [get_ports -filter {DIRECTION == OUT}]
        set_output_delay -clock [get_clocks core_clk] -max 0.500 [get_ports -filter {DIRECTION == OUT}]
    }]
}
set fp [open boundary.xdc w]; puts $fp [constraints 5.000]; puts $fp {set_property HD.CLK_SRC BUFGCE_X0Y76 [get_ports clk]}; close $fp
read_xdc boundary.xdc
synth_design -mode out_of_context -top $top -part $part {*}$options
opt_design
place_design
phys_opt_design
write_checkpoint placed-200.dcp
report_timing_summary -file placed.rpt
route_design -directive Quick
write_checkpoint routed-200.dcp
report_route_status -file route.rpt
report_drc -file drc.rpt
report_utilization -file utilization.rpt
report_utilization -hierarchical -file hierarchy.rpt
set wrapped [expr {[string match "*_timing" $top]}]
if {$wrapped} {report_utilization -cells [get_cells dut] -file kernel-utilization.rpt}
check_timing -verbose -file coverage.rpt
report_timing_summary -report_unconstrained -file timing-200.rpt
set table [open sweep.tsv w]
puts $table [join {period_ns MHz WNS_ns WHS_ns R2R_setup_ns R2R_hold_ns R2R_start R2R_end} "\t"]
set inner_table [open kernel-sweep.tsv w]
puts $inner_table [join {period_ns setup_ns hold_ns setup_start setup_end hold_start hold_end} "\t"]
foreach period {6.667 5.000 4.688 4.000} {
    eval [constraints $period]
    update_timing
    set a [get_timing_paths -delay_type max -max_paths 1]
    set b [get_timing_paths -delay_type min -max_paths 1]
    set q [all_registers -output_pins]
    set d [all_registers -data_pins]
    set c [get_timing_paths -delay_type max -from $q -to $d -max_paths 1]
    set h [get_timing_paths -delay_type min -from $q -to $d -max_paths 1]
    foreach p [list $a $b $c $h] {if {[llength $p] != 1} {error "missing timing endpoints"}}
    puts $table [join [list $period [expr {1000.0/$period}] [get_property SLACK $a] [get_property SLACK $b] [get_property SLACK $c] [get_property SLACK $h] [get_property STARTPOINT_PIN $c] [get_property ENDPOINT_PIN $c]] "\t"]
    flush $table
    if {$wrapped} {
        set dq [filter $q {NAME =~ dut/*}]
        set dd [filter $d {NAME =~ dut/*}]
        set ks [get_timing_paths -from $dq -to $dd -delay_type max -max_paths 1]
        set kh [get_timing_paths -from $dq -to $dd -delay_type min -max_paths 1]
        if {[llength $ks] != 1 || [llength $kh] != 1} {error "missing DUT internal timing paths"}
        puts $inner_table [join [list $period [get_property SLACK $ks] [get_property SLACK $kh] [get_property STARTPOINT_PIN $ks] [get_property ENDPOINT_PIN $ks] [get_property STARTPOINT_PIN $kh] [get_property ENDPOINT_PIN $kh]] "\t"]
        flush $inner_table
    }
    set tag [string map {. _} $period]
    report_timing_summary -report_unconstrained -file timing-$tag.rpt
    report_timing -delay_type max -from $q -to $d -max_paths 3 -file internal-$tag.rpt
}
close $table
close $inner_table
puts "FINISHED_OOC $top"
