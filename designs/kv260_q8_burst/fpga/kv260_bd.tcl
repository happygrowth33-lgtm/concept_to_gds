# Vivado 2022.2: create and validate the isolated HP0 reader block design.
if {[llength $argv] != 2} {error "usage: kv260_bd.tcl kv260-board-repo fresh-project-dir"}
lassign $argv board_repo out
if {![file isdirectory $board_repo] || [file exists $out]} {
    error "expected existing board repo and a fresh output directory"
}
set rtl [file normalize [file join [file dirname [info script]] .. rtl kv260_q8_burst.v]]
set_param board.repoPaths [list [file normalize $board_repo]]
set board [get_board_parts -quiet xilinx.com:kv260_som:part0:* -latest_file_version]
set part xck26-sfvc784-2LV-c
if {[llength $board] != 1 || [get_property PART_NAME $board] ne $part} {error "KV260 SOM board definition missing"}
create_project burst_probe [file normalize $out] -part $part
set_property board_part $board [current_project]
add_files $rtl
update_compile_order -fileset sources_1
create_bd_design burst_probe

create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.4 ps
apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e \
    -config {apply_board_preset "1"} [get_bd_cells ps]
set_property -dict {
    CONFIG.PSU__USE__M_AXI_GP0 1
    CONFIG.PSU__USE__M_AXI_GP1 0
    CONFIG.PSU__USE__M_AXI_GP2 0
    CONFIG.PSU__USE__S_AXI_GP2 1
    CONFIG.PSU__SAXIGP2__DATA_WIDTH 64
    CONFIG.PSU__FPGA_PL0_ENABLE 1
    CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ 100
} [get_bd_cells ps]
create_bd_cell -type module -reference kv260_q8_burst probe
foreach net {control dma} {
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
set dma [probe_interface M_AXI]
connect_bd_intf_net [get_bd_intf_pins ps/M_AXI_HPM0_FPD] [get_bd_intf_pins control/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins control/M00_AXI] $csr
connect_bd_intf_net $dma [get_bd_intf_pins dma/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins dma/M00_AXI] [get_bd_intf_pins ps/S_AXI_HP0_FPD]

create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 locked
set_property CONFIG.CONST_VAL 1 [get_bd_cells locked]
connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins ps/maxihpm0_fpd_aclk] \
    [get_bd_pins ps/saxihp0_fpd_aclk] [get_bd_pins control/aclk] [get_bd_pins dma/aclk] \
    [get_bd_pins rst/slowest_sync_clk] [get_bd_pins probe/clk]
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins rst/ext_reset_in]
connect_bd_net [get_bd_pins locked/dout] [get_bd_pins rst/dcm_locked]
connect_bd_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins control/aresetn] [get_bd_pins dma/aresetn]
connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins probe/resetn]

set regs [get_bd_addr_segs -of_objects $csr]
set master [get_bd_addr_spaces -of_objects $dma]
if {[llength $regs] != 1 || [llength $master] != 1} {error "Missing probe address map"}
assign_bd_address -target_address_space [get_bd_addr_spaces ps/Data] -offset 0xA0020000 -range 4K $regs
assign_bd_address -target_address_space $master -offset 0x0 -range 0x80000000 [get_bd_addr_segs ps/SAXIGP2/HP0_DDR_LOW]
validate_bd_design
set ext_high [get_property CONFIG.C_EXT_RESET_HIGH [get_bd_cells rst]]
if {$ext_high != 0} {error "Reset polarity mismatch: C_EXT_RESET_HIGH=$ext_high"}
puts "Validated reset polarity, CLK and address paths for HPM0 register access and HP0 DDR reads"
save_bd_design
