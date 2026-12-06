# Change the physical MMCM output frequency on an already routed design.
# Run in a fresh output directory. The normal 200 MHz build retains its own evidence.
if {[llength $argv] != 2} {error "usage: clock_eco.tcl routed.dcp MMCM-output-divisor"}
lassign $argv dcp divider
if {![string is double -strict $divider] || $divider < 1.0 || $divider > 128.0} {error "invalid clock divisor"}
open_checkpoint $dcp
set mmcm [get_cells -hier -filter {REF_NAME =~ MMCME*}]
if {[llength $mmcm] != 1} {error "expected exactly one fabric MMCM"}
set output_pin [get_pins $mmcm/CLKOUT0]
set clk [get_clocks -of_objects $output_pin]
if {[llength $clk] != 1} {error "missing fabric clock"}
set old_div [get_property CLKOUT0_DIVIDE_F $mmcm]
set old_period [get_property PERIOD $clk]
if {abs(8.0*$divider-round(8.0*$divider)) > 0.000001 || abs($divider-$old_div) < 0.000001} {
    error "expected a different CLKOUT0_DIVIDE_F using an eighth increment"
}
set_property CLKOUT0_DIVIDE_F $divider $mmcm
update_timing
set new_period [get_property PERIOD [get_clocks -of_objects $output_pin]]
set expected [expr {$old_period*$divider/$old_div}]
if {abs($expected-$new_period) > 0.015} {error "hardware divisor or propagated clock did not update ($new_period vs $expected)"}
set mult [get_property CLKFBOUT_MULT_F $mmcm]
set divclk [get_property DIVCLK_DIVIDE $mmcm]
set ratio [expr {double($mult)/$divclk/$divider}]
puts "PHYSICAL_MMCM fabric/reference=$ratio (mult=$mult divclk=$divclk out_div=$divider; was $old_div). Clock periods $old_period ns -> $new_period ns."
report_clocks -file clocks.rpt
report_route_status -file route.rpt
report_timing_summary -file timing.rpt
report_utilization -file utilization.rpt
report_drc -file drc.rpt
foreach delay_type {max min} {
    set path [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {[llength $path] != 1 || [get_property SLACK $path] < 0} {error "physical $delay_type timing failure"}
    puts "CLOSED $delay_type slack: [get_property SLACK $path]"
}
if {![regexp {nets with routing errors[^:]*:\s*0\s*:} [report_route_status -return_string]]} {error "routing errors"}
write_checkpoint eco-routed.dcp
write_bitstream image.bit
