"""Group 4: HW_REQ dual-track, dynamic cross-CRG downgrade, vector single-bit expansion, same-domain skip."""

from __future__ import annotations

from pathlib import Path

from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_hw_req_same_block_dup_and_cross_downgrade(tmp_path: Path) -> None:
    spec_p = build_v2_fixture_workspace(
        tmp_path / "proj",
        extra_links=[
            [
                "LNK_DUP_SAME",
                "EXT_HW_REQ",
                "ALL",
                "INTERNAL",
                "top_crg_wrap",
                "hw_req_same_block",
                "pll_sys",
                "dave",
                "Duplicate same-block hw_req",
            ],
        ],
    )
    spec = parse_excel(spec_p)
    out_dir = tmp_path / "out"
    res = build_project(spec, out_dir)

    # Same-block resolved_in_crg=true duplicate triggers SOC-L06 WARN
    l06_warns = [
        i
        for i in res.lint_issues
        if i.code == "SOC-L06" and "hw_req_same_block" in i.message
    ]
    assert l06_warns, "Expected SOC-L06 WARN for duplicate same-block hw_req"

    # all_rtl keeps @crg_hw_req_cross and skips pre-filled EXT_HW_REQ
    rtl_text = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "u_sync_npu_req/d_async" in rtl_text
    assert "EXT_HW_REQ 'hw_req_npu_to_top'" not in rtl_text

    # tapeout_mix prunes npu -> dynamically downgrades hw_req_npu_to_top and activates pre-filled ASYNC waiver
    mix = res.cuts["tapeout_mix"]
    assert any(
        d["port"] == "hw_req_npu_to_top" for d in mix.dynamically_downgraded_hw_reqs
    )
    mix_text = (
        out_dir / "synopsys" / "cuts" / "tapeout_mix" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "u_sync_npu_req/d_async" not in mix_text
    assert "EXT_HW_REQ 'hw_req_npu_to_top' explicitly marked ASYNC" in mix_text


def test_hw_req_vector_single_bit_expansion(tmp_path: Path) -> None:
    spec = parse_excel(build_v2_fixture_workspace(tmp_path / "proj"))
    out_dir = tmp_path / "out"
    build_project(spec, out_dir)
    sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")

    # Exact bit_index=3 expansion; forbid broad wildcards
    assert r"gen_sync_bit\[3\]/sync_ff0_q_reg*" in sdc
    assert r"gen_sync_bit\[3\].sync_ff0_q_reg*" in sdc
    assert r"gen_sync_bit\[3\]/gen_rst*/u_sync_cell" in sdc
    assert r"gen_sync_bit\[3\].gen_rst*.u_sync_cell" in sdc
    assert r"d_async\[3\]" in sdc
    assert "d_async[*]" not in sdc
    assert "gen_sync_bit*" not in sdc


def test_hw_req_same_domain_skipped(tmp_path: Path) -> None:
    spec = parse_excel(
        build_v2_fixture_workspace(tmp_path / "proj", same_domain_ext_hw=True)
    )
    out_dir = tmp_path / "out"
    build_project(spec, out_dir)
    sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert (
        "# Retain synchronous setup on mixed/same-domain EXT_HW_REQ: hw_req_ext_phy_vec"
        in sdc
    )
