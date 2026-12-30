# Built-in CDC Template: Standard DMUX Handshake (ctrl T_MIN + data bus T_BUS)
set _p_ctrl [get_pins -quiet -filter "${FILTER_SYNC_IN}" "${INST_HIER}*sync*/d*"]
if {[${SIZEOF} $_p_ctrl] > 0} {
    set_max_delay ${T_MIN} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_ctrl
}
set _p_data [get_cells -quiet -hier -filter "${FULL_NAME_ATTR} =~ ${INST_HIER}*data_hold_reg* && ${FILTER_SEQ}"]
if {[${SIZEOF} $_p_data] > 0} {
    set_max_delay ${T_BUS} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_data
}
unset -nocomplain _p_ctrl _p_data
