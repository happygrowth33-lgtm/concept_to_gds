# Independent OOC placement at each period; pinned inputs prepared by experiment.py.
if {[llength $argv]!=2} {error "usage: recipe_dir period_ns"}
lassign $argv root period
set root [file normalize $root]
if {$period ni {8.000 6.000 5.000} || [version -short] ne "2022.2"} {error "unsupported clock or tool"}
set part xck26-sfvc784-2LV-c
foreach key {general.maxThreads synth.maxThreads} {
    set_param $key 1
    if {[get_param $key]!=1} {error "failed to set $key"}
}
foreach key {place.maxThreads route.maxThreads} {
    if {[catch {set_param $key 1} why]} {puts "THREAD_OPTION $key $why"}
}
create_project -in_memory -part $part
set_property target_language Verilog [current_project]
set stage [file join $root stage]
set files [lsort [concat [glob $stage/rtl/*.v] [glob $stage/rtl/*.sv]]]
# PS wrapper is not required by the head. The complete frozen source deck is loaded.
add_files -norecurse $files
add_files -norecurse [file join $root head_ooc.sv]
set_property include_dirs [list $stage/include] [current_fileset]
set_property verilog_define {GQA_FOLDED_EXP GQA_OUTPUT_LOOKAHEAD} [current_fileset]
foreach name {deck.hex gelu_groups.hex gelu_shapes.hex} {
    set src [file join $stage memory $name]
    file copy $src [pwd]
    add_files -norecurse $src
    set_property file_type {Memory Initialization Files} [get_files $src]
}
read_xdc [file join $root boundary-$period.xdc]
set_property top head_ooc [current_fileset]
update_compile_order -fileset sources_1
synth_design -mode out_of_context -top head_ooc -part $part
set clk [get_clocks -quiet core_clk]
if {[llength $clk]!=1 || abs([get_property PERIOD $clk]-double($period))>0.0001} {error "wrong constrained period"}
if {[llength [get_cells -quiet -hier -filter {IS_BLACKBOX == 1}]]} {error "black boxes in head"}
set f [open vivado.log]; set synthlog [read $f]; close $f
if {[regexp -line {^(WARNING|CRITICAL WARNING|ERROR).*([Rr]eadmem|[Cc]ould not open|[Cc]annot open)} $synthlog]} {error "memory load diagnostics"}
foreach name {gelu_groups.hex gelu_shapes.hex} {
    set seen 0
    foreach line [split $synthlog "\n"] {
        if {[string first $name $line]>=0 && [regexp -nocase {^INFO:.*readmem.*success} $line]} {set seen 1;break}
    }
    if {!$seen} {error "missing successful synthesis memory load for $name"}
}
opt_design
place_design
phys_opt_design
route_design
set dut [get_cells -quiet dut]
if {[llength $dut]!=1} {error "head hierarchy missing"}
report_route_status -file route.rpt
report_drc -file drc.rpt
report_clocks -file clocks.rpt
check_timing -verbose -file coverage.rpt
report_timing_summary -report_unconstrained -file timing.rpt
report_utilization -file utilization.rpt
report_utilization -hierarchical -file hierarchy.rpt
report_utilization -cells $dut -file head-utilization.rpt
set q [all_registers -output_pins]
set d [all_registers -data_pins]
set hq [filter $q {NAME =~ dut/*}]
set hd [filter $d {NAME =~ dut/*}]
set iq [filter $q {NAME =~ launch_*}]
set id [filter $d {NAME =~ launch_*}]
set oq [filter $q {NAME =~ capture_*}]
set od [filter $d {NAME =~ capture_*}]
set f [open paths.tsv w]
puts $f "scope\tdelay\tslack_ns\tstart\tend"
set scopes [list full [list] head_to_head [list -from $hq -to $hd] \
    launch_to_head [list -from $iq -to $hd] head_to_capture [list -from $hq -to $od] \
    input_to_launch [list -from [get_ports -filter {DIRECTION == IN && NAME != clk}] -to $id] \
    capture_to_output [list -from $oq -to [all_outputs]]]
foreach {scope args} $scopes {
    foreach delay {max min} {
        set p [get_timing_paths -quiet -delay_type $delay {*}$args -max_paths 1]
        if {[llength $p]!=1} {error "missing path for $scope $delay"}
        puts $f [join [list $scope $delay [get_property SLACK $p] [get_property STARTPOINT_PIN $p] [get_property ENDPOINT_PIN $p]] "\t"]
        report_timing -delay_type $delay {*}$args -max_paths 3 -file "$scope-$delay.rpt"
    }
}
close $f
set bad [get_drc_violations -quiet -filter {SEVERITY == "Critical Warning" || SEVERITY == "Error"}]
puts "HEAD_OOC_DONE $part $period [llength $bad]"
