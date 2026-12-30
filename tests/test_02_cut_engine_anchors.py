"""Group 2: 4-anchor pruning, nested Cut Profiles, L2 ordering, and nested @crg_ext_root."""

from __future__ import annotations

from pathlib import Path

from soc_sdc.compiler import build_project
from soc_sdc.cut_engine import prune_and_split_crg_core_sdc
from soc_sdc.excel_io import parse_excel
from soc_sdc.model import DFT_MODES, CrgViewSnapshot

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_tapeout_mix_nested_pruning_and_l2_order(tmp_path: Path) -> None:
    spec_p = build_v2_fixture_workspace(tmp_path / "proj")
    spec = parse_excel(spec_p)
    out_dir = tmp_path / "out"
    res = build_project(spec, out_dir)

    mix = res.cuts["tapeout_mix"]
    assert "npu" in mix.pruned_crgs
    assert "cpu" not in mix.pruned_crgs
    assert "top" not in mix.pruned_crgs

    turbo_text = (
        out_dir / "synopsys" / "cuts" / "tapeout_mix" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    # NPU CRG path and domain completely gone from tapeout_mix
    assert "u_npu_sub/u_npu_crg" not in turbo_text
    assert "npu_pll_npu" not in turbo_text
    assert "npu__dom_pll_npu" not in turbo_text
    # CPU CRG survives
    assert "u_cpu_sub/u_cluster0/u_cpu_crg" in turbo_text
    # core0 internal exception & CLKEN pruned, cpu_sub shell interface exception kept
    assert "EX_CORE0_INT" not in turbo_text
    assert "LNK_CORE0_CLKEN" not in turbo_text
    assert "EX_CPU_SHELL" in turbo_text

    # Clock list excludes pruned NPU clocks
    cl_text = (
        out_dir
        / "synopsys"
        / "cuts"
        / "tapeout_mix"
        / "clock_lists"
        / "turbo_clocks.tcl"
    ).read_text(encoding="utf-8")
    assert "npu_pll_npu" not in cl_text
    assert "cpu_pll_cpu" in cl_text

    # All 5 DFT case files exclude pruned NPU CRG
    for dm in DFT_MODES:
        dt = (
            out_dir / "synopsys" / "cuts" / "tapeout_mix" / "dft" / f"case_{dm}.sdc"
        ).read_text(encoding="utf-8")
        assert "u_npu_sub/u_npu_crg" not in dt
        assert "u_cpu_sub/u_cluster0/u_cpu_crg" in dt

    # Verify all_rtl places CRG L2 CDC & surviving @crg_hw_req_cross STRICTLY AFTER Section 6
    rtl_text = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    idx_sec6 = rtl_text.index("# --- Section 6:")
    idx_sec7 = rtl_text.index("# --- Section 7:")
    idx_sync_top = rtl_text.index("u_sync_top/d_async")
    idx_cross = rtl_text.index("u_sync_npu_req/d_async")
    assert idx_sec6 < idx_sec7 < idx_sync_top
    assert idx_sec6 < idx_sec7 < idx_cross


def test_nested_ext_root_inside_crg_inst_pruned_and_kept() -> None:
    lines = [
        "# @crg_inst_begin cpu u_cpu_crg",
        "# @crg_ext_root_begin clk_cpu_ext",
        'create_clock -name clk_cpu_ext -period 10.0 [get_pins "u_cpu_crg/clk_cpu_ext"]',
        "# @crg_ext_root_end",
        "# @crg_inst_end cpu",
    ]
    view = CrgViewSnapshot(name="default")
    kept = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top",
        crg_hp="",
        pruned_crgs=set(),
        view=view,
        clock_inputs=[],
        strip_internal_anchors=True,
    )
    assert any("clk_cpu_ext" in ln for ln in kept.crg_body_lines)

    pruned = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top",
        crg_hp="",
        pruned_crgs={"cpu"},
        view=view,
        clock_inputs=[],
        strip_internal_anchors=True,
    )
    assert not any("clk_cpu_ext" in ln for ln in pruned.crg_body_lines)
