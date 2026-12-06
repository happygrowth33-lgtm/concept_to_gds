# One post-route hold-fix trial at 125 MHz, with the original OOC IO budgets.
# Reopen the saved route; do not re-place or re-run global routing.
if {[llength $argv] != 1} {error "expected routed checkpoint"}
set_param general.maxThreads 2
open_checkpoint [lindex $argv 0]
create_clock -name core_clk -period 8.000 [get_ports clk]
set input [get_ports -filter {DIRECTION == IN && NAME != clk}]
set output [get_ports -filter {DIRECTION == OUT}]
foreach pair {{-min 0.000} {-max 0.500}} {
    set_input_delay -clock [get_clocks core_clk] {*}$pair $input
    set_output_delay -clock [get_clocks core_clk] {*}$pair $output
}
proc report_evidence {tag} {
    update_timing
    set q [filter [all_registers -output_pins] {NAME =~ dut/*}]
    set d [filter [all_registers -data_pins] {NAME =~ dut/*}]
    set f [open timing-$tag.tsv w]
    puts $f [join {scope type slack_ns source destination} "\t"]
    foreach scope {global internal} {
        set endpoints {}
        if {$scope eq "internal"} {set endpoints [list -from $q -to $d]}
        foreach type {max min} {
            set path [get_timing_paths -max_paths 1 -delay_type $type {*}$endpoints]
            if {[llength $path] != 1} {error "missing $scope $type path"}
            puts $f [join [list $scope $type [get_property SLACK $path] [get_property STARTPOINT_PIN $path] [get_property ENDPOINT_PIN $path]] "\t"]
        }
    }
    close $f
    report_timing_summary -report_unconstrained -file timing-$tag.rpt
    report_route_status -file route-$tag.rpt
}
report_evidence before
phys_opt_design -hold_fix
write_checkpoint hold-trial.dcp
report_evidence after
report_drc -file drc.rpt
