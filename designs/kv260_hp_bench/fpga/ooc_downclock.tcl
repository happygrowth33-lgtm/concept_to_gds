# Read an existing routed OOC checkpoint. Keep the data routes and placement fixed.
if {[llength $argv] != 1} {error "expected routed checkpoint"}
set_param general.maxThreads 2
open_checkpoint [lindex $argv 0]
set table [open slow-clocks.tsv w]
puts $table [join {MHz setup_ns hold_ns kernel_setup_ns kernel_hold_ns kernel_source kernel_destination kernel_hold_source kernel_hold_destination} "\t"]
set dq [filter [all_registers -output_pins] {NAME =~ dut/*}]
set dd [filter [all_registers -data_pins] {NAME =~ dut/*}]
foreach period {20.000 13.333 10.000 8.000} {
    create_clock -name core_clk -period $period [get_ports clk]
    set input [get_ports -filter {DIRECTION == IN && NAME != clk}]
    set output [get_ports -filter {DIRECTION == OUT}]
    foreach pair {{-min 0.000} {-max 0.500}} {
        set_input_delay -clock [get_clocks core_clk] {*}$pair $input
        set_output_delay -clock [get_clocks core_clk] {*}$pair $output
    }
    update_timing
    set s [get_timing_paths -max_paths 1 -delay_type max]
    set h [get_timing_paths -max_paths 1 -delay_type min]
    set ds [get_timing_paths -max_paths 1 -delay_type max -from $dq -to $dd]
    set dh [get_timing_paths -max_paths 1 -delay_type min -from $dq -to $dd]
    foreach path [list $s $h $ds $dh] {if {[llength $path] != 1} {error "missing path"}}
    puts $table [join [list [expr {1000.0/$period}] [get_property SLACK $s] [get_property SLACK $h] [get_property SLACK $ds] [get_property SLACK $dh] [get_property STARTPOINT_PIN $ds] [get_property ENDPOINT_PIN $ds] [get_property STARTPOINT_PIN $dh] [get_property ENDPOINT_PIN $dh]] "\t"]
    flush $table
}
close $table
