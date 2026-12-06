if {[llength $argv] != 3} {
    error "usage: build.tcl <staged-sources> <board-repo> <build-dir>"
}
lassign $argv source_dir board_repo build_dir
set source_dir [file normalize $source_dir]
set board_repo [file normalize $board_repo]
set build_dir [file normalize $build_dir]
file mkdir $build_dir

set part xck26-sfvc784-2LV-c
set_param general.maxThreads 1
set_param board.repoPaths [list $board_repo]
set board [get_board_parts -quiet xilinx.com:kv260_som:part0:* -latest_file_version]
if {[llength $board] != 1 || [get_property PART_NAME $board] ne $part} {
    error "Expected the KV260 board definition for $part, found: $board"
}

create_project kv260_npu [file join $build_dir project] -part $part
set_property board_part $board [current_project]
set_property source_mgmt_mode All [current_project]
foreach rtl {kv_attention kv_page_sram kv_npu_sram kv_npu_kv260} {
    add_files [file join $source_dir $rtl.v]
}
update_compile_order -fileset sources_1
create_bd_design kv260_npu

create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.4 ps
apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e \
    -config {apply_board_preset "1"} [get_bd_cells ps]
set_property -dict {
    CONFIG.PSU__USE__M_AXI_GP0 1
    CONFIG.PSU__USE__M_AXI_GP1 0
    CONFIG.PSU__USE__M_AXI_GP2 0
    CONFIG.PSU__FPGA_PL0_ENABLE 1
    CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ 100
} [get_bd_cells ps]

create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 axi
set_property -dict {CONFIG.NUM_SI 1 CONFIG.NUM_MI 2 CONFIG.NUM_CLKS 1} [get_bd_cells axi]
foreach {gpio port output_width input_width initial} {
    cmd M00_AXI 11 32 0x00000400
    data M01_AXI 32 2 0x00000000
} {
    create_bd_cell -type ip -vlnv xilinx.com:ip:axi_gpio:2.0 $gpio
    set_property -dict [list CONFIG.C_IS_DUAL 1 CONFIG.C_ALL_OUTPUTS 1 \
        CONFIG.C_ALL_INPUTS_2 1 CONFIG.C_GPIO_WIDTH $output_width \
        CONFIG.C_GPIO2_WIDTH $input_width CONFIG.C_DOUT_DEFAULT $initial] [get_bd_cells $gpio]
    connect_bd_intf_net [get_bd_intf_pins axi/$port] [get_bd_intf_pins $gpio/S_AXI]
}
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 reset
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 locked
set_property CONFIG.CONST_VAL 1 [get_bd_cells locked]
create_bd_cell -type module -reference kv_npu_kv260 npu

connect_bd_intf_net [get_bd_intf_pins ps/M_AXI_HPM0_FPD] [get_bd_intf_pins axi/S00_AXI]
connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins ps/maxihpm0_fpd_aclk] \
    [get_bd_pins axi/aclk] [get_bd_pins cmd/s_axi_aclk] [get_bd_pins data/s_axi_aclk] \
    [get_bd_pins reset/slowest_sync_clk] [get_bd_pins npu/clk]
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins reset/ext_reset_in]
connect_bd_net [get_bd_pins locked/dout] [get_bd_pins reset/dcm_locked]
connect_bd_net [get_bd_pins reset/interconnect_aresetn] [get_bd_pins axi/aresetn]
connect_bd_net [get_bd_pins reset/peripheral_aresetn] \
    [get_bd_pins cmd/s_axi_aresetn] [get_bd_pins data/s_axi_aresetn]
connect_bd_net [get_bd_pins reset/peripheral_reset] [get_bd_pins npu/reset]
connect_bd_net [get_bd_pins cmd/gpio_io_o] [get_bd_pins npu/control]
connect_bd_net [get_bd_pins cmd/gpio2_io_i] [get_bd_pins npu/read_data]
connect_bd_net [get_bd_pins data/gpio_io_o] [get_bd_pins npu/write_data]
connect_bd_net [get_bd_pins data/gpio2_io_i] [get_bd_pins npu/status]

foreach {gpio address} {cmd 0xa0000000 data 0xa0010000} {
    assign_bd_address -target_address_space [get_bd_addr_spaces ps/Data] \
        -offset $address -range 64K [get_bd_addr_segs $gpio/S_AXI/Reg]
}
validate_bd_design
save_bd_design
set bd [get_files kv260_npu.bd]
set_property synth_checkpoint_mode None $bd
generate_target all $bd
add_files [make_wrapper -files $bd -top]
set top kv260_npu_wrapper
set_property top $top [current_fileset]
update_compile_order -fileset sources_1

synth_design -top $top -part $part
write_checkpoint [file join $build_dir synth.dcp]
opt_design
place_design
write_checkpoint [file join $build_dir placed.dcp]
route_design
write_checkpoint [file join $build_dir routed.dcp]
report_route_status -file [file join $build_dir route.rpt]
report_timing_summary -file [file join $build_dir timing.rpt]
report_utilization -file [file join $build_dir utilization.rpt]
report_drc -file [file join $build_dir drc.rpt]

foreach delay_type {max min} {
    set paths [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {[llength $paths] != 1 || [get_property SLACK $paths] < 0} {
        error "Missing or failing $delay_type timing"
    }
    puts "KV260 $delay_type timing slack: [get_property SLACK $paths] ns"
}
set route_status [report_route_status -return_string]
if {![regexp {nets with routing errors[^:]*:\s*0\s*:} $route_status]} {
    error "Routing did not close"
}
write_bitstream [file join $build_dir kv260-npu.bit]
