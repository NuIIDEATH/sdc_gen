# Built-in CDC Template: Standard Async FIFO (Gray-code pointers + memory/flag bus)
set _p_wr_to_rd [get_pins -quiet -filter "${FILTER_SYNC_IN}" "${INST_HIER}*rd_sync*/d*"]
if {[${SIZEOF} $_p_wr_to_rd] > 0} {
    set_max_delay ${T_MIN} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_wr_to_rd
}
set _p_rd_to_wr [get_pins -quiet -filter "${FILTER_SYNC_IN}" "${INST_HIER}*wr_sync*/d*"]
if {[${SIZEOF} $_p_rd_to_wr] > 0} {
    set_max_delay ${T_MIN} ${OPT_MAX_DELAY} -from [get_clocks ${DST_CLK}] -to $_p_rd_to_wr
}
set _p_mem_bus [get_cells -quiet -hier -filter "${FULL_NAME_ATTR} =~ ${INST_HIER}*mem_reg* && ${FILTER_SEQ}"]
if {[${SIZEOF} $_p_mem_bus] > 0} {
    set_max_delay ${T_BUS} ${OPT_MAX_DELAY} -from $_p_mem_bus -to [get_clocks ${DST_CLK}]
}
unset -nocomplain _p_wr_to_rd _p_rd_to_wr _p_mem_bus
