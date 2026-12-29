# @pinmux_preamble_begin
set _pmx_hp {}
set _pmx_padring u_padring
# @pinmux_preamble_end
set_case_analysis 0 [get_pins "${_pmx_hp}${_pmx_padring}/sel_func"]
# @pinmux_epilogue_begin
unset -nocomplain _pmx_hp _pmx_padring
# @pinmux_epilogue_end
