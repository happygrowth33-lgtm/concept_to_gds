# Applied on the mapped design before opt, re-audited after route. No global
# asynchronous clock group. All values are nanoseconds. Both MMCM clocks run.
namespace eval headcdc {
    variable bundles {}
    variable toggles {}
    variable memories {}
    variable declarations {}
    # Versioned, exact mapped endpoints reviewed against independent evidence.
    # The production candidate has no primitive-mode exclusions.
    variable mode_receipts {}
    variable used_receipts {}
    proc names {objects} {
        set result {}
        foreach obj $objects {
            set name [get_property NAME $obj]
            if {$name eq ""} {error "CDC object missing its hierarchical NAME"}
            lappend result $name
        }
        return [lsort -unique $result]
    }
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
        if {[llength $src]!=1 || [names $src] ne [names $expected]} {error "Unexpected producer of $d: $src expected $expected"}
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
        set cf [get_cells -quiet -hierarchical -filter {ORIG_REF_NAME =~ gemma_dual_reset* || REF_NAME =~ gemma_dual_reset*}]
        if {[llength $cf]!=1} {error "Expected one preserved common reset fence"}
        set parent [get_property NAME $cf]
        set source_sets {}
        foreach name {resetn head_resetn} {
            set start [all_fanin -flat -startpoints_only [get_pins ${parent}/$name]]
            if {![llength $start]} {error "Missing reset source $name"}
            lappend source_sets [names $start]
        }
        if {[lindex $source_sets 0] eq [lindex $source_sets 1]} {error "Reset inputs share identical origin"}
        set expected [lsort -unique [concat {*}$source_sets]]
        set scoped_clears {}
        foreach name {s_release h_release} {
            set bank [bank $parent $name 3]
            foreach ff $bank {
                if {![get_property ASYNC_REG $ff] || ![get_property DONT_TOUCH $ff]} {error "Unprotected reset synchronizer $ff"}
                set clear [pin $ff CLR]
                lappend scoped_clears $clear
                set actual [names [all_fanin -flat -startpoints_only $clear]]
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
                released_reset $final $parent
            }
        }
        # Start at the decoder boundary so a bypass around reset_fence appears.
        # Other PS reset users may share either raw source outside this hierarchy.
        set root [file dirname $parent]
        foreach name {resetn head_resetn} {
            set input [get_pins ${root}/$name]
            if {[llength $input]!=1} {error "Missing decoder reset input $name"}
            set sinks [scoped_sinks $input $root all]
            if {[names $sinks] ne [names $scoped_clears]} {error "Raw reset bypass or missing decoder CLR at $name"}
        }
    }
    proc scoped_sinks {source root arcs} {
        set result {}
        foreach endpoint [all_fanout -flat -endpoints_only -trace_arcs $arcs $source] {
            if {[get_property CLASS $endpoint] eq "pin" && [string first "${root}/" [get_property NAME $endpoint]]==0} {
                lappend result $endpoint
            }
        }
        return $result
    }
    proc active_sinks {release root} {
        variable mode_receipts
        variable used_receipts
        set source [pin $release Q]
        set active [scoped_sinks $source $root timing]
        set physical [scoped_sinks $source $root all]
        set active_set {}
        foreach name [names $active] {dict set active_set $name 1}
        foreach candidate $physical {
            set n [get_property NAME $candidate]
            if {[dict exists $active_set $n]} {dict unset active_set $n;continue}
            set key [list [get_property NAME $release] $n]
            if {![dict exists $mode_receipts $key]} {error "Unreviewed inactive decoder reset endpoint $n"}
            lassign [dict get $mode_receipts $key] ref pin_name property value evidence
            set cell [get_cells -of_objects $candidate]
            # UG573: RSTREGARSTREG acts on the optional port-A output register.
            # Its exact mapped primitive and register mode must match the receipt.
            if {[llength $cell]!=1 || $ref ne "RAMB36E2" || $pin_name ne "RSTREGARSTREG" ||
                $property ne "DOA_REG" || $value ne "0" || $evidence eq "" ||
                [get_property REF_PIN_NAME $candidate] ne $pin_name || [get_property REF_NAME $cell] ne $ref ||
                [get_property $property $cell] ne $value} {error "Primitive mode receipt mismatch at $n"}
            dict set used_receipts $key 1
            puts "HEAD_RESET reviewed inactive $n $ref $property=$value evidence=$evidence"
        }
        if {[dict size $active_set]} {error "Active reset endpoints missing from structural fanout: [dict keys $active_set]"}
        return $active
    }
    proc check_requirement {path launch_clock type endpoint} {
        set launch [get_property STARTPOINT_CLOCK $path]
        set capture [get_property ENDPOINT_CLOCK $path]
        set req [get_property REQUIREMENT $path]
        if {[llength $launch]!=1 || [llength $capture]!=1 || [names $launch] ne [names $launch_clock] ||
            ![string is double -strict $req] || !(abs($req)<1e30)} {error "Invalid decoder reset timing clocks/requirement"}
        if {[names $launch] ne [names $capture]} {
            # Logic using D/CE can legitimately enter the other related clock.
            # A physical FD* reset pin must use its local release synchronizer.
            if {[get_property REF_PIN_NAME $endpoint] in {R S CLR PRE} &&
                [string match FD* [get_property REF_NAME [get_cells -of_objects $endpoint]]]} {
                error "Wrong-domain decoder reset control $endpoint"
            }
            return
        }
        set period [get_property PERIOD $launch]
        set delta [expr {[get_property ENDPOINT_CLOCK_EDGE $path]-[get_property STARTPOINT_CLOCK_EDGE $path]}]
        if {$period<=0} {error "Invalid release clock period"}
        set phase [expr {fmod(fmod($delta,$period)+$period,$period)}]
        if {$phase<0.001 || $period-$phase<0.001} {
            set expected [expr {$type eq "max" ? $period : 0.0}]
        } else {
            set expected [expr {$type eq "max" ? $phase : $phase-$period}]
        }
        if {abs($req-$expected)>0.001} {error "Wrong ordinary decoder reset $type requirement $req expected $expected"}
    }
    proc released_reset {ff reset_parent} {
        set decoder [get_cells -hierarchical -filter {ORIG_REF_NAME =~ gemma_decoder_kv260* || REF_NAME =~ gemma_decoder_kv260*}]
        if {[llength $decoder]!=1} {error "Expected one downstream decoder"}
        set root [get_property NAME $decoder]
        if {[file dirname $reset_parent] ne $root} {error "Reset fence outside decoder $root"}
        set starts [pin $ff C]
        set launch_clock [get_clocks -of_objects $starts]
        set sinks [active_sinks $ff $root]
        set expected [names $sinks]
        set n [llength $expected]
        if {$n<1} {error "No structural reset consumers within decoder $root"}
        foreach type {max min} {
            set args [list -from $starts -to $sinks -delay_type $type]
            # UG835 2022.2 defines -user_ignored for false paths and clock groups.
            # Do this separately from the active worst-path check.
            if {[llength [get_timing_paths {*}$args -user_ignored -max_paths 1]]} {
                error "Ignored decoder reset $type path from $starts"
            }
            set worst [get_timing_paths {*}$args -no_report_unconstrained -sort_by slack -max_paths 1]
            if {[llength $worst]!=1} {error "Missing worst decoder reset $type path"}
            set slack [get_property SLACK $worst]
            if {![string is double -strict $slack] || !($slack>=0 && $slack<1e30)} {
                error "Nonfinite or negative decoder reset $type slack $slack"
            }
            # One bulk enumeration per analysis type. If a clock/arc disappears,
            # worst-path and ignored-path checks alone could silently miss a sink.
            set paths [get_timing_paths {*}$args -no_report_unconstrained -nworst 1 -max_paths $n]
            set timed {}
            foreach path $paths {
                if {[get_property EXCEPTION $path] ne ""} {error "Nonordinary decoder reset $type path $path"}
                set endpoint [get_property ENDPOINT_PIN $path]
                if {[llength $endpoint]!=1 || [get_property CLASS $endpoint] ne "pin"} {error "Timing path lacks a unique endpoint pin"}
                check_requirement $path $launch_clock $type $endpoint
                lappend timed [get_property NAME $endpoint]
            }
            if {[lsort -unique $timed] ne $expected} {
                error "Incomplete decoder reset $type endpoint coverage from $starts (expected $n, timed [llength [lsort -unique $timed]])"
            }
        }
        puts "HEAD_RESET checked $n downstream decoder endpoints with six STA queries"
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
        variable used_receipts
        variable mode_receipts
        set used_receipts {}
        reset_constraint 0
        if {[dict size $used_receipts]!=[dict size $mode_receipts]} {error "Stale or mis-scoped primitive mode receipt"}
        set skew [report_bus_skew -return_string]
        if {![regexp -nocase {\(MET\)} $skew] || [regexp -nocase {\(VIOLATED\)} $skew]} {
            error "Missing or violated routed bus-skew results"
        }
        puts "HEAD_CDC routed connectivity and active exception precedence checked for 447 crossing bits and four toggles"
    }
}
headcdc::apply
