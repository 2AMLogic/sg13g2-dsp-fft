# Standalone signoff constraints for dsp_chain (spec/target-spec.md, "Timing").
# Units follow the SG13G2 Liberty files: ns and pF.
create_clock -name clk -period 10.0 -waveform {0.0 5.0} [get_ports clk]
set_clock_uncertainty -setup 0.20 [get_clocks clk]
set_clock_uncertainty -hold 0.05 [get_clocks clk]
set_input_delay 2.0 -clock clk [all_inputs -no_clocks]
set_output_delay 2.0 -clock clk [all_outputs]
# 0.05 ns rise and fall at every input, the source clock included.
set_input_transition 0.05 [all_inputs]
# 0.30 pF external load per output, added to the extracted wire capacitance.
set_load -pin_load 0.30 [all_outputs]
set_propagated_clock [get_clocks clk]
