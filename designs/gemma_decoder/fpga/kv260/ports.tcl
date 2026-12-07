# Plain Tcl so the same check runs in Vivado 2022.2 and in the offline smoke.
# Compares the declarations of the make_wrapper output with the frozen fabric ports.
proc verify_wrapper {source expected_file} {
    set f [open $source]; set text [read $f]; close $f
    regsub -all {/\*.*?\*/} $text {} text
    regsub -all {//[^\n]*} $text {} text
    if {![regexp {\mmodule\s+gemma_resident_wrapper\M} $text]} {
        error "expected Verilog gemma_resident_wrapper from make_wrapper"
    }
    set actual [dict create]
    set declaration {\m(input|output|inout)\s+(?:(?:wire|logic|reg)\s+)?(?:\[\s*(\d+)\s*:\s*(\d+)\s*\]\s*)?(\w+)\s*[,;)]}
    foreach {all io msb lsb name} [regexp -all -inline $declaration $text] {
        if {$msb ne "" && $lsb != 0} {error "non-zero least significant bit $name"}
        dict set actual $name [list $io [expr {$msb eq "" ? 1 : $msb+1}]]
    }
    set f [open $expected_file]; set rows [split [string trim [read $f]] "\n"]; close $f
    set expected [dict create]
    foreach row $rows {
        if {[llength $row]!=3} {error "malformed expected port row: $row"}
        dict set expected [lindex $row 0] [lrange $row 1 2]
    }
    set bad {}
    foreach name [lsort -unique [concat [dict keys $actual] [dict keys $expected]]] {
        set a [expr {[dict exists $actual $name] ? [dict get $actual $name] : "absent"}]
        set e [expr {[dict exists $expected $name] ? [dict get $expected $name] : "absent"}]
        if {$a ne $e} {lappend bad "$name expected {$e} generated {$a}"}
    }
    if {[llength $bad]} {error "generated BD ports differ: [join $bad {; }]"}
    if {[dict size $actual]==0} {error "no generated BD port declarations"}
    return "[dict size $actual] generated BD port declarations verified"
}
if {[info exists argv0] && [file tail $argv0] eq "ports.tcl"} {
    puts [verify_wrapper [lindex $argv 0] [lindex $argv 1]]
}
