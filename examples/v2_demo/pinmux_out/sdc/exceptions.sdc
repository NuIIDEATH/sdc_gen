# @pinmux_preamble_begin
set _pmx_hp {}
set _pmx_padring u_padring
# @pinmux_preamble_end
set_false_path -through [get_pins "${_pmx_hp}u_pinmux_ctrl/static_cfg*"]
# @pinmux_epilogue
unset -nocomplain _pmx_hp _pmx_padring
