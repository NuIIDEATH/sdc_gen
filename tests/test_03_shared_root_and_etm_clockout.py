"""Group 3: shared_root_clocks clean re-emission & SOC-L13 ETM reverse clock-out."""

from __future__ import annotations

from pathlib import Path

from soc_sdc.compiler import build_project
from soc_sdc.cut_engine import prune_and_split_crg_core_sdc
from soc_sdc.excel_io import parse_excel
from soc_sdc.model import CrgViewSnapshot

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_shared_root_reemission_single_and_all_pruned() -> None:
    lines = [
        "# @crg_shared_root_begin osc_24m",
        'create_clock -name osc_24m -period 41.6667 -waveform {0.0000 20.8333} [get_pins [list "u_top/osc" "u_npu/osc"]]',
        "# @crg_shared_root_end",
    ]
    view = CrgViewSnapshot(
        name="default",
        clock_periods_ns={"osc_24m": 41.6667},
        shared_root_clocks=[
            {
                "clock": "osc_24m",
                "owner_crg": "top",
                "period_ns": 41.6667,
                "duty_cycle": 50.0,
                "target_kind": "crg_pins",
                "pins": [
                    {"crg_id": "top", "rel_pin": "u_top/osc"},
                    {"crg_id": "npu", "rel_pin": "u_npu/osc"},
                ],
            }
        ],
    )
    # Prune owner_crg ('top') -> single surviving pin ('npu'), NO [list ...]
    r1 = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top_crg",
        crg_hp="",
        pruned_crgs={"top"},
        view=view,
        clock_inputs=[],
        strip_internal_anchors=True,
    )
    joined1 = "\n".join(r1.crg_body_lines)
    assert (
        'create_clock -name osc_24m -period 41.6667 -waveform {0.0000 20.8333} [get_pins "u_npu/osc"]'
        in joined1
    )
    assert "[list " not in joined1
    assert not r1.pruned_shared_clks

    # Prune ALL consumers -> clock omitted and added to pruned_shared_clks
    r2 = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top_crg",
        crg_hp="",
        pruned_crgs={"top", "npu"},
        view=view,
        clock_inputs=[],
        strip_internal_anchors=True,
    )
    assert not any("create_clock -name osc_24m" in ln for ln in r2.crg_body_lines)
    assert "osc_24m" in r2.pruned_shared_clks


def test_etm_reverse_clockout_soc_l13(tmp_path: Path) -> None:
    # Negative: missing ETM_ONLY macro clock triggers SOC-L13 ERROR
    spec_bad = parse_excel(
        build_v2_fixture_workspace(tmp_path / "bad", include_npu_reverse_clk=True)
    )
    res_bad = build_project(spec_bad, tmp_path / "out_bad")
    l13_bad = [i for i in res_bad.lint_issues if i.code == "SOC-L13"]
    assert l13_bad, (
        "Expected SOC-L13 error when ETM CRG drives surviving CRG without 3_Macro_Clocks"
    )

    # Positive: add 3_Macro_Clocks with Cut_Scope=ETM_ONLY -> clears SOC-L13
    spec_ok = parse_excel(
        build_v2_fixture_workspace(
            tmp_path / "ok",
            include_npu_reverse_clk=True,
            extra_macro_clocks=[
                [
                    "npu_clk_export",
                    "npu_sub",
                    "PIN",
                    "u_npu_crg/npu_clk_export",
                    5.0,
                    50.0,
                    "dom_npu_exp",
                    "ALL",
                    "ETM_ONLY",
                    "ETM reverse clock",
                ]
            ],
        )
    )
    res_ok = build_project(spec_ok, tmp_path / "out_ok")
    l13_ok = [i for i in res_ok.lint_issues if i.code == "SOC-L13"]
    assert not l13_ok, f"Unexpected SOC-L13 errors: {[i.format_line() for i in l13_ok]}"
