# @crg_preamble_begin
set _crg_hp {}
set _crg_blk_hp {}
# @crg_preamble_end

# @crg_ext_root_begin clk_ext_ref
create_clock -name clk_ext_ref -period 25.0000 -waveform {0.0000 12.5000} [get_pins "${_crg_hp}u_top_crg/clk_ext_ref"]
# @crg_ext_root_end

# @crg_shared_root_begin osc_24m
create_clock -name osc_24m -period 41.6667 -waveform {0.0000 20.8333} [get_pins [list "${_crg_hp}u_top_crg/osc_24m" "${_crg_hp}u_aon_crg/osc_24m" "${_crg_hp}u_npu_sub/u_npu_crg/osc_24m"]]
# @crg_shared_root_end

# @crg_inst_begin top u_top_crg
set_case_analysis 0 [get_pins "${_crg_hp}u_top_crg/dft_scan_mode"]
create_clock -name pll_sys -period 5.0000 -waveform {0.0000 2.5000} [get_pins "${_crg_hp}u_top_crg/pll_sys"]
create_generated_clock -name clk_axi_fab -source [get_pins "${_crg_hp}u_top_crg/pll_sys"] -master_clock [get_clocks pll_sys] -divide_by 2 -add [get_pins "${_crg_hp}u_top_crg/u_clk_tree/u_clk_axi_fab/clk_out"]
# 5. Layer 2 Internal Synchronizer & Shadow Bus Delays (top)
set _sync_cell [get_pins -quiet -filter "pin_direction == in && is_clock_pin == false" "${_crg_hp}u_top_crg/u_clk_tree/u_sync_top/d_async"]
if {[sizeof_collection $_sync_cell] > 0} {
    set_max_delay 5.0000 -ignore_clock_latency -to $_sync_cell
}
unset -nocomplain _sync_cell
# 6. Optional Backend Signoff Review Templates (top)
# @crg_inst_end top

# @crg_inst_begin aon u_aon_crg
set_case_analysis 0 [get_pins "${_crg_hp}u_aon_crg/dft_scan_mode"]
create_clock -name osc_32k -period 30517.5781 -waveform {0.0000 15258.7891} [get_pins "${_crg_hp}u_aon_crg/osc_32k"]
# @crg_inst_end aon

# @crg_inst_begin peri u_peri_crg
set_case_analysis 0 [get_pins "${_crg_hp}u_peri_crg/dft_scan_mode"]
create_generated_clock -name peri_clk_spi0 -source [get_pins "${_crg_hp}u_top_crg/pll_sys"] -master_clock [get_clocks pll_sys] -divide_by 4 -add [get_pins "${_crg_hp}u_peri_crg/u_clk_tree/u_spi0/clk_out"]
# @crg_inst_end peri

# @crg_inst_begin cpu u_cpu_sub/u_cluster0/u_cpu_crg
set_case_analysis 0 [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/dft_scan_mode"]
# @crg_ext_root_begin clk_cpu_aux
create_clock -name clk_cpu_aux -period 10.0000 -waveform {0.0000 5.0000} [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/clk_cpu_aux"]
# @crg_ext_root_end
create_clock -name cpu_pll_cpu -period 4.0000 -waveform {0.0000 2.0000} [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/pll_cpu"]
create_generated_clock -name cpu_clk_dbg -source [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/pll_cpu"] -master_clock [get_clocks cpu_pll_cpu] -divide_by 2 -add [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/u_clk_tree/u_dbg/clk_out"]
# @crg_inst_end cpu

# @crg_inst_begin npu u_npu_sub/u_npu_crg
set_case_analysis 0 [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/dft_scan_mode"]
create_clock -name npu_pll_npu -period 6.0000 -waveform {0.0000 3.0000} [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/pll_npu"]
create_generated_clock -name npu_clk_npu_bus -source [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/pll_npu"] -master_clock [get_clocks npu_pll_npu] -divide_by 2 -add [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/u_clk_tree/u_bus/clk_out"]
# @crg_inst_end npu

# @crg_hw_req_cross_begin top npu hw_req_npu_to_top
set_max_delay 5.0000 -ignore_clock_latency -from [get_clocks npu_clk_npu_bus] -to [get_pins -quiet "${_crg_hp}u_top_crg/u_clk_tree/u_sync_npu_req/d_async"]
# @crg_hw_req_cross_end top npu hw_req_npu_to_top

# @crg_epilogue
unset -nocomplain _crg_hp _crg_blk_hp
