# Offline Tcl execution test. It exercises Tcl control, file I/O, hard-error checks and
# report argument lists. Timing database/IP modeling is outside this harness.
set invocation [list]
set seen {}
proc version {args} {return 2022.2}
proc set_param {key value} {dict set ::seen $key $value}
proc get_param {key} {dict get $::seen $key}
proc get_property {key obj} {
    switch -- $key {PERIOD {return $::period} SLACK {return 0.125} STARTPOINT_PIN {return fixture_q} ENDPOINT_PIN {return fixture_d}}
    error "unexpected property $key"
}
proc get_cells {args} {if {[lsearch -exact $args -hier]>=0} {return {}}; return dut}
proc get_drc_violations {args} {return {}}
proc filter {args} {return checked_pins}
proc get_timing_paths {args} {return checked_path}
proc read_xdc {f} {source $f}
proc create_clock {args} {set ::tested_clock [lindex $args [expr {[lsearch -exact $args -period]+1}]]}
proc report {args} {set p [lindex $args [expr {[lsearch -exact $args -file]+1}]];set f [open $p w];puts $f fixture;close $f}
foreach cmd {report_route_status report_drc report_clocks check_timing report_timing_summary report_utilization report_timing} {
    interp alias {} $cmd {} report
}
foreach cmd {synth_design opt_design place_design phys_opt_design route_design} {
    proc $cmd {args} [string map [list CMD $cmd] {lappend ::invocation CMD; return {}}]
}
foreach cmd {get_ports get_files get_clocks all_outputs all_registers current_project current_fileset} {
    proc $cmd {args} {return fixture_obj}
}
foreach cmd {create_project set_property add_files update_compile_order set_input_delay set_output_delay} {
    proc $cmd {args} {return {}}
}
set f [open vivado.log w]
foreach n {gelu_groups.hex gelu_shapes.hex} {puts $f "INFO: readmemh $n read successfully"}
close $f
set recipe [lindex $argv 0]
source [file join $recipe route.tcl]
if {$::tested_clock ne $period || $::invocation ne {synth_design opt_design place_design phys_opt_design route_design}} {error "incorrect independent implementation sequence"}
