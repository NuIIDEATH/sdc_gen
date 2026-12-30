# Built-in CDC Template: ARM ADB-400 Async Bridge
set _p_adb_ptr [get_pins -quiet -filter "${FILTER_SYNC_IN}" "${INST_HIER}*ptr_sync*/d*"]
if {[${SIZEOF} $_p_adb_ptr] > 0} {
    set_max_delay ${T_MIN} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_adb_ptr
}
set _p_adb_pay [get_cells -quiet -hier -filter "${FULL_NAME_ATTR} =~ ${INST_HIER}*payload_reg* && ${FILTER_SEQ}"]
if {[${SIZEOF} $_p_adb_pay] > 0} {
    set_max_delay ${T_BUS} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_adb_pay
}
unset -nocomplain _p_adb_ptr _p_adb_pay
