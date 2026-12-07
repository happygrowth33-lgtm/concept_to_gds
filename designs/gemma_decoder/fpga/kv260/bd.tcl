# Sourced by build.tcl after the verified RTL fileset and KV260 board are loaded.
proc bytes {value} {
    set value [string map {_ ""} [string trim $value]]
    if {[regexp {^0[xX]([0-9a-fA-F]+)$} $value -> digits]} {scan $digits %llx n; return $n}
    if {[regexp {^([0-9]+)([KMGkmg]?)$} $value -> digits unit]} {
        scan $digits %lld n
        return [expr {$n << [dict get {"" 0 K 10 M 20 G 30} [string toupper $unit]]}]
    }
    error "Unrecognized Vivado address $value"
}
proc require_hz {object expected} {
    set actual [get_property CONFIG.FREQ_HZ $object]
    if {![string is double -strict $actual] || abs($actual-$expected)>0.001*$expected} {
        error "$object clock $actual expected $expected"
    }
    puts "CLOCK $object $actual Hz"
}
proc require_map {space owner base size} {
    set mapped [get_bd_addr_segs -of_objects $space]
    if {[llength $mapped]!=1 || ![string match $owner [file tail $mapped]] ||
        [bytes [get_property OFFSET $mapped]]!=$base || [bytes [get_property RANGE $mapped]]!=$size} {
        error "Incorrect DDR/CSR map for $space: $mapped, expected $owner $base $size"
    }
    puts "ADDRESS $space $mapped [get_property OFFSET $mapped] [get_property RANGE $mapped]"
}
create_bd_design gemma_resident
create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.4 ps
apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {apply_board_preset "1"} [get_bd_cells ps]
set_property -dict {
    CONFIG.PSU__USE__M_AXI_GP0 1 CONFIG.PSU__USE__M_AXI_GP1 0 CONFIG.PSU__USE__M_AXI_GP2 0
    CONFIG.PSU__USE__S_AXI_GP2 1 CONFIG.PSU__SAXIGP2__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP3 1 CONFIG.PSU__SAXIGP3__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP4 1 CONFIG.PSU__SAXIGP4__DATA_WIDTH 128
    CONFIG.PSU__USE__S_AXI_GP5 1 CONFIG.PSU__SAXIGP5__DATA_WIDTH 128
    CONFIG.PSU__FPGA_PL0_ENABLE 1 CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ 100
} [get_bd_cells ps]
# Only catalog IP is inside the block design. Native SystemVerilog is instantiated
# by gemma_resident_top outside the 2022.2 module-reference inference path.
set ctrl [create_bd_intf_port -mode Master -vlnv xilinx.com:interface:aximm_rtl:1.0 csr]
set_property -dict {CONFIG.PROTOCOL AXI4LITE CONFIG.ADDR_WIDTH 32 CONFIG.DATA_WIDTH 32 CONFIG.HAS_PROT 1} $ctrl
foreach lane {0 1 2 3} {
    set port [create_bd_intf_port -mode Slave -vlnv xilinx.com:interface:aximm_rtl:1.0 hp${lane}]
    set_property -dict {
        CONFIG.PROTOCOL AXI4 CONFIG.ADDR_WIDTH 32 CONFIG.DATA_WIDTH 128 CONFIG.ID_WIDTH 1
        CONFIG.HAS_BURST 1 CONFIG.HAS_CACHE 1 CONFIG.HAS_PROT 1 CONFIG.HAS_LOCK 0
        CONFIG.HAS_QOS 0 CONFIG.HAS_REGION 0 CONFIG.HAS_WSTRB 1 CONFIG.HAS_BRESP 1 CONFIG.HAS_RRESP 1
        CONFIG.ARUSER_WIDTH 0 CONFIG.AWUSER_WIDTH 0 CONFIG.WUSER_WIDTH 0 CONFIG.RUSER_WIDTH 0 CONFIG.BUSER_WIDTH 0
    } $port
}
set fabric_clk_port [create_bd_port -dir O -type clk decoder_clk]
set_property -dict {CONFIG.ASSOCIATED_BUSIF csr:hp0:hp1:hp2:hp3 CONFIG.ASSOCIATED_RESET decoder_resetn} $fabric_clk_port
set fabric_rst_port [create_bd_port -dir O -type rst decoder_resetn]
set_property CONFIG.POLARITY ACTIVE_LOW $fabric_rst_port
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:6.0 fabric_clock
set pl0 [get_bd_pins ps/pl_clk0]
require_hz $pl0 100000000
set input_mhz [expr {[get_property CONFIG.FREQ_HZ $pl0]/1e6}]
set_property -dict [list CONFIG.PRIM_IN_FREQ $input_mhz CONFIG.PRIMITIVE MMCM CONFIG.USE_RESET false \
    CONFIG.CLKOUT1_REQUESTED_OUT_FREQ [expr {1.25*$input_mhz}]] [get_bd_cells fabric_clock]
connect_bd_net $pl0 [get_bd_pins fabric_clock/clk_in1]
set data_clk [get_bd_pins fabric_clock/clk_out1]
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst
set_property CONFIG.C_EXT_RESET_HIGH 0 [get_bd_cells rst]
connect_bd_net $data_clk [get_bd_pins rst/slowest_sync_clk] [get_bd_pins ps/maxihpm0_fpd_aclk] $fabric_clk_port
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins rst/ext_reset_in]
connect_bd_net [get_bd_pins fabric_clock/locked] [get_bd_pins rst/dcm_locked]
connect_bd_net [get_bd_pins rst/peripheral_aresetn] $fabric_rst_port

proc bridge {name source sink clock} {
    create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 $name
    set_property -dict {CONFIG.NUM_SI 1 CONFIG.NUM_MI 1 CONFIG.NUM_CLKS 1} [get_bd_cells $name]
    connect_bd_intf_net $source [get_bd_intf_pins $name/S00_AXI]
    connect_bd_intf_net [get_bd_intf_pins $name/M00_AXI] $sink
    connect_bd_net $clock [get_bd_pins $name/aclk]
    connect_bd_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins $name/aresetn]
}
bridge control [get_bd_intf_pins ps/M_AXI_HPM0_FPD] $ctrl $data_clk
set csr [get_bd_addr_segs -of_objects $ctrl]
if {[llength $csr]!=1} {error "Missing resident register segment: $csr"}
assign_bd_address -target_address_space [get_bd_addr_spaces ps/Data] -offset 0xA0800000 -range 64K $csr
foreach lane {0 1 2 3} {
    set port [get_bd_intf_ports hp${lane}]
    set target [get_bd_intf_pins ps/S_AXI_HP${lane}_FPD]
    bridge dma$lane $port $target $data_clk
    connect_bd_net $data_clk [get_bd_pins ps/saxihp${lane}_fpd_aclk]
    set gp [expr {$lane+2}]
    assign_bd_address -target_address_space [get_bd_addr_spaces -of_objects $port] \
        -offset 0 -range 0x80000000 [get_bd_addr_segs ps/SAXIGP${gp}/HP${lane}_DDR_LOW]
}
validate_bd_design
# The decoder reset is the active-low peripheral reset released after MMCM lock on its own clock.
foreach {sink source} {decoder_resetn rst/peripheral_aresetn decoder_clk fabric_clock/clk_out1} {
    set net [get_bd_nets -of_objects [get_bd_ports $sink]]
    set driver [get_bd_pins -quiet -of_objects $net -filter {DIR == O}]
    if {[llength $net]!=1 || $driver ne "/$source"} {error "$sink is driven by $driver, expected $source"}
    puts "DRIVER $sink $driver"
}
if {[get_property CONFIG.POLARITY [get_bd_ports decoder_resetn]] ne "ACTIVE_LOW"} {error "decoder reset polarity"}
require_map [get_bd_addr_spaces ps/Data] SEG_csr_Reg 0xA0800000 65536
require_hz $ctrl 125000000
foreach lane {0 1 2 3} {
    set port [get_bd_intf_ports hp${lane}]
    require_hz $port 125000000
    require_hz [get_bd_intf_pins ps/S_AXI_HP${lane}_FPD] 125000000
    if {[get_property CONFIG.DATA_WIDTH $port]!=128} {error "$port must be 128 bits"}
    require_map [get_bd_addr_spaces -of_objects $port] SEG_*HP${lane}_DDR_LOW 0 0x80000000
}
save_bd_design
