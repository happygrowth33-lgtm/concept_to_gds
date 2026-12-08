# Execute the generated BD construction with small graph objects. Vivado's
# original frequency/address/IP checks still run in the actual stage.
set stage [file normalize [lindex $argv 0]]
set mutation [lindex $argv 1]
foreach cmd {create_bd_design create_bd_cell apply_bd_automation assign_bd_address validate_bd_design} {
    proc $cmd {args} {}
}
foreach cmd {get_bd_pins get_bd_ports get_bd_cells get_bd_intf_pins get_bd_intf_ports create_bd_intf_port create_bd_port get_bd_addr_spaces get_bd_addr_segs} {
    proc $cmd {args} {return [lindex $args end]}
}
proc set_property {args} {
    set obj [lindex $args end]
    if {[lindex $args 0] eq "-dict"} {set p [lindex $args 1]} else {set p [lrange $args 0 1]}
    foreach {k v} $p {set ::properties($obj,$k) $v}
}
proc get_property {k obj} {
    if {$k eq "NAME"} {return [file tail $obj]}
    if {$k eq "PATH"} {return /$obj}
    if {$k eq "CONFIG.FREQ_HZ"} {return 100000000}
    return $::properties($obj,$k)
}
proc connect_bd_net {src args} {
    foreach obj [linsert $args 0 $src] {set ::nodes($obj) $src}
}
proc connect_bd_intf_net {a b} {set ::edges($a) $a;set ::edges($b) $a}
proc get_bd_nets {args} {return $::nodes([lindex $args end])}
proc get_bd_intf_nets {args} {return $::edges([lindex $args end])}
proc require_map {args} {}
proc require_hz {args} {}
set f [open $stage/bd.tcl];set code [read $f];close $f
set begin [string first {create_bd_design gemma_resident} $code]
set end [string first {validate_bd_design} $code]
if {$begin<0 || $end<=$begin} {error "BD construction missing"}
eval [string range $code $begin [expr {$end-1}]]
switch $mutation {
    valid {}
    same_leaf {set ::nodes(ps/saxihp2_fpd_aclk) other_scope/clk_out2}
    hp_ps {set ::nodes(ps/saxihp2_fpd_aclk) fabric_clock/clk_out1}
    hp_reset {set ::nodes(dma1/aresetn) rst/interconnect_aresetn}
    csr_clk {set ::nodes(control/aclk) fabric_clock/clk_out2}
    hp_iface {set ::edges(ps/S_AXI_HP3_FPD) dma2/M00_AXI}
    csrbundle {set ::properties(head_clk,CONFIG.ASSOCIATED_BUSIF) hp0:hp1:hp2:hp3:csr}
    split_reset {set ::nodes(head_rst/ext_reset_in) rogue_reset}
    default {error "unknown mutation $mutation"}
}
proc get_bd_pins {args} {
    set i [lsearch -exact $args -of_objects]
    if {$i>=0} {return [lindex $args [expr {$i+1}]]}
    return [lindex $args end]
}
source [file join [file dirname [info script]] opaque_objects.tcl]
opaque::install {get_bd_pins get_bd_ports get_bd_intf_pins get_bd_intf_ports get_bd_nets get_bd_intf_nets} {get_property}
# Include the inherited generated-driver identity check from the real stage.
set start [string first {foreach {sink source}} $code $end]
set stop [string first "\nif " $code $start]
if {$start<0 || $stop<=$start} {error "Missing generated clock driver contract"}
eval [string range $code $start [expr {$stop-1}]]
source $stage/bd_clock_checks.tcl
