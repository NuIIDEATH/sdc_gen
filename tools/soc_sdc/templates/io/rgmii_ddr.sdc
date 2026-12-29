# Built-in IO Template: RGMII DDR (dual-edge -clock_fall + cross-edge false paths)
set_input_delay -clock [get_clocks ${VCLK}] -max 2.0 [get_ports [list ${PADS}]]
set_input_delay -clock [get_clocks ${VCLK}] -min 1.0 [get_ports [list ${PADS}]]
set_input_delay -clock [get_clocks ${VCLK}] -clock_fall -max 2.0 -add_delay [get_ports [list ${PADS}]]
set_input_delay -clock [get_clocks ${VCLK}] -clock_fall -min 1.0 -add_delay [get_ports [list ${PADS}]]
set_false_path -setup -rise_from [get_clocks ${VCLK}] -fall_to [get_clocks ${REF_CLK}]
set_false_path -setup -fall_from [get_clocks ${VCLK}] -rise_to [get_clocks ${REF_CLK}]
