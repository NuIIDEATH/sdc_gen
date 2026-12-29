# @crg_preamble_begin
set _crg_hp {}
set _crg_blk_hp {}
# @crg_preamble_end
# @crg_inst_begin top u_top_crg
set_case_analysis 1 [get_pins "${_crg_hp}u_top_crg/dft_scan_mode"] # stuckat_capture
set_case_analysis 1 [get_pins "${_crg_hp}u_top_crg/dft_scan_en"] # @dft_scan_en
# @crg_inst_end top
# @crg_inst_begin npu u_npu_sub/u_npu_crg
set_case_analysis 1 [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/dft_scan_mode"]
set_case_analysis 1 [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/dft_scan_en"] # @dft_scan_en
# @crg_inst_end npu
# @crg_inst_begin cpu u_cpu_sub/u_cluster0/u_cpu_crg
set_case_analysis 1 [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/dft_scan_mode"]
# @crg_inst_end cpu
# @crg_epilogue
unset -nocomplain _crg_hp _crg_blk_hp
