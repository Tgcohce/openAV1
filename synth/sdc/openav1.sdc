# ===========================================================================
# openav1.sdc — Timing constraints for OpenAV1 synthesis
# ===========================================================================
# Target: 50 MHz (20 ns period) — conservative starting point for SKY130
# ===========================================================================

# Clock definition
create_clock -name clk -period 20.0 [get_ports clk]

# Input delay: 25% of clock period
set_input_delay -clock clk 5.0 [all_inputs]

# Output delay: 25% of clock period
set_output_delay -clock clk 5.0 [all_outputs]

# Reset is asynchronous — don't time it
set_false_path -from [get_ports rst_n]
