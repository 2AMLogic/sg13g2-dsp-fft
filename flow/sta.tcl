# SPDX-License-Identifier: Apache-2.0
# One propagated-clock STA session per corner on the routed database.
# flow/route.py sources this after setting cells, sram_view, macro, pdk, odb,
# spef and sdc, with every path relative to the run directory.
set ref $pdk/libs.ref
puts "Corner cells=$cells sram=$sram_view"
read_liberty $ref/sg13g2_stdcell/lib/sg13g2_stdcell_${cells}.lib
read_liberty $ref/sg13g2_sram/lib/${macro}_${sram_view}.lib
read_db $odb

# One extraction serves all three corners: the PDK ships a single nominal
# OpenRCX model. The routed database holds no density fill.
if {![file exists $spef]} {
    define_process_corner -ext_model_index 0 X
    extract_parasitics -ext_model_file $pdk/libs.tech/librelane/openrcx/IHP_rcx_patterns.rules
    write_spef $spef
}
read_spef $spef
read_sdc $sdc

proc section {name body} {
    puts "=== $name ==="
    if {[catch {uplevel 1 $body} message]} { puts "SECTION ERROR $name: $message" }
    puts "=== end $name ==="
}
section annotation { report_parasitic_annotation -report_unannotated }
section check_setup { check_setup -verbose }
section units { report_units }
foreach side {max min} {
    section worst_slack_$side { report_worst_slack -$side -digits 6 }
    section tns_$side { report_tns -$side -digits 6 }
    section path_$side {
        report_checks -path_delay $side -format full_clock_expanded -digits 6 -fields {slew cap fanout}
    }
    section violators_$side { report_check_types -${side}_delay -violators -format end -digits 6 -no_line_splits }
}
section unconstrained { report_checks -unconstrained -format end -group_path_count 100000 -digits 6 -no_line_splits }
foreach limit {max_slew max_capacitance max_fanout} {
    section $limit { report_check_types -$limit -violators -digits 6 -no_line_splits }
}
# Every Liberty pulse-width check on a clock pin, high and low, then the
# worst one in full.
section min_pulse_width { report_check_types -min_pulse_width -max_count 1000000 -digits 6 -no_line_splits }
section min_pulse_width_worst { report_check_types -min_pulse_width -verbose -digits 6 -no_line_splits }
# Clock sinks: every flip-flop CLK and both SRAM A_CLK pins must be clocked.
section clock_sinks {
    set sinks [all_registers -clock clk -clock_pins]
    puts "clock sinks: [llength $sinks]"
    puts "flop CLK pins: [llength [get_pins -hierarchical */CLK]]"
}
section clock_skew { report_clock_skew -setup -digits 6; report_clock_skew -hold -digits 6 }
section clock_latency { report_clock_latency -digits 6 }
# SRAM cycle time: rising and falling clock arrivals at both banks.
section sram_clock {
    foreach inst [get_cells -hierarchical -filter "ref_name == $macro"] {
        set name [get_full_name $inst]
        foreach pin {A_CLK A_BIST_CLK A_BIST_EN A_DLY A_MEN A_WEN A_REN} {
            puts "SRAM pin $name/$pin"
            report_arrival -digits 6 [get_pins $name/$pin]
        }
        report_checks -through [get_pins $name/A_CLK] -path_delay min_max -digits 6 -group_path_count 1
    }
}
section area { report_design_area }
puts "Timing reports complete for $cells"
