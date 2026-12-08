# Applied on the mapped design before opt, re-audited after route. No global
# asynchronous clock group. All values are nanoseconds. Both MMCM clocks run.
namespace eval headcdc {
    variable bundles {}
    variable toggles {}
    variable memories {}
    variable declarations {}
    variable reset_chains {}
    proc cells {parent leaf} {
        # Parent names may contain generate indices with square brackets.
        set hits {}
        foreach c [get_cells -quiet -hierarchical -filter "NAME =~ */${leaf}*"] {
            set name [get_property NAME $c]
            if {[string first "${parent}/${leaf}" $name]==0} {lappend hits $c}
        }
        if {![llength $hits]} {error "Missing CDC cell ${parent}/${leaf}"}
        return $hits
    }
    proc bank {parent stem width} {
        variable declarations
        dict set declarations [list $parent $stem $width] 1
        set name "${stem}_reg"
        set hits [cells $parent $name]
        if {[llength $hits]!=$width} {error "Wrong width or replica for $parent/$name: expected $width found [llength $hits]"}
        set bits {}
        foreach c $hits {
            set tail [file tail [get_property NAME $c]]
            if {$width==1 && $tail eq $name} {set i 0} elseif {
                ![regexp {^([[:alnum:]_]+)\[([0-9]+)\]$} $tail -> base i] || $base ne $name
            } {error "Renamed or duplicate endpoint $c"}
            if {[dict exists $bits $i]} {error "Duplicate bit $i of $name"}
            dict set bits $i $c
        }
        set ordered {}
        for {set i 0} {$i<$width} {incr i} {lappend ordered [dict get $bits $i]}
        return $ordered
    }
    proc pin {cell name} {
        set pins [get_pins -quiet -of_objects $cell -filter "REF_PIN_NAME == $name"]
        if {[llength $pins]!=1} {error "Missing or duplicate $name pin of $cell"}
        return [lindex $pins 0]
    }
    proc connected {q d} {
        set points [all_fanin -flat -startpoints_only $d]
        set expected [get_cells -quiet -of_objects $q]
        if {[llength $expected]!=1 || [llength $points]!=1 || [get_property CLASS $points] ne "pin"} {
            error "Unexpected producer of $d: $points expected only $expected"
        }
        set src [get_cells -quiet -of_objects $points]
        if {[llength $src]!=1 || $src ne $expected} {error "Unexpected producer of $d: $src expected $expected"}
    }
    proc check_path {q d requirement} {
        set paths [get_timing_paths -quiet -from $q -to $d -delay_type max -max_paths 1]
        if {[llength $paths]!=1} {error "No active timing path from $q to $d; inspect exception precedence"}
        set path [lindex $paths 0]
        if {$requirement>0 && abs([get_property REQUIREMENT $path]-$requirement)>0.001} {
            error "Expected ${requirement}ns max-delay on $q to $d; actual [get_property REQUIREMENT $path]"
        }
        if {[get_property SLACK $path]<0} {error "Violated active path $q to $d: [get_property SLACK $path]"}
    }
    proc bundle {from to max skew} {
        variable bundles
        lappend bundles [list $from $to $max]
        set_max_delay -datapath_only -from $from -to $to $max
        set_bus_skew -from $from -to $to $skew
    }
    proc reset_constraint {apply} {
        variable reset_chains
        set cf [get_cells -quiet -hierarchical -filter {ORIG_REF_NAME =~ gemma_dual_reset* || REF_NAME =~ gemma_dual_reset*}]
        if {[llength $cf]!=1} {error "Expected one preserved common reset fence"}
        set parent [get_property NAME $cf]
        set source_sets {}
        foreach name {resetn head_resetn} {
            set start [all_fanin -flat -startpoints_only [get_pins ${parent}/$name]]
            if {![llength $start]} {error "Missing reset source $name"}
            lappend source_sets [lsort -unique $start]
        }
        if {[lindex $source_sets 0] eq [lindex $source_sets 1]} {error "Reset inputs share identical origin"}
        set expected [lsort -unique [concat {*}$source_sets]]
        foreach name {s_release h_release} {
            set bank [bank $parent $name 3]
            foreach ff $bank {
                if {![get_property ASYNC_REG $ff] || ![get_property DONT_TOUCH $ff]} {error "Unprotected reset synchronizer $ff"}
                set clear [pin $ff CLR]
                set actual [lsort -unique [all_fanin -flat -startpoints_only $clear]]
                if {$actual ne $expected} {error "Wrong reset clear fanin $clear: $actual"}
                if {$apply} {
                    set_false_path -to $clear
                } else {
                    if {[llength [get_timing_paths -quiet -to $clear -delay_type max -max_paths 1]] ||
                        ![llength [get_timing_paths -quiet -user_ignored -to $clear -delay_type max -max_paths 1]]} {
                        error "Scoped async clear exception missing on $clear"
                    }
                }
            }
            foreach index {1 2} {
                set s [lindex $bank [expr {$index-1}]];set t [lindex $bank $index]
                connected [pin $s Q] [pin $t D]
                if {!$apply} {ordinary [pin $s C] [pin $t D]}
            }
            if {!$apply} {
                set final [lindex $bank 2]
                set sinks [all_fanout -flat -endpoints_only [pin $final Q]]
                set count 0
                foreach d $sinks {
                    if {[get_property CLASS $d] ne "pin"} {continue}
                    ordinary [pin $final C] $d
                    incr count
                }
                if {$count==0} {error "No timed consumer of released reset $final"}
            }
        }
    }
    proc ordinary {c d} {
        foreach type {max min} {
            set p [get_timing_paths -quiet -from $c -to $d -delay_type $type -max_paths 1]
            if {[llength $p]!=1 || [get_property SLACK $p]<0} {error "Untimed/violated ordinary reset $type path $c -> $d"}
        }
    }
    proc apply {} {
        variable toggles
        variable memories
        set heads [get_cells -quiet -hierarchical -filter {ORIG_REF_NAME =~ gemma_clocked_resident_head* || REF_NAME =~ gemma_clocked_resident_head*}]
        if {[llength $heads]!=1} {error "Expected one clocked head"}
        set head [get_property NAME [lindex $heads 0]]
        set bridge $head/bridge
        bundle [bank $bridge cmd_hold 242] [bank $head h_job 242] 5.0 5.0
        bundle [bank $bridge retire_hold 125] [bank $head s_result 125] 5.0 5.0
        foreach {launch first second} {s_req h_req_m h_req_s h_ack s_ack_m s_ack_s h_rreq s_rreq_m s_rreq_s s_rack h_rack_m h_rack_s} {
            set src [bank $bridge $launch 1]
            set meta [bank $bridge $first 1]
            set sync [bank $bridge $second 1]
            set_false_path -from [pin $src C] -to [pin $meta D]
            lappend toggles [list $src $meta $sync]
        }
        set fifos [get_cells -quiet -hierarchical -filter {ORIG_REF_NAME =~ gemma_clock_fifo* || REF_NAME =~ gemma_clock_fifo*}]
        if {[llength $fifos]!=10} {error "Expected five channel FIFOs on each of HP0 and HP2"}
        foreach cell $fifos {
            set f [get_property NAME $cell]
            foreach p {wr rd} {
                set launch [bank $f ${p}_gray 4]
                set meta [bank $f ${p}_meta 4]
                bundle $launch $meta 5.0 3.5
            }
            # Payload launches from the WR domain.
            set src [get_clocks -of_objects [pin [lindex [bank $f wr_gray 4] 0] C]]
            if {[llength $src]!=1} {error "Missing FIFO write clock $f"}
            set dest [cells $f m_data_reg]
            set_max_delay -datapath_only -from $src -to $dest 5.0
            lappend memories [list $src $dest]
        }
        reset_constraint 1
        puts "HEAD_CDC constraints applied on 367 bundled data bits, 80 Gray bits, four control toggles and ten FIFO payloads"
    }
    proc verify {} {
        variable bundles
        variable toggles
        variable memories
        variable declarations
        foreach tuple [dict keys $declarations] {bank {*}$tuple}
        set count 0
        foreach entry $bundles {
            lassign $entry from to max
            foreach s $from t $to {
                set q [pin $s Q];set d [pin $t D]
                connected $q $d
                check_path [pin $s C] $d $max
                incr count
            }
        }
        if {$count!=447} {error "Expected 447 individually timed crossing bits, found $count"}
        foreach entry $toggles {
            lassign $entry src meta sync
            connected [pin $src Q] [pin $meta D]
            connected [pin $meta Q] [pin $sync D]
            if {[llength [get_timing_paths -quiet -from [pin $src C] -to [pin $meta D] -max_paths 1]]} {
                error "Missing first-stage-only exception $src -> $meta"
            }
            check_path [pin $meta C] [pin $sync D] 0
        }
        foreach entry $memories {
            lassign $entry src dest
            foreach r $dest {check_path $src [pin $r D] 5.0}
        }
        reset_constraint 0
        set skew [report_bus_skew -return_string]
        if {![regexp -nocase {\(MET\)} $skew] || [regexp -nocase {\(VIOLATED\)} $skew]} {
            error "Missing or violated routed bus-skew results"
        }
        puts "HEAD_CDC routed connectivity and active exception precedence checked for 447 crossing bits and four toggles"
    }
}
headcdc::apply
