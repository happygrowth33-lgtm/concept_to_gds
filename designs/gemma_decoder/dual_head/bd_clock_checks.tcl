# Post-validate physical BD object checks. Compare nets at every AXI clock and
# reset sink. PS HP slave interfaces use their associated ACLK and the shared
# PS reset; SmartConnect and external fabric resets come from the named reset IP.
namespace eval headbd {
    proc path {objects} {
        if {[llength $objects]!=1} {error "Expected one block design object"}
        set value [get_property PATH $objects]
        if {![string match {/*} $value]} {error "Missing absolute BD PATH"}
        return $value
    }
    proc same_net {driver sink} {
        set dn [get_bd_nets -quiet -of_objects $driver]
        set sn [get_bd_nets -quiet -of_objects $sink]
        if {[llength $dn]!=1 || [llength $sn]!=1 || [path $dn] ne [path $sn]} {
            error "Expected the same BD net: $driver ($dn) and $sink ($sn)"
        }
    }
    proc assoc {clock property expected} {
        set actual [lsort [split [get_property CONFIG.$property $clock] :]]
        if {$actual ne [lsort $expected]} {error "Wrong $property of $clock: $actual expected $expected"}
    }
    proc linked {external internal} {
        set a [get_bd_intf_nets -quiet -of_objects $external]
        set b [get_bd_intf_nets -quiet -of_objects $internal]
        if {[llength $a]!=1 || [llength $b]!=1 || [path $a] ne [path $b]} {error "Incorrect AXI link: $external ($a) and $internal ($b)"}
    }
    proc check {} {
        set sys [get_bd_pins fabric_clock/clk_out1]
        set head [get_bd_pins fabric_clock/clk_out2]
        if {[path [get_bd_nets -of_objects $sys]] eq [path [get_bd_nets -of_objects $head]]} {error "Head and system clocks shorted"}
        foreach {port name reset interfaces} {decoder_clk rst decoder_resetn csr head_clk head_rst head_resetn {hp0 hp1 hp2 hp3}} {
            set c [get_bd_ports $port];set r [get_bd_ports $reset]
            assoc $c ASSOCIATED_BUSIF $interfaces
            assoc $c ASSOCIATED_RESET [list $reset]
            if {[get_property CONFIG.POLARITY $r] ne "ACTIVE_LOW"} {error "Incorrect polarity $r"}
            same_net [get_bd_pins ps/pl_resetn0] [get_bd_pins $name/ext_reset_in]
            same_net [get_bd_pins fabric_clock/locked] [get_bd_pins $name/dcm_locked]
            same_net $c [get_bd_pins $name/slowest_sync_clk]
            same_net $r [get_bd_pins $name/peripheral_aresetn]
        }
        same_net $sys [get_bd_ports decoder_clk]
        same_net $head [get_bd_ports head_clk]
        same_net $sys [get_bd_pins control/aclk]
        same_net $sys [get_bd_pins ps/maxihpm0_fpd_aclk]
        same_net [get_bd_pins rst/interconnect_aresetn] [get_bd_pins control/aresetn]
        linked [get_bd_intf_pins ps/M_AXI_HPM0_FPD] [get_bd_intf_pins control/S00_AXI]
        linked [get_bd_intf_ports csr] [get_bd_intf_pins control/M00_AXI]
        foreach lane {0 1 2 3} {
            same_net $head [get_bd_pins dma${lane}/aclk]
            same_net $head [get_bd_pins ps/saxihp${lane}_fpd_aclk]
            same_net [get_bd_pins head_rst/interconnect_aresetn] [get_bd_pins dma${lane}/aresetn]
            linked [get_bd_intf_ports hp${lane}] [get_bd_intf_pins dma${lane}/S00_AXI]
            linked [get_bd_intf_pins ps/S_AXI_HP${lane}_FPD] [get_bd_intf_pins dma${lane}/M00_AXI]
        }
        puts "HEAD_BD post-validation CSR and all four HP clock, reset and AXI connections checked"
    }
}
headbd::check
