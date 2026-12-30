"""Group 7: tclsh safe-interp verification across 3 dialects, stage_post_cts, and audit self-check."""

from __future__ import annotations

from pathlib import Path

from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel
from soc_sdc.model import DFT_MODES, DIALECTS
from soc_sdc.verifier import (
    verify_audit_self_check,
    verify_physical_stage,
    verify_static_sdc,
)

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_tcl_verifier_all_dialects_and_physical_and_audit(tmp_path: Path) -> None:
    spec = parse_excel(build_v2_fixture_workspace(tmp_path / "proj"))
    out_dir = tmp_path / "out"
    res = build_project(spec, out_dir)

    # 1. Verify all 3 dialects' func & DFT SDCs in tclsh safe interp
    for d in DIALECTS:
        func_sdc = out_dir / d / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
        vr = verify_static_sdc(func_sdc)
        assert vr.ok, f"{func_sdc} failed tclsh verify: {vr.errors}"
        for dm in DFT_MODES:
            dsdc = out_dir / d / "cuts" / "all_rtl" / "dft" / f"case_{dm}.sdc"
            dv = verify_static_sdc(dsdc)
            assert dv.ok, f"{dsdc} failed tclsh verify: {dv.errors}"

    # 2. Verify physical/stage_post_cts.tcl strictly excludes SOC_VCLKS
    cl_path = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "clock_lists" / "turbo_clocks.tcl"
    )
    post_res = verify_physical_stage(res.physical_paths["post_cts"], cl_path)
    assert post_res.ok, f"stage_post_cts failed: {post_res.errors}"
    assert "pll_sys" in post_res.propagated_clocks
    assert "vclk_peri_clk_spi0" not in post_res.propagated_clocks
    assert "vclk_async_io" not in post_res.propagated_clocks

    # 3. Verify audit/pt_tempus_self_check_*.tcl: PASS when full, FAIL when 1 cell missing
    audit_tcl = out_dir / "audit" / "pt_tempus_self_check_all_rtl_turbo.tcl"
    assert audit_tcl.is_file()

    ok_audit = verify_audit_self_check(audit_tcl)
    assert ok_audit.ok, f"Expected audit PASS, got: {ok_audit.output}"
    assert "PASS:" in ok_audit.output

    bad_audit = verify_audit_self_check(
        audit_tcl, missing_pattern="u_top_csr/static_cfg"
    )
    assert not bad_audit.ok, "Expected non-zero exit when target cell is missing"
    assert "ERROR [SOC-AUDIT-EMPTY]" in bad_audit.output
