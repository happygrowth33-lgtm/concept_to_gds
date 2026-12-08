# The graph fixtures keep a private string-keyed database. Every object lookup
# below returns fresh handles, even for a previously queried object. Only
# get_property NAME/PATH/CLASS and the declared tool commands interpret them.
namespace eval opaque {
    variable sequence 0
    variable object
    proc fresh {name} {
        variable sequence;variable object
        set id @fixture_[incr sequence]
        set object($id) $name
        return $id
    }
    proc unpack {arg} {
        variable object
        if {[string first "@fixture_" $arg]<0} {return $arg}
        set raw {}
        foreach x $arg {
            if {![info exists object($x)]} {error "Misused typed object as a string: $x"}
            lappend raw $object($x)
        }
        # Preserve singleton strings including literal [bus indices].
        if {[llength $raw]==1} {return [lindex $raw 0]}
        return $raw
    }
    proc invoke {cmd makes args} {
        set raw {}
        foreach a $args {lappend raw [unpack $a]}
        set result [::opaque::raw_$cmd {*}$raw]
        if {!$makes} {return $result}
        set handles {}
        foreach name $result {lappend handles [fresh $name]}
        return $handles
    }
    proc install {objects values} {
        foreach cmd [concat $objects $values] {
            rename ::$cmd ::opaque::raw_$cmd
            interp alias {} ::$cmd {} ::opaque::invoke $cmd [expr {$cmd in $objects}]
        }
    }
}
