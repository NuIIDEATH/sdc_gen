"""Group 1: End-to-end 5-CRG x 4-Mode + Pinmux v1.3 build & in_muxes / SYS_SYNC verification."""

from __future__ import annotations

from pathlib import Path

import yaml
from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel
from soc_sdc.model import DIALECTS

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_e2e_crg_pinmux_three_dialects(tmp_path: Path) -> None:
    spec_p = build_v2_fixture_workspace(tmp_path / "proj")
    spec = parse_excel(spec_p)
    out_dir = tmp_path / "out"
    res = build_project(spec, out_dir)

    errors = [i for i in res.lint_issues if i.severity == "ERROR"]
    assert not errors, f"Unexpected lint errors: {[e.format_line() for e in errors]}"
    assert res.manifest_path.is_file()
    assert res.audit_report_path.is_file()

    mf = yaml.safe_load(res.manifest_path.read_text(encoding="utf-8"))
    assert mf["schema_version"] == "2.0"
    assert set(mf["cuts"].keys()) >= {"all_rtl", "all_etm", "tapeout_mix"}

    for d in DIALECTS:
        assert (out_dir / d / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc").is_file()
        assert (
            out_dir / d / "cuts" / "tapeout_mix" / "modes" / "func_turbo.sdc"
        ).is_file()
        assert (
            out_dir / d / "cuts" / "all_rtl" / "clock_lists" / "turbo_clocks.tcl"
        ).is_file()

    # Verify Pinmux in_muxes selected PAD_SPI0_MISO_B (NOT PAD_SPI0_MISO_A)
    turbo_sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "PAD_SPI0_MISO_B" in turbo_sdc
    assert "PAD_SPI0_MISO_A" not in turbo_sdc

    # Verify SYS_SYNC derived output clock uses real source pin (never self-references PAD_SPI0_SCLK)
    assert "create_generated_clock -name clk_io_IF_SPI0_MISO" in turbo_sdc
    assert '-source [get_pins "u_peri_crg/u_clk_tree/u_spi0/clk_out"]' in turbo_sdc
    assert "-source [get_ports PAD_SPI0_SCLK]" not in turbo_sdc
    assert "[get_ports PAD_SPI0_SCLK]" in turbo_sdc
