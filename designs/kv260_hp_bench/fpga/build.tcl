# Vivado 2022.2 K26 design with one HPM control interface and two or four HP read ports.
if {[llength $argv] < 2 || [llength $argv] > 3} {error "usage: build.tcl kv260-board-repo fresh-project-dir ?rtl-dir?"}
lassign $argv board_repo out
if {![file isdirectory $board_repo] || [file exists $out]} {
    error "expected existing board repo and a fresh output directory"
}
set rtl_dir [lindex $argv 2]
if {$rtl_dir eq ""} {set rtl_dir [file join [file dirname [info script]] .. rtl]}
set rtl [glob [file join $rtl_dir *.v]]
set_param board.repoPaths [list [file normalize $board_repo]]
set board [get_board_parts -quiet xilinx.com:kv260_som:part0:* -latest_file_version]
set part xck26-sfvc784-2LV-c
if {[llength $board] != 1 || [get_property PART_NAME $board] ne $part} {error "KV260 SOM board definition missing"}
set_param general.maxThreads 2
create_project hp_bench [file normalize $out] -part $part
set_property board_part $board [current_project]
add_files $rtl
update_compile_order -fileset sources_1
create_bd_design hp_bench

create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.4 ps
apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e \
    -config {apply_board_preset "1"} [get_bd_cells ps]
set_property -dict {
    CONFIG.PSU__USE__M_AXI_GP0 1
    CONFIG.PSU__USE__M_AXI_GP1 0
    CONFIG.PSU__USE__M_AXI_GP2 0
    CONFIG.PSU__USE__S_AXI_GP2 1
    CONFIG.PSU__SAXIGP2__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP3 1
    CONFIG.PSU__SAXIGP3__DATA_WIDTH 128
    CONFIG.PSU__FPGA_PL0_ENABLE 1
    CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ 100
} [get_bd_cells ps]
create_bd_cell -type module -reference kv260_hp_bench probe
set ports {0 1}
set nets {control dma0 dma1}
set names {}
foreach pin [get_bd_intf_pins -of_objects [get_bd_cells probe]] {
    lappend names [string toupper [file tail $pin]]
}
if {"M2_AXI" in $names || "M3_AXI" in $names} {
    if {"M2_AXI" ni $names || "M3_AXI" ni $names} {error "incomplete pair of additional HP ports"}
    set_property -dict {
        CONFIG.PSU__USE__S_AXI_GP4 1
        CONFIG.PSU__SAXIGP4__DATA_WIDTH 128
        CONFIG.PSU__USE__S_AXI_GP5 1
        CONFIG.PSU__SAXIGP5__DATA_WIDTH 128
    } [get_bd_cells ps]
    lappend ports 2 3
    lappend nets dma2 dma3
}
foreach net $nets {
    create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 $net
    set_property -dict {CONFIG.NUM_SI 1 CONFIG.NUM_MI 1 CONFIG.NUM_CLKS 1} [get_bd_cells $net]
}

# Interface labels come from X_INTERFACE_INFO on the module reference.
proc probe_interface {name} {
    foreach port [get_bd_intf_pins -of_objects [get_bd_cells probe]] {
        if {[string equal -nocase [file tail $port] $name]} {return $port}
    }
    error "AXI interface $name was not inferred"
}
set csr [probe_interface S_AXI]

connect_bd_intf_net [get_bd_intf_pins ps/M_AXI_HPM0_FPD] [get_bd_intf_pins control/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins control/M00_AXI] $csr

foreach i $ports {
    connect_bd_intf_net [probe_interface M${i}_AXI] [get_bd_intf_pins dma${i}/S00_AXI]
    connect_bd_intf_net [get_bd_intf_pins dma${i}/M00_AXI] [get_bd_intf_pins ps/S_AXI_HP${i}_FPD]
}

create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:6.0 fabric_clock
set ps_hz [get_property CONFIG.FREQ_HZ [get_bd_pins ps/pl_clk0]]
# Feed the exact fractional PS frequency from the preset into the clock wizard.
set_property -dict [list CONFIG.PRIM_IN_FREQ [expr {$ps_hz / 1000000.0}] CONFIG.CLKOUT1_REQUESTED_OUT_FREQ [expr {2*$ps_hz / 1000000.0}] CONFIG.USE_RESET false] [get_bd_cells fabric_clock]
connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins fabric_clock/clk_in1]
connect_bd_net [get_bd_pins fabric_clock/clk_out1] [get_bd_pins ps/maxihpm0_fpd_aclk] [get_bd_pins control/aclk] [get_bd_pins rst/slowest_sync_clk] [get_bd_pins probe/clk]
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins rst/ext_reset_in]
connect_bd_net [get_bd_pins fabric_clock/locked] [get_bd_pins rst/dcm_locked]
connect_bd_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins control/aresetn]
connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins probe/resetn]

foreach i $ports {
    connect_bd_net [get_bd_pins fabric_clock/clk_out1] [get_bd_pins ps/saxihp${i}_fpd_aclk] [get_bd_pins dma${i}/aclk]
    connect_bd_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins dma${i}/aresetn]
}
set regs [get_bd_addr_segs -of_objects $csr]

if {[llength $regs] != 1} {error "Missing probe address map"}
assign_bd_address -target_address_space [get_bd_addr_spaces ps/Data] -offset 0xA0020000 -range 4K $regs
foreach i $ports {
    set gp [expr {$i+2}]
    set master [get_bd_addr_spaces -of_objects [probe_interface M${i}_AXI]]
    assign_bd_address -target_address_space $master -offset 0x0 -range 0x80000000 [get_bd_addr_segs ps/SAXIGP${gp}/HP${i}_DDR_LOW]
}
validate_bd_design
set ext_high [get_property CONFIG.C_EXT_RESET_HIGH [get_bd_cells rst]]
if {$ext_high != 0} {error "Reset polarity mismatch: C_EXT_RESET_HIGH=$ext_high"}
puts "Validated reset polarity, clock and address paths for HPM0 control and HP DDR ports: $ports"
save_bd_design

set bd [get_files hp_bench.bd]
set_property synth_checkpoint_mode None $bd
generate_target all $bd
add_files [make_wrapper -files $bd -top]
set top hp_bench_wrapper
set_property top $top [current_fileset]
update_compile_order -fileset sources_1
synth_design -top $top -part $part
write_checkpoint synthesized.dcp
opt_design
place_design
phys_opt_design
write_checkpoint placed.dcp
report_timing_summary -file placed-timing.rpt
route_design
write_checkpoint routed.dcp
report_route_status -file route.rpt
report_timing_summary -file timing.rpt
report_utilization -file utilization.rpt
report_drc -file drc.rpt
foreach delay_type {max min} {
    set path [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {[llength $path] != 1 || [get_property SLACK $path] < 0} {error "Timing failure: $delay_type"}
    puts "CLOSED $delay_type slack: [get_property SLACK $path]"
}
if {![regexp {nets with routing errors[^:]*:\s*0\s*:} [report_route_status -return_string]]} {error "Routing errors"}
write_bitstream image.bit
