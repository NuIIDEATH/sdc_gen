# Built-in CDC Template: AXI4 Async Bridge (AW/W/B/AR/R Gray pointers & payload)
set _p_axi_ptr [get_pins -quiet -filter "${FILTER_SYNC_IN}" "${INST_HIER}*gray_sync*/d*"]
if {[${SIZEOF} $_p_axi_ptr] > 0} {
    set_max_delay ${T_MIN} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_axi_ptr
}
set _p_axi_bus [get_cells -quiet -hier -filter "${FULL_NAME_ATTR} =~ ${INST_HIER}*axi_fifo*mem* && ${FILTER_SEQ}"]
if {[${SIZEOF} $_p_axi_bus] > 0} {
    set_max_delay ${T_BUS} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_axi_bus
}
unset -nocomplain _p_axi_ptr _p_axi_bus
