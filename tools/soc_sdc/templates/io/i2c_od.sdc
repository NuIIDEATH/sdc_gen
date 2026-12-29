# Built-in IO Template: I2C Open-Drain (relaxed SDA/SCL budget)
set_input_delay -clock [get_clocks ${VCLK}] -max 5.0 [get_ports [list ${PADS}]]
set_input_delay -clock [get_clocks ${VCLK}] -min 0.0 [get_ports [list ${PADS}]]
set_output_delay -clock [get_clocks ${VCLK}] -max 5.0 [get_ports [list ${PADS}]]
set_output_delay -clock [get_clocks ${VCLK}] -min 0.0 [get_ports [list ${PADS}]]
