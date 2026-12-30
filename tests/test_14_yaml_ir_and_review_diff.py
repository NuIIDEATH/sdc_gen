"""Group 14: LLM-friendly YAML IR, bidirectional xlsx <-> yaml roundtrip, and semantic review diff."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from soc_sdc.cli import main as cli_main
from soc_sdc.compiler import build_project
from soc_sdc.diff_tool import (
    BuildDiffReport,
    SpecDiffReport,
    diff_builds,
    diff_specs,
    diff_targets,
    format_diff_json,
    format_diff_markdown,
    format_diff_text,
)
from soc_sdc.excel_io import parse_excel
from soc_sdc.yaml_io import (
    excel_to_yaml,
    load_spec,
    parse_yaml_spec,
    spec_to_yaml_dict,
    write_template_yaml,
    yaml_to_excel,
)

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_xlsx_yaml_lossless_roundtrip_and_identical_build_outputs(
    tmp_path: Path,
) -> None:
    """Converting spec.xlsx -> spec.yaml -> spec_rt.xlsx is lossless and produces byte-identical SDCs."""
    proj = tmp_path / "proj"
    orig_xlsx = build_v2_fixture_workspace(proj)

    # Add an INCLUDE CDC rule and a FILE exception to verify lossless preservation (and --inline)
    import openpyxl

    (proj / "extra_cdc.yaml").write_text(
        "rules:\n"
        "  - rule_id: CDC_EXT_RT\n"
        "    type: BRIDGE\n"
        "    mode_scope: ALL\n"
        "    view_scope: INTERFACE\n"
        "    src_clk: clk_axi_fab\n"
        "    dst_clk: ddr_dfi_clk\n"
        "    template: std_dmux_handshake\n"
        "    target_pattern: u_ext_dmux\n"
        "    owner: qa\n"
        "    reason: External CDC YAML roundtrip\n",
        encoding="utf-8",
    )
    (proj / "exceptions").mkdir(parents=True, exist_ok=True)
    (proj / "exceptions" / "extra_ex.sdc").write_text(
        "# @id EX_EXT_RT\n"
        "# @mode ALL\n"
        "# @stage ALL\n"
        "# @view INTERNAL\n"
        "# @owner qa\n"
        "# @reason External exception roundtrip\n"
        'set_false_path -from [get_cells -quiet "${_hier}u_ext_rt/cfg*"]\n',
        encoding="utf-8",
    )
    wb = openpyxl.load_workbook(orig_xlsx)
    wb["6_CDC"].append(
        [
            "CDC_INC_1",
            "INCLUDE",
            "ALL",
            "INTERFACE",
            "",
            "",
            "extra_cdc.yaml",
            "",
            2,
            None,
            None,
            "qa",
            "Inc",
        ]
    )
    wb["7_Exceptions"].append(
        [
            "EX_FILE_1",
            "FILE",
            "ALL",
            "ALL",
            "INTERNAL",
            "",
            "",
            "",
            "exceptions/extra_ex.sdc",
            "qa",
            "File",
        ]
    )
    wb.save(orig_xlsx)

    # 1. Excel -> YAML -> Excel roundtrip (preserving INCLUDE & FILE references!)
    yaml_p = proj / "soc_top_sdc.yaml"
    rt_xlsx = proj / "soc_top_sdc_rt.xlsx"
    assert cli_main(["xlsx2yaml", str(orig_xlsx), "-o", str(yaml_p)]) == 0
    assert cli_main(["yaml2xlsx", str(yaml_p), "-o", str(rt_xlsx)]) == 0

    # Also verify --inline flattens INCLUDE & FILE into self-contained YAML
    yaml_inline = proj / "soc_top_inline.yaml"
    assert (
        cli_main(["xlsx2yaml", str(orig_xlsx), "-o", str(yaml_inline), "--inline"]) == 0
    )
    raw_inline = yaml.safe_load(yaml_inline.read_text(encoding="utf-8"))
    assert any(r["rule_id"] == "CDC_EXT_RT" for r in raw_inline["cdc_rules"])
    assert any(e["ex_id"] == "EX_EXT_RT" for e in raw_inline["exceptions"])

    # Semantic diff between original Excel, intermediate YAML, and round-tripped Excel must be ZERO!
    d1 = diff_specs(orig_xlsx, yaml_p)
    d2 = diff_specs(orig_xlsx, rt_xlsx)
    assert not d1.has_changes, format_diff_text(d1)
    assert not d2.has_changes, format_diff_text(d2)

    # Verify non-expanded YAML kept INCLUDE/FILE references (not silently inlined)
    raw_yaml = yaml.safe_load(yaml_p.read_text(encoding="utf-8"))
    assert raw_yaml["schema_version"] == "2.0"
    assert raw_yaml["overview"]["scope"] == "CHIP_TOP"
    assert any(r["type"] == "INCLUDE" for r in raw_yaml["cdc_rules"])
    assert any(e["type"] == "FILE" for e in raw_yaml["exceptions"])

    # 2. Direct `soc_sdc build spec.yaml` and `soc_sdc lint spec.yaml` produce identical SDC constraints
    out_xlsx = tmp_path / "out_xlsx"
    out_yaml = tmp_path / "out_yaml"
    assert cli_main(["lint", str(yaml_p)]) == 0
    assert cli_main(["build", str(orig_xlsx), "-o", str(out_xlsx)]) == 0
    assert cli_main(["build", str(yaml_p), "-o", str(out_yaml)]) == 0

    # Build-level semantic diff across ALL 3 dialects must report ZERO semantic differences!
    bdiff = diff_builds(out_xlsx, out_yaml, dialect="all")
    assert not bdiff.has_changes, format_diff_text(bdiff)


def test_yaml_init_template_subsys_and_llm_aliases(tmp_path: Path) -> None:
    """Test init-template --format yaml (chip_top & subsys), zero numeric preservation, and LLM key aliases."""
    y_top = tmp_path / "top" / "soc_spec.yaml"
    y_sub = tmp_path / "sub" / "sub_spec.yaml"
    assert cli_main(["init-template", "--scope", "chip_top", "-o", str(y_top)]) == 0
    assert (
        cli_main(
            [
                "init-template",
                "--scope",
                "subsys",
                "--format",
                "yaml",
                "-o",
                str(y_sub),
            ]
        )
        == 0
    )
    assert y_top.is_file() and (y_top.parent / "cuts.yaml").is_file()
    assert y_sub.is_file() and (y_sub.parent / "cdc_rules.yaml").is_file()

    # Subsys YAML -> Excel -> YAML roundtrip preserving 0.0 and boundary_budgets
    sub_data = yaml.safe_load(y_sub.read_text(encoding="utf-8"))
    sub_data["boundary_budgets"] = [
        {
            "rule_id": "BB_IN_0",
            "direction": "IN",
            "ports": "ALL_OTHER",
            "ref_clock": "vclk_sub",
            "is_virtual": True,
            "input_max": "60%",
            "input_min": "0.0",
            "mode_scope": "ALL",
            "notes": "Zero min budget",
        }
    ]
    sub_data["exceptions"] = [
        {
            "ex_id": "EX_ALIAS_01",
            "type": "MCP",
            "from": "cell:u_a/r*",
            "to": "cell:u_b/r*",
            "value": "3:2",
            "owner": "llm",
            "reason": "Alias keys test",
        }
    ]
    y_sub.write_text(yaml.safe_dump(sub_data, sort_keys=False), encoding="utf-8")

    sub_xlsx = tmp_path / "sub" / "sub_spec.xlsx"
    sub_rt_y = tmp_path / "sub" / "sub_spec_rt.yaml"
    yaml_to_excel(y_sub, sub_xlsx)
    excel_to_yaml(sub_xlsx, sub_rt_y)

    s_orig = parse_yaml_spec(y_sub)
    s_rt = parse_yaml_spec(sub_rt_y)
    assert spec_to_yaml_dict(s_orig) == spec_to_yaml_dict(s_rt)
    assert s_rt.boundary_budgets[0].input_min == "0.0"
    assert s_rt.exceptions[0].from_obj == "cell:u_a/r*"
    assert s_rt.exceptions[0].value_or_sdc == "3:2"

    # Also verify write_template_yaml helper and load_spec dispatch
    direct_y = write_template_yaml(tmp_path / "direct.yaml", scope="CHIP_TOP")
    assert load_spec(direct_y).overview.scope == "CHIP_TOP"
    assert load_spec(sub_xlsx).overview.scope == "SUBSYS"


def test_spec_and_build_review_diff_formats_and_cli(tmp_path: Path) -> None:
    """Test soc_sdc diff (spec .xlsx vs .yaml and build dir vs build dir) in text/md/json + --exit-code."""
    proj = tmp_path / "proj"
    base_xlsx = build_v2_fixture_workspace(proj)
    edited_yaml = proj / "soc_top_edited.yaml"
    excel_to_yaml(base_xlsx, edited_yaml)

    # Mutate edited_yaml with HIGH, MEDIUM, LOW changes + missing owner/reason + row reorder
    data = yaml.safe_load(edited_yaml.read_text(encoding="utf-8"))
    # Reorder pad_interfaces (must NOT produce false diff!)
    data["pad_interfaces"] = list(reversed(data["pad_interfaces"]))
    # HIGH: modify macro clock period
    data["macro_clocks"][0]["period_ns"] = 2.5
    # HIGH: add full FP exception without owner/reason (triggers review_notes!)
    data["exceptions"].append(
        {
            "ex_id": "EX_NEW_RISKY_FP",
            "type": "FP",
            "mode_scope": "ALL",
            "stage_scope": "ALL",
            "view_scope": "INTERNAL",
            "from": "cell:u_new_blk/cfg_reg*",
            "through": "",
            "to": "",
            "value_or_sdc": "",
            "owner": "",
            "reason": "",
        }
    )
    # LOW: update description only on first mode
    data["modes"][0]["description"] = "Updated description only"
    # HIGH: change cdc_default_max_delay & enable DFT basic_clks
    data["overview"]["cdc_default_max_delay"] = 15.0
    data["overview"]["dft_emit_basic_clks"] = True
    data["overview"]["scan_clk_port"] = "dft_scan_clk"
    edited_yaml.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    # 1. Spec diff (.xlsx vs .yaml!)
    rep = diff_targets(base_xlsx, edited_yaml)
    assert isinstance(rep, SpecDiffReport)
    assert rep.has_changes
    counts = rep.summary_counts()
    assert counts["high"] >= 3
    assert counts["low"] >= 1

    # Reordering pad_interfaces must NOT create spurious changes
    assert not any(c.section == "pad_interfaces" for c in rep.changes)

    # Check review notes on new risky FP without owner/reason
    fp_ch = next(c for c in rep.changes if c.key == "EX_NEW_RISKY_FP")
    assert fp_ch.action == "ADDED" and fp_ch.impact == "HIGH"
    assert any("owner" in n for n in fp_ch.review_notes)
    assert any("SOC-L05" in n for n in fp_ch.review_notes)

    # Verify text, markdown, and JSON formatters + CLI --exit-code
    txt = format_diff_text(rep)
    md = format_diff_markdown(rep)
    js = json.loads(format_diff_json(rep))
    assert "EX_NEW_RISKY_FP" in txt and "2.5" in txt
    assert "## High-Impact Signoff Checklist" in md
    assert "| **HIGH** |" in md
    assert js["summary"]["high"] >= 3

    md_out = tmp_path / "review_diff.md"
    rc_diff = cli_main(
        [
            "diff",
            str(base_xlsx),
            str(edited_yaml),
            "--format",
            "md",
            "-o",
            str(md_out),
            "--exit-code",
        ]
    )
    assert rc_diff == 1
    assert md_out.is_file() and "EX_NEW_RISKY_FP" in md_out.read_text(encoding="utf-8")

    # Identical specs with --exit-code return 0
    assert cli_main(["diff", str(base_xlsx), str(base_xlsx), "--exit-code"]) == 0

    # 2. Build directory semantic diff (detects exact SDC command additions/changes, ignores header SHA noise)
    out_old = tmp_path / "build_old"
    out_new = tmp_path / "build_new"
    build_project(parse_excel(base_xlsx), out_old)
    build_project(parse_yaml_spec(edited_yaml), out_new)

    brep = diff_targets(out_old, out_new, dialect="synopsys")
    assert isinstance(brep, BuildDiffReport)
    assert brep.has_changes
    assert any(fd.kind == "func_mode" for fd in brep.file_diffs)
    bmd = format_diff_markdown(brep)
    btxt = format_diff_text(brep)
    assert "set_false_path" in bmd
    assert "set_false_path(+1/-0)" in btxt
    assert any(
        "u_new_blk/cfg_reg*" in ln for fd in brep.file_diffs for ln in fd.added_lines
    )
    # Reordering pad_interfaces must NOT create spurious clock_list diffs!
    assert not any(fd.kind == "clock_list" for fd in brep.file_diffs)
    # Enabling dft_emit_basic_clks surfaces in dft_basic_clks file diffs & load_order manifest changes
    assert any(fd.kind == "dft_basic_clks" for fd in brep.file_diffs)
    assert any(mc.key == "load_order" for mc in brep.manifest_changes)
    # Header SHA comments must be ignored by default
    assert "Spec SHA256" not in btxt

    # Mixing a build dir with a spec file raises a clear ValueError
    import pytest

    with pytest.raises(ValueError, match="Cannot diff a compiled build directory"):
        diff_targets(out_old, edited_yaml)
