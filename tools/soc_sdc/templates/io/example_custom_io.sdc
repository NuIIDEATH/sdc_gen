# Example Custom IO Template
# Placeholders: ${REF_CLK}, ${VCLK}, ${PADS}, ${DERIVED_CLK_PAD}, ${T_SRC}, ${T_DST}
set_input_delay -clock [get_clocks ${VCLK}] -max 2.0 [get_ports [list ${PADS}]]
set_input_delay -clock [get_clocks ${VCLK}] -min 0.2 [get_ports [list ${PADS}]]
