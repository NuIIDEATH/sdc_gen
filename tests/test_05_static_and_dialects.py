"""Group 5: Pure static zero-dynamic-token scan & full Spec §6.3 3-dialect matrix verification."""

from __future__ import annotations

import re
from pathlib import Path

from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_zero_runtime_constructs_and_dialect_matrix(tmp_path: Path) -> None:
    spec = parse_excel(build_v2_fixture_workspace(tmp_path / "proj"))
    out_dir = tmp_path / "out"
    build_project(spec, out_dir)

    all_sdcs = list(out_dir.rglob("*.sdc"))
    assert len(all_sdcs) >= 3 * 3 * (4 + 5)  # 3 dialects x 3 cuts x (4 func + 5 dft)

    forbidden = [
        (r"(?m)^\s*proc\s+", "proc "),
        (r"::SOC_", "::SOC_"),
        (r"::CRG_", "::CRG_"),
        (r"\$_view\b", "$_view"),
        (r"(?m)^\s*switch\s+", "switch "),
        (r"(?m)^\s*foreach\s+", "foreach "),
        (r"(?m)^\s*current_instance\b", "current_instance"),
        (
            r"#\s*@crg_(?:inst|ext_root|shared_root|hw_req_cross)_begin\b",
            "@crg_*_begin",
        ),
    ]
    for p in all_sdcs:
        text = p.read_text(encoding="utf-8")
        for pat, label in forbidden:
            assert not re.search(pat, text), f"Forbidden '{label}' found in {p}"

    # Synopsys assertions (PT/DC/FC/ICC2: pin_direction == in && is_clock_pin == false)
    syn = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "set_clock_groups -asynchronous -allow_paths" in syn
    assert "-ignore_clock_latency" in syn
    assert "set_false_path -hold" in syn
    assert "pin_direction == in && is_clock_pin == false" in syn
    assert "direction == in && is_clock == false" not in syn
    assert "ref_name =~ *SYNC2FF*" in syn
    assert "is_sequential == true" in syn
    assert "[sizeof_collection " in syn

    # Cadence assertions (Genus/Tempus/Innovus Stylus: direction == in && is_clock == false)
    cad = (
        out_dir / "cadence" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "set_clock_groups -asynchronous -allow_paths" in cad
    assert "-ignore_clock_latency" in cad
    assert "set_false_path -hold" in cad
    assert "direction == in && is_clock == false" in cad
    assert "pin_direction == in && is_clock_pin == false" not in cad
    assert "[sizeof_collection " in cad

    # Vivado assertions
    viv = (
        out_dir / "vivado" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "set_clock_groups -asynchronous -allow_paths" not in viv
    assert "-datapath_only" in viv
    assert "set_false_path -hold" not in viv
    assert "DIRECTION == IN && !IS_CLOCK" in viv
    assert "REF_NAME =~ *SYNC2FF*" in viv
    assert "IS_SEQUENTIAL" in viv
    assert "[llength " in viv
    assert "[sizeof_collection " not in viv
    assert "# Load with: read_xdc -unmanaged <file>" in viv
