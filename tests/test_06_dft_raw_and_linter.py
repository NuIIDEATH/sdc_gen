"""Group 6: DFT dual-track, import-raw-sdc, and SOC-L01..SOC-L15 negative linter tests."""

from __future__ import annotations

from pathlib import Path

from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel
from soc_sdc.model import DFT_MODES
from soc_sdc.raw_importer import import_raw_sdc

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_dft_no_scan_en_and_basic_clks_isolation(tmp_path: Path) -> None:
    spec = parse_excel(
        build_v2_fixture_workspace(
            tmp_path / "proj",
            dft_no_scan_en=True,
            dft_emit_basic_clks=True,
        )
    )
    out_dir = tmp_path / "out"
    build_project(spec, out_dir)

    for dm in DFT_MODES:
        case_p = out_dir / "synopsys" / "cuts" / "all_rtl" / "dft" / f"case_{dm}.sdc"
        basic_p = (
            out_dir / "synopsys" / "cuts" / "all_rtl" / "dft" / f"basic_clks_{dm}.sdc"
        )
        assert case_p.is_file()
        assert basic_p.is_file()

        ct = case_p.read_text(encoding="utf-8")
        non_comment = "\n".join(
            ln for ln in ct.splitlines() if not ln.lstrip().startswith("#")
        )
        assert "create_clock " not in non_comment
        assert "create_generated_clock " not in non_comment
        assert "set_clock_groups " not in non_comment
        assert "dft_scan_en" not in non_comment

        bt = basic_p.read_text(encoding="utf-8")
        assert "create_clock -name dft_scan_clk" in bt
        if dm in ("atspeed_capture", "mbist"):
            assert "set_clock_groups -asynchronous" in bt


def test_import_raw_sdc_and_soc_l14(tmp_path: Path) -> None:
    raw = tmp_path / "vendor.sdc"
    raw.write_text(
        "current_instance u_inner\n"
        "set_false_path -from [get_pins u_ctrl/sig*] -to [get_cells u_dst/reg*]\n"
        "set_input_delay 1.0 -clock clk [all_inputs]\n",
        encoding="utf-8",
    )
    out_p = tmp_path / "converted.sdc"
    text, fixmes = import_raw_sdc(raw, "u_peri_sub/u_eth_mac", out_path=out_p)
    assert fixmes >= 2
    assert "# FIXME_REVIEW" in text
    assert '"u_peri_sub/u_eth_mac/u_ctrl/sig*"' in text
    assert '"u_peri_sub/u_eth_mac/u_dst/reg*"' in text

    # SOC-L14 blocks build when # FIXME_REVIEW remains in RAW_IP
    spec = parse_excel(
        build_v2_fixture_workspace(tmp_path / "proj_l14", raw_ip_fixme=True)
    )
    res = build_project(spec, tmp_path / "out_l14")
    assert any(i.code == "SOC-L14" and i.severity == "ERROR" for i in res.lint_issues)


def test_soc_l05_and_l10_negative(tmp_path: Path) -> None:
    spec = parse_excel(
        build_v2_fixture_workspace(
            tmp_path / "proj_neg",
            extra_exceptions=[
                [
                    "EX_BAD_FP_OVERLAP",
                    "FP",
                    "ALL",
                    "ALL",
                    "INTERNAL",
                    "cell:u_ddr_ctrl/u_afifo/*",
                    "",
                    "",
                    "",
                    "eve",
                    "Overlaps CDC bridge",
                ],
                [
                    "EX_BAD_BARE_TOK",
                    "FP",
                    "ALL",
                    "ALL",
                    "INTERNAL",
                    "mystery_bare_token",
                    "",
                    "",
                    "",
                    "eve",
                    "Bad bare token",
                ],
            ],
        )
    )
    res = build_project(spec, tmp_path / "out_neg")
    codes = {i.code for i in res.lint_issues if i.severity == "ERROR"}
    assert "SOC-L05" in codes
    assert "SOC-L10" in codes
