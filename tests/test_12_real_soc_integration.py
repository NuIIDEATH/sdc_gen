"""Group 12: Live multi-tool real-SoC E2E test (real soc_crg v2.2.2 + pinmux_gen v1.4.0 + soc_sdc v2.0)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from soc_sdc.model import DFT_MODES, DIALECTS
from soc_sdc.verifier import (
    verify_audit_self_check,
    verify_physical_stage,
    verify_static_sdc,
)

from examples.real_soc_sim.run_real_soc_sim import build_real_soc_simulation

UPSTREAM_ROOT = (
    Path(__file__).resolve().parent.parent / "examples" / "real_soc_sim" / "upstream"
)


@pytest.mark.skipif(
    not (
        UPSTREAM_ROOT
        / "crg_out"
        / "soc_overview"
        / "sdc"
        / "soc_full_sdc_manifest.yaml"
    ).is_file()
    or not (
        UPSTREAM_ROOT / "pinmux_out" / "manifest" / "pinmux_manifest.yaml"
    ).is_file(),
    reason="Live upstream artifacts not present",
)
def test_real_soc_full_feature_integration_all_dialects_cuts_modes_and_tclsh(
    tmp_path: Path,
) -> None:
    results = build_real_soc_simulation(tmp_path / "sim", UPSTREAM_ROOT)
    top = results["chip_top"]

    # 1. Strict lint: ZERO errors
    errors = [i for i in top.lint_issues if i.severity == "ERROR"]
    assert not errors, (
        f"Strict lint errors on real SoC: {[e.format_line() for e in errors]}"
    )
    assert any(i.code == "SOC-DFT-INFO" for i in top.lint_issues)

    # 2. Manifest v2.0 checks across all 4 cuts (all_rtl, all_etm, tapeout_mix, cpu_etm_adhoc)
    mf = yaml.safe_load(top.manifest_path.read_text(encoding="utf-8"))
    assert mf["schema_version"] == "2.0"
    assert set(mf["cuts"].keys()) == {
        "all_rtl",
        "all_etm",
        "tapeout_mix",
        "cpu_etm_adhoc",
    }

    # 3. Cut pruning verification on live 5-CRG soc_full
    assert mf["cuts"]["all_rtl"]["pruned_crgs"] == []
    assert set(mf["cuts"]["all_etm"]["pruned_crgs"]) == {
        "cpu_cluster0",
        "cpu_cluster1",
        "npu",
        "peri",
    }
    assert mf["cuts"]["tapeout_mix"]["pruned_crgs"] == ["npu"]
    assert set(mf["cuts"]["cpu_etm_adhoc"]["pruned_crgs"]) == {
        "cpu_cluster0",
        "cpu_cluster1",
    }

    out_dir = top.out_dir

    # 4. Inspect tapeout_mix TURBO (Synopsys):
    # - NPU CRG & NPU clocks completely pruned
    # - peri_sub=ilm keeps EX_PERI_IF_01, drops LNK_PERI_CLKEN (INTERNAL)
    # - cpu_sub=rtl keeps cpu_cluster0/1 CRGs, EX_CPU_SHELL_IF, LNK_C1_CLKEN, clk_l3_bist
    # - core0=etm drops LNK_C0_CLKEN, EX_CORE0_CSR, core_fuse RAW_IP
    mix_syn = (
        out_dir / "synopsys" / "cuts" / "tapeout_mix" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "u_npu_sub/u_npu_crg" not in mix_syn
    assert "npu_pll_npu" not in mix_syn
    assert "npu__dom_pll_npu" not in mix_syn
    assert "EX_NPU_MAC_CSR" not in mix_syn
    assert "EX_PERI_IF_01" in mix_syn
    assert "LNK_PERI_CLKEN" not in mix_syn
    assert "u_cpu_sub/u_cluster0/u_cpu_crg" in mix_syn
    assert "u_cpu_sub/u_cluster1/u_cpu_crg" in mix_syn
    assert "EX_CPU_SHELL_IF" in mix_syn
    assert "LNK_C1_CLKEN" in mix_syn
    assert (
        'create_clock -name clk_l3_bist -period 4.0000 -waveform {0.0000 2.0000} [get_pins "u_cpu_sub/u_l3_pll/clk_bist_out"]'
        in mix_syn
    )
    assert "LNK_C0_CLKEN" not in mix_syn
    assert "EX_CORE0_CSR" not in mix_syn
    assert "u_core_fuse" not in mix_syn

    # 5. Inspect all_rtl TURBO:
    # - Real Pinmux v1.4.0 static expansion (zero ${_pmx_*}, literal u_pinmux/)
    # - Real Pinmux in_muxes UART0_RX -> PAD_UART0_RX
    # - Real SYS_SYNC derived clock from real soc_crg generated clock clk_sys_div4
    # - Real vector EXT_HW_REQ bit_index=0 (top) & bit_index=1 (cpu_cluster0/1)
    # - Real CLKEN MCP (ratio 3 on cpu_cluster0/1, ratio 2 on peri)
    # - Real CRG L2 CDC strictly AFTER Section 6
    # - Real top async reset por_rst_n in Section 9
    rtl_syn = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "u_pinmux/*/cfg_in_mux_uart0_rx_sel" in rtl_syn
    assert "${_pmx_" not in rtl_syn
    assert "${_crg_" not in rtl_syn
    assert "PAD_UART0_RX" in rtl_syn
    assert "create_generated_clock -name clk_io_IF_QSPI_DATA" in rtl_syn
    assert (
        '-source [get_pins "u_top_crg/u_clk_tree/u_anchor_clk_sys_div4/clk_out"]'
        in rtl_syn
    )
    assert "set_output_delay -clock [get_clocks clk_io_IF_QSPI_DATA]" in rtl_syn
    assert r"gen_sync_bit\[0\]/sync_ff0_q_reg*" in rtl_syn
    assert r"gen_sync_bit\[1\]/sync_ff0_q_reg*" in rtl_syn
    assert "LNK_C0_CLKEN" in rtl_syn
    assert "LNK_PERI_CLKEN" in rtl_syn
    assert "CDC_TOP_ADB400" in rtl_syn
    assert "EX_TOP_EFUSE_01" in rtl_syn
    assert "set_false_path -from [get_ports por_rst_n]" in rtl_syn
    # Rebased RAW_IP SDCs from SUBSYS handoffs must actually inline (zero missing-file warnings!)
    assert "RAW_IP SDC file not found" not in rtl_syn
    assert '"u_cpu_sub/u_cluster0/u_core0/u_core_fuse/u_fuse_lat/lat_reg*"' in rtl_syn
    assert r'"u_peri_sub/u_gmac/u_gmac_csr/cfg_q\[0\]"' in rtl_syn
    # EXT_HW_REQ uses single clean -through $_data -to $_sync_pins (not terminal -to $_data)
    assert "-through $_ext_hw_data_1 -to $_ext_hw_pin_1" in rtl_syn
    assert (
        rtl_syn.index("# --- Section 6:")
        < rtl_syn.index("# --- Section 7:")
        < rtl_syn.index("# 7.1 Surviving CRG Internal CDC")
    )

    # 6. Verify Pinmux DFT SCAN case (uppercase 'SCAN' in live pinmux_manifest.yaml) IS inlined into all 5 DFT case files,
    #    AND dft_no_scan_en=TRUE stripped all ;# @dft_scan_en lines, AND zero clocks in case_*.sdc
    for dm in DFT_MODES:
        dft_txt = (
            out_dir / "synopsys" / "cuts" / "tapeout_mix" / "dft" / f"case_{dm}.sdc"
        ).read_text(encoding="utf-8")
        assert (
            'set_case_analysis 1 [get_pins -quiet "u_pinmux/*/dft_scan_mode"]'
            in dft_txt
        )
        assert "u_npu_sub/u_npu_crg" not in dft_txt
        assert "dft_scan_en" not in dft_txt
        non_comment = "\n".join(
            ln for ln in dft_txt.splitlines() if not ln.lstrip().startswith("#")
        )
        assert "create_clock " not in non_comment
        assert "set_clock_groups " not in non_comment

    # 7. Zero runtime tokens across ALL emitted .sdc files (all 3 dialects x 4 cuts x (4 func + 10 dft))
    all_sdcs = list(out_dir.rglob("*.sdc"))
    assert len(all_sdcs) == 3 * 4 * (4 + 5 + 5)  # 168 static SDC files!
    for sdc_p in all_sdcs:
        txt = sdc_p.read_text(encoding="utf-8")
        assert not re.search(
            r"(?m)^\s*(?:proc|switch|foreach|current_instance)\b", txt
        ), f"Dynamic token in {sdc_p}"
        assert "::SOC_" not in txt and "::CRG_" not in txt and "$_view" not in txt
        assert not re.search(
            r"#\s*@crg_(?:inst|ext_root|shared_root|hw_req_cross)_begin\b", txt
        )

    # 8. Verify ALL 3 dialects' TURBO & LP func SDCs, DFT case & basic_clks, physical stages, and audit self-check in tclsh!
    for d in DIALECTS:
        for cut in ("all_rtl", "tapeout_mix", "all_etm"):
            for m in ("lp", "turbo"):
                vr = verify_static_sdc(
                    out_dir / d / "cuts" / cut / "modes" / f"func_{m}.sdc"
                )
                assert vr.ok, f"{d}/{cut}/func_{m}.sdc failed tclsh: {vr.errors}"
        for dm in DFT_MODES:
            assert verify_static_sdc(
                out_dir / d / "cuts" / "tapeout_mix" / "dft" / f"case_{dm}.sdc"
            ).ok
            assert verify_static_sdc(
                out_dir / d / "cuts" / "tapeout_mix" / "dft" / f"basic_clks_{dm}.sdc"
            ).ok

    # Physical post_cts strictly excludes all virtual clocks (vclk_async_io, vclk_clk_sys_div4, vclk_ext_jtag)
    cl_p = (
        out_dir
        / "synopsys"
        / "cuts"
        / "tapeout_mix"
        / "clock_lists"
        / "turbo_clocks.tcl"
    )
    post_res = verify_physical_stage(top.physical_paths["post_cts"], cl_p)
    assert post_res.ok, post_res.errors
    assert "pll_sys" in post_res.propagated_clocks
    assert "vclk_async_io" not in post_res.propagated_clocks
    assert "vclk_ext_jtag" not in post_res.propagated_clocks
    assert "vclk_clk_sys_div4" not in post_res.propagated_clocks
    assert "npu_pll_npu" not in post_res.propagated_clocks

    # Audit self-check PASS on complete mock netlist, FAIL with ERROR [SOC-AUDIT-EMPTY] when 1 target removed
    audit_tcl = out_dir / "audit" / "pt_tempus_self_check_all_rtl_turbo.tcl"
    assert verify_audit_self_check(audit_tcl).ok
    bad_aud = verify_audit_self_check(audit_tcl, missing_pattern="u_boot_rom/strap_reg")
    assert not bad_aud.ok
    assert "ERROR [SOC-AUDIT-EMPTY]" in bad_aud.output
