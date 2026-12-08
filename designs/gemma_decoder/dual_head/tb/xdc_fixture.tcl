# Post-synthesis graph fixture for the actual constraint algorithm. It checks
# application, endpoint names/counts and exception-audit failure modes, with
# no claims about the cells or timing to be produced by a physical mapper.
set file [lindex $argv 0];set mutant [lindex $argv 1]
set clear_pins {}
set fan_count [expr {[llength $argv]>2 ? [lindex $argv 2] : 4}]
set bulk_queries 0
set begin_time [clock milliseconds]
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
        regcell $curr [expr {$chain eq "s_release" ? "S":"H"}]
        lappend clear_pins $curr/CLR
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
    valid - masked - shadowed - violated_skew - broad_reset - lost_clear -
    legitimate_mode - user_disabled - stale_receipt - wrong_mode - no_receipt -
    raw_bypass - raw_missing - wrong_domain - relaxed_max - relaxed_min - min_lost - all_unconstrained -
    partial_mask - partial_clock - partial_disabled - relaxed_exception - partial_min - negative_slack - scope_collision {}
    default {error "unknown mutation $mutant"}
}
proc get_cells {args} {
    if {[lsearch $args -of_objects]>=0} {return [file dirname [lindex $args end]]}
    set filter [lindex $args end]
    if {[string match *ORIG_REF* $filter]} {
        if {[string match *decoder_kv260* $filter]} {return u}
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
        REQUIREMENT {
            if {[string match "group,*" $object]} {
                lassign [split $object ,] _ src type dest
                set period [expr {$src eq "S" ? 8.0:5.0}]
                if {[file tail $dest] eq "D"} {return 1.0}
                if {$::mutant eq "relaxed_max" && $type eq "max" && [file tail $dest] eq "CE"} {return [expr {2*$period}]}
                if {$::mutant eq "relaxed_min" && $type eq "min" && [file tail $dest] eq "R"} {return -1.0}
                return [expr {$type eq "max" ? $period:0.0}]
            }
            return $::req($object)
        }
        REF_NAME {return [expr {[string match u/bram_* $object] ? "RAMB36E2":"FDRE"}]}
        DOA_REG {return [expr {$::mutant eq "wrong_mode" ? 1:0}]}
        REF_PIN_NAME {return [file tail $object]}
        PERIOD {return [expr {$object eq "S" ? 8.0 : 5.0}]}
        STARTPOINT_CLOCK {return [::opaque::fresh [lindex [split $object ,] 1]]}
        ENDPOINT_CLOCK {
            lassign [split $object ,] _ src type dest
            # One legitimate cross-clock data path for every source.
            if {[file tail $dest] eq "D" || ($::mutant eq "wrong_domain" && [file tail $dest] eq "CLR")} {
                set src [expr {$src eq "S" ? "H":"S"}]
            }
            return [::opaque::fresh $src]
        }
        STARTPOINT_CLOCK_EDGE {return 0.0}
        ENDPOINT_CLOCK_EDGE {return [expr {[lindex [split $object ,] 1] eq "S" ? 8.0 : 5.0}]}
        ENDPOINT_PIN {return [::opaque::fresh [lindex [split $object ,] end]]}
        EXCEPTION {
            if {$::mutant eq "relaxed_exception" && [string match "group,*,*,u/consumer_1/D" $object]} {return Multicycle}
            return ""
        }
        SLACK {if {$::mutant eq "negative_slack" && [string match "group,*" $object]} {return -0.01};return 1.0}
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
    if {[llength $args]!=5 || [lrange $args 0 2] ne {-flat -endpoints_only -trace_arcs} || [lindex $args 3] ni {timing all}} {error "UG835 all_fanout syntax $args"}
    if {[lindex $args end] in {u/resetn u/head_resetn}} {
        set pins $::clear_pins;lappend pins ps/smartconnect/reset/CLR u_ip/consumer_0/R
        if {$::mutant eq "raw_bypass"} {lappend pins u/bypass_reg/R}
        if {$::mutant eq "raw_missing"} {set pins [lrange $pins 1 end]}
        return $pins
    }
    set pins {}
    for {set i 0} {$i<$::fan_count} {incr i} {lappend pins u/consumer_$i/[lindex {R D CE CLR} [expr {$i%4}]]}
    set arcs [lindex $args 3]
    set sys [expr {[string first "s_release_reg" [lindex $args end]]>=0}]
    if {$sys && $::mutant in {legitimate_mode wrong_mode no_receipt} && $arcs eq "all"} {
        lappend pins u/bram_fixture/RSTREGARSTREG
    }
    if {$sys && $::mutant eq "user_disabled" && $arcs eq "timing"} {set pins [lrange $pins 1 end]}
    # Same leaf names on a sibling whose hierarchy starts with the decoder's prefix.
    lappend pins u_ip/consumer_0/R vendor/ip_reset/PRE
    if {$::mutant eq "scope_collision"} {return [lrange $pins end-1 end]}
    return $pins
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
    for {set j 0} {$j<[llength $args]} {incr j} {
        set opt [lindex $args $j]
        if {$opt in {-quiet -no_report_unconstrained -user_ignored}} {continue}
        if {$opt ni {-from -to -delay_type -max_paths -nworst -sort_by} || [incr j]>=[llength $args]} {
            error "Unexpected UG835 timing query option/argument: $opt"
        }
    }
    set q [lindex $args [expr {[lsearch $args -from]+1}]]
    set d [lindex $args [expr {[lsearch $args -to]+1}]]
    if {[lsearch $args -from]<0 && [info exists ::clearoff($d)]} {
        if {[lsearch $args -user_ignored]>=0 && $::mutant ne "lost_clear"} {return ignored}
        return {}
    }
    if {[string first "u/consumer_" $d]>=0} {
        incr ::bulk_queries
        if {[lsearch -glob $d {u_ip/*}]>=0 || [lsearch -glob $d {vendor/*}]>=0} {error "IP resets leaked into decoder collection"}
        set type [lindex $args [expr {[lsearch $args -delay_type]+1}]]
        set limit [lindex $args [expr {[lsearch $args -max_paths]+1}]]
        set affected [lindex $d end]
        if {[lsearch $args -nworst]>=0} {
            if {[lindex $args [expr {[lsearch $args -nworst]+1}]]!=1 || $limit != [llength $d]} {error "Incorrect endpoint enumeration"}
        } elseif {$limit!=1 || ([lsearch $args -user_ignored]<0 && [lindex $args [expr {[lsearch $args -sort_by]+1}]] ne "slack")} {
            error "Incorrect worst/ignored query"
        }
        if {[lsearch $args -user_ignored]>=0} {
            if {$::mutant in {broad_reset partial_mask} || ($::mutant eq "partial_min" && $type eq "min")} {
                return ignored
            }
            return {}
        }
        if {[lsearch $args -no_report_unconstrained]<0} {error "ordinary audit included unconstrained paths"}
        set domain $::clock([file dirname $q])
        set paths {}
        foreach sink $d {
            if {$::mutant eq "all_unconstrained" || ($::mutant eq "min_lost" && $type eq "min" && $sink eq $affected)} {continue}
            if {$::mutant in {partial_clock partial_disabled} && $sink eq $affected} {continue}
            lappend paths group,$domain,$type,$sink
            if {[llength $paths]>=$limit} {break}
        }
        return $paths
    }
    set key $q,$d
    if {[info exists ::off($key)]} {return {}}
    if {$::mutant eq "masked" && [string first {h_job_reg[7]} $d]>=0} {return {}}
    if {$::mutant eq "shadowed" && [string first {h_job_reg[7]} $d]>=0} {set ::req($key) 8.0}
    if {![info exists ::req($key)]} {set ::req($key) 5.0}
    return $key
}
proc report_bus_skew {args} {return [expr {$::mutant eq "violated_skew" ? "Slack (VIOLATED)" : "Slack (MET)"}]}
source [file join [file dirname [info script]] opaque_objects.tcl]
opaque::install {get_cells get_pins get_clocks all_fanin all_fanout get_timing_paths} {get_property set_max_delay set_bus_skew set_false_path}
set groups 0
source $file
if {$groups!=22} {error "Expected exactly 22 bus skew constraints"}
if {$mutant in {legitimate_mode wrong_mode stale_receipt}} {
    set key [list [format {%s/s_release_reg[2]} $reset] u/bram_fixture/RSTREGARSTREG]
    dict set headcdc::mode_receipts $key [list RAMB36E2 RSTREGARSTREG DOA_REG 0 fixture:optional-output-register-disabled]
}
headcdc::verify
if {$bulk_queries!=12} {error "Reset fanout used $bulk_queries STA queries, expected 12"}
puts "FANOUT endpoints_per_domain=$fan_count scoped_worst_ignored_coverage_queries=$bulk_queries elapsed_ms=[expr {[clock milliseconds]-$begin_time}]"
