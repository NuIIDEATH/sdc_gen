# @pinmux_preamble_begin
set _pmx_hp {}
set _pmx_padring u_padring
# @pinmux_preamble_end
set_case_analysis 1 [get_pins "${_pmx_hp}${_pmx_padring}/dft_mode"]
# @pinmux_epilogue
unset -nocomplain _pmx_hp _pmx_padring
