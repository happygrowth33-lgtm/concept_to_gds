# Vivado 2022.2, called by frozen package build.sh from a new output directory.
if {[llength $argv]!=1} {error "usage: build.tcl KV260_BOARD_REPOSITORY"}
set board_repo [file normalize [lindex $argv 0]]
set stage [file dirname [file normalize [info script]]]
if {![file isdirectory $board_repo] || [file exists project]} {error "Expected KV260 board repository and fresh output directory"}
set part xck26-sfvc784-2LV-c
set_param board.repoPaths [list $board_repo]
# Single-worker controls that Vivado 2022.2 accepts and reads back (recovery commit 44d666d).
# The shared 4 GiB guest lost multi-process synthesis runs to the kernel OOM killer, and
# synth.maxThreads defaults to 4 independently of general.maxThreads.
foreach name {general.maxThreads synth.maxThreads} {
    set_param $name 1
    if {[get_param $name]!=1} {error "Vivado did not accept $name 1"}
    puts "THREADS $name [get_param $name]"
}
# The implementation limits exist in 2022.2 but lowering them is unproven; general.maxThreads already bounds them.
foreach name {place.maxThreads route.maxThreads} {
    if {[catch {set_param $name 1} reason]} {puts "THREADS $name left at [get_param $name]: $reason"} \
    else {puts "THREADS $name [get_param $name]"}
}
source [file join $stage ports.tcl]
proc require_memory_images {} {
    # A missing $readmemh image is only a warning to Vivado and would build zeroed ROMs.
    set f [open vivado.log]; set log [read $f]; close $f
    set bad [regexp -all -inline -line {^(?:WARNING|CRITICAL WARNING|ERROR).*(?:readmem|[Cc]ould not open|[Cc]annot open).*$} $log]
    if {[llength $bad]} {error "memory image diagnostics: [join $bad \n]"}
    puts "MEMORY_IMAGES [regexp -all -line {^INFO.*readmem.*success} $log] reported read, 0 diagnostics"
}
set board [get_board_parts -quiet xilinx.com:kv260_som:part0:* -latest_file_version]
if {[llength $board]!=1 || [get_property PART_NAME $board] ne $part} {error "No matching KV260 SOM definition"}
create_project gemma_resident [file normalize project] -part $part
set_property board_part $board [current_project]
set rtl [lsort [concat [glob $stage/rtl/*.sv] [glob $stage/rtl/*.v]]]
set_property target_language Verilog [current_project]
add_files -norecurse $rtl
set_property include_dirs [list $stage/include] [current_fileset]
set_property verilog_define {GQA_FOLDED_EXP GQA_OUTPUT_LOOKAHEAD} [current_fileset]
foreach name {deck.hex gelu_groups.hex gelu_shapes.hex} {
    # $readmemh uses these exact runtime basenames in RTL. Register each input with
    # Vivado and also stage it in the working directory of in-memory synth_design.
    file copy [file join $stage memory $name] [pwd]
    add_files -norecurse [file join $stage memory $name]
    if {[catch {set_property file_type {Memory Initialization Files} [get_files [file join $stage memory $name]]} reason]} {
        puts "MEMORY_FILE_TYPE $name unchanged: $reason"
    }
}
update_compile_order -fileset sources_1
source [file join $stage bd.tcl]
set bd [get_files gemma_resident.bd]
set_property synth_checkpoint_mode None $bd
generate_target all $bd
set wrappers [make_wrapper -files $bd -top]
if {[llength $wrappers]!=1} {error "Missing Verilog PS wrapper: $wrappers"}
set checked [verify_wrapper [lindex $wrappers 0] [file join $stage board-ports.txt]]
set f [open bd-port-check.log w]; puts $f $checked; close $f
puts "PS_ONLY $checked"
file copy [lindex $wrappers 0] generated_wrapper.v
add_files $wrappers
set_property top gemma_resident_top [current_fileset]
update_compile_order -fileset sources_1
synth_design -top gemma_resident_top -part $part
write_checkpoint synthesized.dcp
require_memory_images
set decoder [get_cells -quiet -hierarchical -filter {ORIG_REF_NAME =~ gemma_decoder_kv260* || REF_NAME =~ gemma_decoder_kv260*}]
if {[llength $decoder]!=1} {error "Missing or duplicate native resident decoder: $decoder"}
puts "PS_ONLY actual native RTL synthesized as $decoder"
report_utilization -hierarchical -file synthesized-hierarchy.rpt
report_utilization -file synthesized-utilization.rpt
set blackboxes [get_cells -quiet -hierarchical -filter {IS_BLACKBOX == 1}]
if {[llength $blackboxes]} {error "Unexpected black boxes after full-system synthesis: $blackboxes"}
opt_design
place_design
phys_opt_design
write_checkpoint placed.dcp
report_timing_summary -file placed-timing.rpt
route_design
write_checkpoint routed.dcp
report_route_status -file route.rpt
report_timing_summary -file timing.rpt
report_clock_interaction -file clock-interaction.rpt
report_clocks -file clocks.rpt
report_utilization -file utilization.rpt
report_utilization -hierarchical -file hierarchical-utilization.rpt
report_drc -file drc.rpt
set bad [get_drc_violations -quiet -filter {SEVERITY == "Error" || SEVERITY == "Critical Warning"}]
if {[llength $bad]} {error "Blocking DRC violations: $bad"}
set mmcm [get_cells -quiet -hierarchical -filter {REF_NAME =~ MMCME*}]
if {[llength $mmcm]!=1} {error "Expected a single MMCM on PL0: $mmcm"}
set clock [get_clocks -quiet -of_objects [get_pins -of_objects $mmcm -filter {REF_PIN_NAME == CLKOUT0}]]
if {[llength $clock]!=1 || abs([get_property PERIOD $clock]-8.0)>0.02} {error "Missing 125 MHz routed decoder clock: $clock"}
foreach delay {max min} {
    foreach scope {decoder global} {
        set args [list -delay_type $delay -max_paths 1]
        if {$scope eq "decoder"} {lappend args -from $clock -to $clock}
        set p [get_timing_paths {*}$args]
        if {[llength $p]!=1 || [get_property SLACK $p]<=0} {error "$scope $delay timing failed"}
        puts "CLOSED $scope $delay [get_property SLACK $p] ns"
    }
}
set routes [report_route_status -return_string]
if {![regexp {nets with routing errors[^:]*:\s*0\s*:} $routes] ||
    ![regexp {of routable nets[^:]*:\s*([0-9]+)\s*:} $routes -> total] ||
    ![regexp {of fully routed nets[^:]*:\s*([0-9]+)\s*:} $routes -> routed] ||
    $total==0 || $routed!=$total} {error "Incomplete routing"}
write_bitstream image.bit
