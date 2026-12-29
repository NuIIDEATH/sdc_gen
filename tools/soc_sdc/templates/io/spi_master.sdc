# Built-in IO Template: SPI Master (source-synchronous SCLK + MOSI/MISO/CS)
set_output_delay -clock [get_clocks ${VCLK}] -max 2.5 [get_ports [list ${PADS}]]
set_output_delay -clock [get_clocks ${VCLK}] -min 0.5 [get_ports [list ${PADS}]]
