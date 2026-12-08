# Post-synthesis graph fixture for the actual constraint algorithm. It checks
# application, endpoint names/counts and exception-audit failure modes, with
# no claims about the cells or timing to be produced by a physical mapper.
set file [lindex $argv 0];set mutant [lindex $argv 1]
set head u/head;set bridge $head/bridge;set names {};set fifos {}
proc regcell {name clk} {lappend ::names $name;set ::clock($name) $clk}
proc add_bus {pa a pb b width sc dc} {
    for {set n 0} {$n<$width} {incr n} {
        set suffix [format {[%d]} $n]
        set s $pa/${a}_reg$suffix;set d $pb/${b}_reg$suffix
        regcell $s $sc;regcell $d $dc;set ::src($d/D) $s/Q
    }
}
add_bus $bridge cmd_hold $head h_job 242 S H
add_bus $bridge retire_hold $head s_result 125 H S
foreach {a b c} {s_req h_req_m h_req_s h_ack s_ack_m s_ack_s h_rreq s_rreq_m s_rreq_s s_rack h_rack_m h_rack_s} {
    foreach x [list $a $b $c] {regcell $bridge/${x}_reg H}
    set src($bridge/${b}_reg/D) $bridge/${a}_reg/Q
    set src($bridge/${c}_reg/D) $bridge/${b}_reg/Q
}
foreach port {0 2} {
    foreach channel {ar aw w r b} {
        set f [format {u/dual_hp[%d]/fabric/%s_fifo} $port $channel];lappend fifos $f
        add_bus $f wr_gray $f wr_meta 4 S H
        add_bus $f rd_gray $f rd_meta 4 H S
        regcell $f/m_data_reg H
    }
}
set reset u/reset_fence
set src($reset/resetn) {sys_rst/C}
set src($reset/head_resetn) {head_rst/C}
foreach chain {s_release h_release} {
    for {set i 0} {$i<3} {incr i} {
        set curr [format {%s/%s_reg[%d]} $reset $chain $i]
        regcell $curr S
        set src($curr/CLR) {sys_rst/C head_rst/C}
        if {$i>0} {set src($curr/D) $prev/C}
        set prev $curr
    }
}
switch $mutant {
    missing {set names [lreplace $names 2 2]}
    replica {regcell "${bridge}/cmd_hold_reg_replica" S}
    misindexed {lset names 0 $bridge/cmd_hold_reg_bad}
    wrong_driver {set src([lindex $names 1]/D) unrelated/Q}
    external_producer {set src([lindex $names 1]/D) top_port}
    extra_producer {lappend src([lindex $names 1]/D) top_port}
    wrong_clear {set src([format {%s/s_release_reg[1]/CLR} $reset]) sys_rst/C}
    valid - masked - shadowed - violated_skew - broad_reset - lost_clear {}
    default {error "unknown mutation $mutant"}
}
proc get_cells {args} {
    if {[lsearch $args -of_objects]>=0} {return [file dirname [lindex $args end]]}
    set filter [lindex $args end]
    if {[string match *ORIG_REF* $filter]} {
        if {[string match *dual_reset* $filter]} {return $::reset}
        if {[string match *clocked_resident* $filter]} {return $::head}
        return $::fifos
    }
    set pattern [lindex [split $filter " "] end]
    return [lsearch -all -inline -glob $::names $pattern]
}
proc get_property {name object} {
    switch $name {
        NAME {return $object}
        CLASS {return [expr {$object eq "top_port" ? "port":"pin"}]}
        DONT_TOUCH - ASYNC_REG {return 1}
        REQUIREMENT {return $::req($object)}
        SLACK {return 1.0}
        default {error $name}
    }
}
proc get_pins {args} {if {[llength $args]==1} {return [lindex $args 0]};return "[lindex $args [expr {[lsearch $args -of_objects]+1}]]/[lindex [split [lindex $args end] " "] end]"}
proc get_clocks {args} {return $::clock([file dirname [lindex $args end]])}
proc all_fanin {args} {
    if {[llength $args]!=3 || [lrange $args 0 1] ne {-flat -startpoints_only}} {error "UG835 all_fanin syntax $args"}
    return $::src([lindex $args end])
}
proc all_fanout {args} {
    if {[llength $args]!=3 || [lrange $args 0 1] ne {-flat -endpoints_only}} {error "UG835 all_fanout syntax $args"}
    return {consumer/R}
}
proc set_max_delay {args} {
    set from [lindex $args [expr {[lsearch $args -from]+1}]]
    set to [lindex $args [expr {[lsearch $args -to]+1}]]
    foreach s $from d $to {
        if {$s in {S H}} {set q $s} else {set q $s/C}
        set ::req($q,$d/D) [lindex $args end]
    }
}
proc set_bus_skew {args} {
    set v [lindex $args end];set group [lindex $args [expr {[lsearch $args -from]+1}]]
    if {([llength $group]==4 && $v!=3.5) || ([llength $group]>4 && $v!=5)} {error "skew budget"}
    incr ::groups
}
proc set_false_path {args} {
    if {[llength $args]==2} {set ::clearoff([lindex $args 1]) 1} else {set ::off([lindex $args 1],[lindex $args 3]) 1}
}
proc get_timing_paths {args} {
    set q [lindex $args [expr {[lsearch $args -from]+1}]]
    set d [lindex $args [expr {[lsearch $args -to]+1}]]
    if {[lsearch $args -from]<0 && [info exists ::clearoff($d)]} {
        if {[lsearch $args -user_ignored]>=0 && $::mutant ne "lost_clear"} {return ignored}
        return {}
    }
    if {$d eq "consumer/R" && $::mutant eq "broad_reset"} {return {}}
    set key $q,$d
    if {[info exists ::off($key)]} {return {}}
    if {$::mutant eq "masked" && [string first {h_job_reg[7]} $d]>=0} {return {}}
    if {$::mutant eq "shadowed" && [string first {h_job_reg[7]} $d]>=0} {set ::req($key) 8.0}
    if {![info exists ::req($key)]} {set ::req($key) 5.0}
    return $key
}
proc report_bus_skew {args} {return [expr {$::mutant eq "violated_skew" ? "Slack (VIOLATED)" : "Slack (MET)"}]}
set groups 0
source $file
if {$groups!=22} {error "Expected exactly 22 bus skew constraints"}
headcdc::verify
