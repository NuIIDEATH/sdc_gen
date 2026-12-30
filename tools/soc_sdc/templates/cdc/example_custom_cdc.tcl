# Example Custom CDC Template
# Placeholders injected at compile time:
#   ${INST_HIER}, ${SRC_CLK}, ${DST_CLK}, ${T_SRC}, ${T_DST}, ${T_MIN}, ${T_BUS}
#   ${OPT_MAX_DELAY}, ${FILTER_SYNC_IN}, ${FILTER_SEQ}, ${FULL_NAME_ATTR}, ${SIZEOF}
set _p_custom [get_pins -quiet -filter "${FILTER_SYNC_IN}" "${INST_HIER}*sync*/d*"]
if {[${SIZEOF} $_p_custom] > 0} {
    set_max_delay ${T_MIN} ${OPT_MAX_DELAY} -from [get_clocks ${SRC_CLK}] -to $_p_custom
}
unset -nocomplain _p_custom
