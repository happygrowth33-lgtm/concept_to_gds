# Vivado 2022.2. Re-time fixed routes at several physical MMCM output divisors.
# Write a separate checkpoint/bit only for one timing-clean requested divisor.
if {[llength $argv] != 2} {error "usage: clock_sweep.tcl original-routed.dcp requested-image-divider"}
lassign $argv input_dcp image_divider
set_param general.maxThreads 2
open_checkpoint $input_dcp
set mm [get_cells -hier -filter {REF_NAME =~ MMCME*}]
if {[llength $mm] != 1} {error "expected one physical MMCM"}
set pin [get_pins $mm/CLKOUT0]
set orig_div [get_property CLKOUT0_DIVIDE_F $mm]
set mult [get_property CLKFBOUT_MULT_F $mm]
set input_div [get_property DIVCLK_DIVIDE $mm]
set base_clk [get_clocks -of_objects $pin]
if {[llength $base_clk] != 1 || abs($orig_div-6.0) > 0.00001} {error "unexpected original baseline"}
set orig_period [get_property PERIOD $base_clk]
set fp [open sweep.tsv w]
puts $fp [join {divider mmcm_ratio period_ns WNS_ns WHS_ns WPWS_ns pass_setup_hold_pulse setup_from setup_to hold_from hold_to} "\t"]
set scan {8.000 7.000 6.500 6.250 6.000 5.750 5.625 5.500 5.250 5.000}
set passing {}
foreach d $scan {
    set tag [string map {. _} $d]
    set_property CLKOUT0_DIVIDE_F $d $mm
    update_timing
    set clk [get_clocks -of_objects $pin]
    set period [get_property PERIOD $clk]
    if {abs($period - $orig_period * $d / $orig_div) > 0.002} {
        error "generated clock mismatch for CLKOUT0_DIVIDE_F=$d"
    }
    set mx [get_timing_paths -delay_type max -max_paths 1]
    set mn [get_timing_paths -delay_type min -max_paths 1]
    if {[llength $mx] != 1 || [llength $mn] != 1} {error "missing constrained path"}
    set su [get_property SLACK $mx]
    set ho [get_property SLACK $mn]
    set timing [report_timing_summary -return_string]
    # Use the all-domain WNS/TNS/WHS/THS/WPWS summary's ninth numeric field.
    set wp {}
    foreach line [split $timing "\n"] {
        if {[regexp {^\s*[-0-9]+\.[0-9]+\s+[-0-9]+\.[0-9]+\s+[0-9]+\s+[0-9]+\s+[-0-9]+\.[0-9]+\s+[-0-9]+\.[0-9]+\s+[0-9]+\s+[0-9]+\s+([-0-9]+\.[0-9]+)\s+} $line _ wp]} {break}
    }
    if {$wp eq {}} {error "could not identify WPWS at divider $d"}
    set out [open timing-$tag.rpt w]; puts $out $timing; close $out
    set ok [expr {$su >= 0 && $ho >= 0 && $wp >= 0}]
    puts $fp [join [list $d [expr {double($mult)/$input_div/$d}] $period $su $ho $wp $ok [get_property STARTPOINT_PIN $mx] [get_property ENDPOINT_PIN $mx] [get_property STARTPOINT_PIN $mn] [get_property ENDPOINT_PIN $mn]] "\t"]
    flush $fp
    if {$ok} {lappend passing $d}
}
close $fp
set chosen {}
foreach d $passing {if {abs($d-$image_divider) < 0.000001} {set chosen $d}}
# Prefer the requested candidate, otherwise package the fastest passing
# lower-frequency alternative. The original baseline already has a package.
if {$chosen eq {}} {
    foreach d [lsort -real $passing] {
        if {$d > $image_divider} {set chosen $d; break}
    }
    if {$chosen ne {} && abs($chosen-$orig_div) < 0.00001} {set chosen {}}
}
if {$chosen ne {}} {
    set_property CLKOUT0_DIVIDE_F $chosen $mm
    update_timing
    set st [get_timing_paths -delay_type max -max_paths 1]
    set ht [get_timing_paths -delay_type min -max_paths 1]
    if {[get_property SLACK $st] < 0 || [get_property SLACK $ht] < 0} {error "timing did not repeat"}
    report_clocks -file clocks.rpt
    report_route_status -file route.rpt
    report_drc -file drc.rpt
    set drc [get_drc_violations -quiet -filter {SEVERITY == "Error" || SEVERITY == "Critical Warning"}]
    if {[llength $drc] != 0} {error "DRC errors or critical warnings present"}
    if {![regexp {nets with routing errors[^:]*:\s*0\s*:} [report_route_status -return_string]]} {error "routing errors"}
    write_checkpoint selected.dcp
    write_bitstream selected.bit
    puts "GENERATED_IMAGE divider=$chosen"
} else {
    puts "SWEEP_ONLY requested divider did not pass; baseline alone remains or all candidates failed"
}
