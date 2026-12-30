"""Dedicated semantic review diff for soc_sdc specs (.xlsx/.yaml) and compiled build outputs."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .model import DIALECTS, SocSdcSpec
from .yaml_io import load_spec, spec_to_yaml_dict

_LOW_IMPACT_FIELDS = frozenset({"notes", "description", "owner", "reason"})
_HIGH_OVERVIEW_FIELDS = frozenset(
    {
        "scope",
        "cdc_default_max_delay",
        "cdc_sync_margin",
        "dft_no_scan_en",
        "dft_emit_basic_clks",
        "scan_clk_port",
        "scan_clk_period_ns",
        "atspeed_use_func_clks",
    }
)
_SDC_CMD_HEAD_RE = re.compile(
    r"^\s*(create_clock|create_generated_clock|set_clock_groups|set_max_delay|"
    r"set_min_delay|set_false_path|set_multicycle_path|set_input_delay|"
    r"set_output_delay|set_case_analysis|set_clock_sense|set_sense)\b"
)


@dataclass
class FieldDelta:
    field_name: str
    old_value: Any
    new_value: Any


@dataclass
class DiffChange:
    section: str
    key: str
    action: str  # "ADDED" | "REMOVED" | "MODIFIED"
    impact: str  # "HIGH" | "MEDIUM" | "LOW"
    field_deltas: list[FieldDelta] = field(default_factory=list)
    old_record: dict[str, Any] | None = None
    new_record: dict[str, Any] | None = None
    review_notes: list[str] = field(default_factory=list)


@dataclass
class SpecDiffReport:
    kind: str = "spec"
    old_source: str = ""
    new_source: str = ""
    changes: list[DiffChange] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.changes)

    def summary_counts(self) -> dict[str, int]:
        return {
            "total": len(self.changes),
            "added": sum(1 for c in self.changes if c.action == "ADDED"),
            "removed": sum(1 for c in self.changes if c.action == "REMOVED"),
            "modified": sum(1 for c in self.changes if c.action == "MODIFIED"),
            "high": sum(1 for c in self.changes if c.impact == "HIGH"),
            "medium": sum(1 for c in self.changes if c.impact == "MEDIUM"),
            "low": sum(1 for c in self.changes if c.impact == "LOW"),
        }


@dataclass
class SdcFileDiff:
    cut: str
    dialect: str
    kind: str  # "func_mode" | "dft_case" | "dft_basic_clks" | "clock_list"
    name: str
    action: str  # "ADDED" | "REMOVED" | "MODIFIED"
    added_lines: list[str] = field(default_factory=list)
    removed_lines: list[str] = field(default_factory=list)
    cmd_summary: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass
class BuildDiffReport:
    kind: str = "build"
    old_source: str = ""
    new_source: str = ""
    manifest_changes: list[DiffChange] = field(default_factory=list)
    file_diffs: list[SdcFileDiff] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.manifest_changes or self.file_diffs)

    def summary_counts(self) -> dict[str, int]:
        return {
            "total": len(self.manifest_changes) + len(self.file_diffs),
            "manifest_changes": len(self.manifest_changes),
            "file_diffs": len(self.file_diffs),
            "high": sum(1 for c in self.manifest_changes if c.impact == "HIGH")
            + len(self.file_diffs),
        }


def _norm_compare(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, float):
        return round(val, 6)
    return val


def _classify_impact(
    section: str,
    action: str,
    changed_fields: list[str],
    record: dict[str, Any] | None = None,
) -> str:
    if section == "overview":
        if any(f in _HIGH_OVERVIEW_FIELDS for f in changed_fields):
            return "HIGH"
        if any(f not in _LOW_IMPACT_FIELDS for f in changed_fields):
            return "MEDIUM"
        return "LOW"

    if (
        action == "MODIFIED"
        and changed_fields
        and all(f in _LOW_IMPACT_FIELDS for f in changed_fields)
    ):
        return "LOW"

    if section in (
        "macro_clocks",
        "links",
        "pad_interfaces",
        "boundary_budgets",
        "cdc_rules",
        "exceptions",
        "clock_groups",
    ):
        return "HIGH"

    if section == "instances":
        if action in ("ADDED", "REMOVED"):
            return "HIGH"
        if any(
            f
            in (
                "type",
                "hier_path",
                "parent_inst",
                "manifest_or_file",
                "integration_mode",
                "hier_var_name",
                "default_cut",
            )
            for f in changed_fields
        ):
            return "HIGH"
        return "MEDIUM"

    if section == "modes":
        if action in ("ADDED", "REMOVED") or any(
            f in ("crg_mode", "pinmux_scenario", "active") for f in changed_fields
        ):
            return "MEDIUM"
        return "LOW"

    _ = record
    return "MEDIUM"


def _review_notes_for(
    section: str, action: str, rec: dict[str, Any] | None
) -> list[str]:
    notes: list[str] = []
    if (
        action in ("ADDED", "MODIFIED")
        and rec is not None
        and section in ("links", "cdc_rules", "exceptions")
    ):
        if not str(rec.get("owner") or "").strip():
            notes.append("Missing signoff 'owner' (SOC-L07)")
        if not str(rec.get("reason") or "").strip():
            notes.append("Missing signoff 'reason' (SOC-L07)")
    if (
        section == "exceptions"
        and action in ("ADDED", "MODIFIED")
        and rec is not None
        and str(rec.get("type") or "").upper() == "FP"
        and str(rec.get("value_or_sdc") or "").strip() != "-hold"
    ):
        notes.append("Full false path — verify no CDC/CLKEN overlap (SOC-L05)")
    return notes


def _key_for_record(
    section: str, rec: dict[str, Any], dup_counts: dict[str, int]
) -> str:
    if section == "modes":
        base = str(rec.get("chip_mode") or "")
    elif section == "instances":
        base = str(rec.get("inst_id") or "")
    elif section == "macro_clocks":
        base = "|".join(
            [
                str(rec.get("clk_name") or ""),
                str(rec.get("mode_scope") or "ALL"),
                str(rec.get("cut_scope") or "ALL"),
                str(rec.get("inst_id") or ""),
            ]
        )
    elif section == "links":
        base = str(rec.get("link_id") or "")
    elif section == "pad_interfaces":
        base = str(rec.get("if_id") or "")
    elif section == "boundary_budgets" or section == "cdc_rules":
        base = str(rec.get("rule_id") or "")
    elif section == "exceptions":
        base = str(rec.get("ex_id") or "")
    elif section == "clock_groups":
        base = str(rec.get("rule_id") or "")
    else:
        base = json.dumps(rec, sort_keys=True)

    count = dup_counts.get(base, 0)
    dup_counts[base] = count + 1
    return base if count == 0 else f"{base}#{count + 1}"


def diff_spec_objects(
    old_spec: SocSdcSpec,
    new_spec: SocSdcSpec,
    *,
    old_label: str = "old",
    new_label: str = "new",
) -> SpecDiffReport:
    """Compute a key-aligned semantic diff between two SocSdcSpec objects."""
    old_d = spec_to_yaml_dict(old_spec)
    new_d = spec_to_yaml_dict(new_spec)
    report = SpecDiffReport(old_source=old_label, new_source=new_label)

    # 1. Overview KV diff
    old_ov = old_d.get("overview") or {}
    new_ov = new_d.get("overview") or {}
    all_ov_keys = list(dict.fromkeys([*old_ov.keys(), *new_ov.keys()]))
    for k in all_ov_keys:
        ov_v = old_ov.get(k)
        nv_v = new_ov.get(k)
        if _norm_compare(ov_v) != _norm_compare(nv_v):
            report.changes.append(
                DiffChange(
                    section="overview",
                    key=k,
                    action="MODIFIED",
                    impact=_classify_impact("overview", "MODIFIED", [k]),
                    field_deltas=[FieldDelta(k, ov_v, nv_v)],
                )
            )

    # 2. Keyed tabular sections
    sections = [
        "modes",
        "instances",
        "macro_clocks",
        "links",
        "pad_interfaces",
        "boundary_budgets",
        "cdc_rules",
        "exceptions",
        "clock_groups",
    ]
    for sec in sections:
        old_rows = old_d.get(sec) or []
        new_rows = new_d.get(sec) or []
        old_map: dict[str, dict[str, Any]] = {}
        new_map: dict[str, dict[str, Any]] = {}
        dup_old: dict[str, int] = {}
        dup_new: dict[str, int] = {}
        for r in old_rows:
            old_map[_key_for_record(sec, r, dup_old)] = r
        for r in new_rows:
            new_map[_key_for_record(sec, r, dup_new)] = r

        all_keys = list(dict.fromkeys([*old_map.keys(), *new_map.keys()]))
        for key in all_keys:
            o_rec = old_map.get(key)
            n_rec = new_map.get(key)
            if o_rec is None and n_rec is not None:
                report.changes.append(
                    DiffChange(
                        section=sec,
                        key=key,
                        action="ADDED",
                        impact=_classify_impact(sec, "ADDED", [], n_rec),
                        new_record=n_rec,
                        review_notes=_review_notes_for(sec, "ADDED", n_rec),
                    )
                )
            elif n_rec is None and o_rec is not None:
                report.changes.append(
                    DiffChange(
                        section=sec,
                        key=key,
                        action="REMOVED",
                        impact=_classify_impact(sec, "REMOVED", [], o_rec),
                        old_record=o_rec,
                    )
                )
            elif o_rec is not None and n_rec is not None:
                deltas: list[FieldDelta] = []
                for fk in dict.fromkeys([*o_rec.keys(), *n_rec.keys()]):
                    if _norm_compare(o_rec.get(fk)) != _norm_compare(n_rec.get(fk)):
                        deltas.append(FieldDelta(fk, o_rec.get(fk), n_rec.get(fk)))
                if deltas:
                    changed_f = [d.field_name for d in deltas]
                    report.changes.append(
                        DiffChange(
                            section=sec,
                            key=key,
                            action="MODIFIED",
                            impact=_classify_impact(sec, "MODIFIED", changed_f, n_rec),
                            field_deltas=deltas,
                            old_record=o_rec,
                            new_record=n_rec,
                            review_notes=_review_notes_for(sec, "MODIFIED", n_rec),
                        )
                    )

    return report


def diff_specs(
    old_path: Path,
    new_path: Path,
    *,
    expand_includes: bool = True,
) -> SpecDiffReport:
    """Load any pair of .xlsx / .yaml specs and compute a semantic review diff."""
    p_old = Path(old_path).resolve()
    p_new = Path(new_path).resolve()
    old_spec = load_spec(p_old, expand_includes=expand_includes)
    new_spec = load_spec(p_new, expand_includes=expand_includes)
    return diff_spec_objects(
        old_spec,
        new_spec,
        old_label=str(p_old),
        new_label=str(p_new),
    )


def _is_build_target(path: Path) -> bool:
    if path.is_dir() and (path / "manifest.yaml").is_file():
        return True
    return path.is_file() and path.name == "manifest.yaml"


def _resolve_build_root(path: Path) -> tuple[Path, dict[str, Any]]:
    root = path.parent if path.is_file() else path
    mf_path = root / "manifest.yaml"
    data = yaml.safe_load(mf_path.read_text(encoding="utf-8")) or {}
    return root, data


def _extract_semantic_lines(path: Path, *, include_comments: bool) -> list[str]:
    if not path.is_file():
        return []
    out: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s:
            continue
        if not include_comments and s.startswith("#"):
            continue
        out.append(s)
    return out


def _multiset_line_diff(
    old_lines: list[str], new_lines: list[str]
) -> tuple[list[str], list[str]]:
    """Order-stable multiset diff returning (removed_lines, added_lines)."""
    old_counts: dict[str, int] = {}
    for ln in old_lines:
        old_counts[ln] = old_counts.get(ln, 0) + 1
    new_counts: dict[str, int] = {}
    for ln in new_lines:
        new_counts[ln] = new_counts.get(ln, 0) + 1

    removed: list[str] = []
    seen_rem: dict[str, int] = {}
    for ln in old_lines:
        excess = old_counts[ln] - new_counts.get(ln, 0)
        if excess > 0 and seen_rem.get(ln, 0) < excess:
            removed.append(ln)
            seen_rem[ln] = seen_rem.get(ln, 0) + 1

    added: list[str] = []
    seen_add: dict[str, int] = {}
    for ln in new_lines:
        excess = new_counts[ln] - old_counts.get(ln, 0)
        if excess > 0 and seen_add.get(ln, 0) < excess:
            added.append(ln)
            seen_add[ln] = seen_add.get(ln, 0) + 1

    return removed, added


def _diff_clock_list_lines(
    old_lines: list[str], new_lines: list[str]
) -> tuple[list[str], list[str]]:
    """Semantic diff for clock_lists/*.tcl: compares clock sets per variable, ignoring order."""
    var_re = re.compile(r"^set\s+(\S+)\s+\[list\s*(.*)\]$")

    def _parse(lines: list[str]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for ln in lines:
            m = var_re.match(ln.strip())
            if m:
                out[m.group(1)] = {tok for tok in m.group(2).split() if tok}
        return out

    om = _parse(old_lines)
    nm = _parse(new_lines)
    removed: list[str] = []
    added: list[str] = []
    for var in dict.fromkeys([*om.keys(), *nm.keys()]):
        oset = om.get(var, set())
        nset = nm.get(var, set())
        rem_clks = sorted(oset - nset)
        add_clks = sorted(nset - oset)
        if rem_clks:
            removed.append(f"{var}: removed {' '.join(rem_clks)}")
        if add_clks:
            added.append(f"{var}: added {' '.join(add_clks)}")
    return removed, added


def _summarize_sdc_cmds(
    removed: list[str], added: list[str]
) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for ln in removed:
        m = _SDC_CMD_HEAD_RE.match(ln)
        if m:
            cmd = m.group(1)
            entry = summary.setdefault(cmd, {"added": 0, "removed": 0})
            entry["removed"] += 1
    for ln in added:
        m = _SDC_CMD_HEAD_RE.match(ln)
        if m:
            cmd = m.group(1)
            entry = summary.setdefault(cmd, {"added": 0, "removed": 0})
            entry["added"] += 1
    return summary


def diff_builds(
    old_path: Path,
    new_path: Path,
    *,
    dialect: str = "synopsys",
    include_comments: bool = False,
) -> BuildDiffReport:
    """Semantically compare two compiled soc_sdc output directories (cuts, clocks, SDC commands)."""
    old_root, old_mf = _resolve_build_root(Path(old_path).resolve())
    new_root, new_mf = _resolve_build_root(Path(new_path).resolve())
    report = BuildDiffReport(old_source=str(old_root), new_source=str(new_root))

    dialects = list(DIALECTS) if dialect == "all" else [dialect]
    old_cuts = old_mf.get("cuts") or {}
    new_cuts = new_mf.get("cuts") or {}

    for cname in dict.fromkeys([*old_cuts.keys(), *new_cuts.keys()]):
        oc = old_cuts.get(cname)
        nc = new_cuts.get(cname)
        if oc is None and nc is not None:
            report.manifest_changes.append(
                DiffChange("cuts", cname, "ADDED", "HIGH", new_record=nc)
            )
            continue
        if nc is None and oc is not None:
            report.manifest_changes.append(
                DiffChange("cuts", cname, "REMOVED", "HIGH", old_record=oc)
            )
            continue
        assert oc is not None and nc is not None

        for meta_field in (
            "partition_views",
            "pruned_crgs",
            "pruned_clocks_by_mode",
            "dynamically_downgraded_hw_reqs",
        ):
            if oc.get(meta_field) != nc.get(meta_field):
                report.manifest_changes.append(
                    DiffChange(
                        section=f"cut:{cname}",
                        key=meta_field,
                        action="MODIFIED",
                        impact="HIGH",
                        field_deltas=[
                            FieldDelta(
                                meta_field, oc.get(meta_field), nc.get(meta_field)
                            )
                        ],
                    )
                )

        for dname in dialects:
            od = (oc.get("dialects") or {}).get(dname) or {}
            nd = (nc.get("dialects") or {}).get(dname) or {}

            # Functional modes & clock lists
            o_fm = od.get("func_modes") or {}
            n_fm = nd.get("func_modes") or {}
            for mname in dict.fromkeys([*o_fm.keys(), *n_fm.keys()]):
                om = o_fm.get(mname)
                nm = n_fm.get(mname)
                o_sdc_rel = ((om.get("sdc_files") or [""])[0]) if om else ""
                n_sdc_rel = ((nm.get("sdc_files") or [""])[0]) if nm else ""
                o_lines = (
                    _extract_semantic_lines(
                        old_root / o_sdc_rel, include_comments=include_comments
                    )
                    if o_sdc_rel
                    else []
                )
                n_lines = (
                    _extract_semantic_lines(
                        new_root / n_sdc_rel, include_comments=include_comments
                    )
                    if n_sdc_rel
                    else []
                )
                rem, add = _multiset_line_diff(o_lines, n_lines)
                if om is None or nm is None or rem or add:
                    action = (
                        "ADDED"
                        if om is None
                        else ("REMOVED" if nm is None else "MODIFIED")
                    )
                    report.file_diffs.append(
                        SdcFileDiff(
                            cut=cname,
                            dialect=dname,
                            kind="func_mode",
                            name=mname,
                            action=action,
                            added_lines=add,
                            removed_lines=rem,
                            cmd_summary=_summarize_sdc_cmds(rem, add),
                        )
                    )

                o_cl_rel = (om.get("clock_list") or "") if om else ""
                n_cl_rel = (nm.get("clock_list") or "") if nm else ""
                o_cl = (
                    _extract_semantic_lines(old_root / o_cl_rel, include_comments=False)
                    if o_cl_rel
                    else []
                )
                n_cl = (
                    _extract_semantic_lines(new_root / n_cl_rel, include_comments=False)
                    if n_cl_rel
                    else []
                )
                rem_c, add_c = _diff_clock_list_lines(o_cl, n_cl)
                if rem_c or add_c:
                    cl_action = (
                        "ADDED"
                        if om is None
                        else ("REMOVED" if nm is None else "MODIFIED")
                    )
                    report.file_diffs.append(
                        SdcFileDiff(
                            cut=cname,
                            dialect=dname,
                            kind="clock_list",
                            name=mname,
                            action=cl_action,
                            added_lines=add_c,
                            removed_lines=rem_c,
                        )
                    )

            # DFT modes (case_file, basic_clks, and load_order)
            o_dm = od.get("dft_modes") or {}
            n_dm = nd.get("dft_modes") or {}
            for dmname in dict.fromkeys([*o_dm.keys(), *n_dm.keys()]):
                om_d = o_dm.get(dmname)
                nm_d = n_dm.get(dmname)
                dm_action = (
                    "ADDED"
                    if om_d is None
                    else ("REMOVED" if nm_d is None else "MODIFIED")
                )
                o_lo = (om_d.get("load_order") or []) if om_d else []
                n_lo = (nm_d.get("load_order") or []) if nm_d else []
                if o_lo != n_lo:
                    report.manifest_changes.append(
                        DiffChange(
                            section=f"cut:{cname}:{dname}:dft:{dmname}",
                            key="load_order",
                            action=dm_action,
                            impact="HIGH",
                            field_deltas=[FieldDelta("load_order", o_lo, n_lo)],
                        )
                    )

                o_case = (om_d.get("case_file") or "") if om_d else ""
                n_case = (nm_d.get("case_file") or "") if nm_d else ""
                o_dl = (
                    _extract_semantic_lines(
                        old_root / o_case, include_comments=include_comments
                    )
                    if o_case
                    else []
                )
                n_dl = (
                    _extract_semantic_lines(
                        new_root / n_case, include_comments=include_comments
                    )
                    if n_case
                    else []
                )
                rem_d, add_d = _multiset_line_diff(o_dl, n_dl)
                if rem_d or add_d:
                    report.file_diffs.append(
                        SdcFileDiff(
                            cut=cname,
                            dialect=dname,
                            kind="dft_case",
                            name=dmname,
                            action=dm_action,
                            added_lines=add_d,
                            removed_lines=rem_d,
                            cmd_summary=_summarize_sdc_cmds(rem_d, add_d),
                        )
                    )

                o_basic = next(
                    (
                        f
                        for f in ((om_d.get("dft_clock_files") or []) if om_d else [])
                        if "basic_clks_" in str(f)
                    ),
                    "",
                )
                n_basic = next(
                    (
                        f
                        for f in ((nm_d.get("dft_clock_files") or []) if nm_d else [])
                        if "basic_clks_" in str(f)
                    ),
                    "",
                )
                if o_basic or n_basic:
                    o_bl = (
                        _extract_semantic_lines(
                            old_root / o_basic, include_comments=include_comments
                        )
                        if o_basic
                        else []
                    )
                    n_bl = (
                        _extract_semantic_lines(
                            new_root / n_basic, include_comments=include_comments
                        )
                        if n_basic
                        else []
                    )
                    rem_b, add_b = _multiset_line_diff(o_bl, n_bl)
                    if rem_b or add_b:
                        b_act = (
                            "ADDED"
                            if not o_basic
                            else ("REMOVED" if not n_basic else "MODIFIED")
                        )
                        report.file_diffs.append(
                            SdcFileDiff(
                                cut=cname,
                                dialect=dname,
                                kind="dft_basic_clks",
                                name=dmname,
                                action=b_act,
                                added_lines=add_b,
                                removed_lines=rem_b,
                                cmd_summary=_summarize_sdc_cmds(rem_b, add_b),
                            )
                        )

    return report


def diff_targets(
    old_path: Path,
    new_path: Path,
    *,
    expand_includes: bool = True,
    dialect: str = "synopsys",
    include_comments: bool = False,
) -> SpecDiffReport | BuildDiffReport:
    """Auto-dispatch diff between two specs (.xlsx/.yaml) or two compiled build directories."""
    p_old = Path(old_path)
    p_new = Path(new_path)
    old_is_b = _is_build_target(p_old)
    new_is_b = _is_build_target(p_new)
    if old_is_b and new_is_b:
        return diff_builds(
            p_old, p_new, dialect=dialect, include_comments=include_comments
        )
    if old_is_b != new_is_b:
        raise ValueError(
            f"Cannot diff a compiled build directory against a spec file: '{p_old}' vs '{p_new}'"
        )
    return diff_specs(p_old, p_new, expand_includes=expand_includes)


def _fmt_val(v: Any) -> str:
    if v is None or v == "":
        return "<empty>"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _compact_record(rec: dict[str, Any] | None) -> str:
    if not rec:
        return ""
    parts = [f"{k}={_fmt_val(v)}" for k, v in rec.items() if v not in (None, "", [])]
    return ", ".join(parts)


def format_diff_text(report: SpecDiffReport | BuildDiffReport) -> str:
    """Format a diff report as clean terminal text for quick human review."""
    lines: list[str] = [
        f"=== soc_sdc {report.kind.upper()} DIFF ===",
        f"OLD: {report.old_source}",
        f"NEW: {report.new_source}",
    ]
    if isinstance(report, SpecDiffReport):
        sc = report.summary_counts()
        lines.append(
            f"Summary: {sc['total']} change(s) "
            f"(+{sc['added']} added, -{sc['removed']} removed, ~{sc['modified']} modified | "
            f"HIGH={sc['high']}, MEDIUM={sc['medium']}, LOW={sc['low']})"
        )
        if not report.changes:
            lines.append("No semantic differences found.")
            return "\n".join(lines)

        cur_sec = ""
        for ch in report.changes:
            if ch.section != cur_sec:
                cur_sec = ch.section
                lines.append("")
                lines.append(f"[{cur_sec}]")
            sym = {"ADDED": "+", "REMOVED": "-", "MODIFIED": "~"}[ch.action]
            lines.append(f"  {sym} [{ch.impact}] {ch.key}")
            if ch.action == "ADDED":
                lines.append(f"      + {_compact_record(ch.new_record)}")
            elif ch.action == "REMOVED":
                lines.append(f"      - {_compact_record(ch.old_record)}")
            else:
                for fd in ch.field_deltas:
                    lines.append(
                        f"      {fd.field_name}: {_fmt_val(fd.old_value)} -> {_fmt_val(fd.new_value)}"
                    )
            for note in ch.review_notes:
                lines.append(f"      ! REVIEW: {note}")
        return "\n".join(lines)

    bc = report.summary_counts()
    lines.append(
        f"Summary: {bc['manifest_changes']} manifest change(s), {bc['file_diffs']} file diff(s)"
    )
    if not report.has_changes:
        lines.append("No semantic build differences found.")
        return "\n".join(lines)

    if report.manifest_changes:
        lines.append("")
        lines.append("[manifest]")
        for ch in report.manifest_changes:
            sym = {"ADDED": "+", "REMOVED": "-", "MODIFIED": "~"}[ch.action]
            lines.append(f"  {sym} [{ch.impact}] {ch.section}.{ch.key}")
            for fd in ch.field_deltas:
                lines.append(
                    f"      {fd.field_name}: {_fmt_val(fd.old_value)} -> {_fmt_val(fd.new_value)}"
                )

    for fd_item in report.file_diffs:
        lines.append("")
        lines.append(
            f"[{fd_item.cut} / {fd_item.dialect} / {fd_item.kind}:{fd_item.name}] ({fd_item.action})"
        )
        if fd_item.cmd_summary:
            cmd_parts = [
                f"{c}(+{v['added']}/-{v['removed']})"
                for c, v in sorted(fd_item.cmd_summary.items())
            ]
            lines.append(f"  Commands: {', '.join(cmd_parts)}")
        for ln in fd_item.removed_lines[:25]:
            lines.append(f"  - {ln}")
        if len(fd_item.removed_lines) > 25:
            lines.append(
                f"  ... ({len(fd_item.removed_lines) - 25} more removed lines)"
            )
        for ln in fd_item.added_lines[:25]:
            lines.append(f"  + {ln}")
        if len(fd_item.added_lines) > 25:
            lines.append(f"  ... ({len(fd_item.added_lines) - 25} more added lines)")
    return "\n".join(lines)


def format_diff_markdown(report: SpecDiffReport | BuildDiffReport) -> str:
    """Format a diff report as PR/signoff-ready Markdown with impact checklist and change tables."""
    lines: list[str] = [
        f"# `soc_sdc` Signoff Review Diff ({report.kind.upper()})",
        "",
        f"- **Old**: `{report.old_source}`",
        f"- **New**: `{report.new_source}`",
    ]
    if isinstance(report, SpecDiffReport):
        sc = report.summary_counts()
        lines.append(
            f"- **Summary**: **{sc['total']}** change(s) "
            f"(`+{sc['added']}` added, `-{sc['removed']}` removed, `~{sc['modified']}` modified) — "
            f"**HIGH**: `{sc['high']}`, **MEDIUM**: `{sc['medium']}`, **LOW**: `{sc['low']}`"
        )
        lines.append("")
        if not report.changes:
            lines.append("> No semantic differences found.")
            lines.append("")
            return "\n".join(lines)

        high_changes = [c for c in report.changes if c.impact == "HIGH"]
        if high_changes:
            lines.append("## High-Impact Signoff Checklist")
            lines.append("")
            for hc in high_changes:
                note_s = f" — *{'; '.join(hc.review_notes)}*" if hc.review_notes else ""
                lines.append(
                    f"- [ ] `[{hc.action}]` `{hc.section}` / `{hc.key}`{note_s}"
                )
            lines.append("")

        lines.append("## Detailed Changes by Section")
        lines.append("")
        lines.append("| Impact | Section | Action | Key | Details |")
        lines.append("| :---: | :--- | :---: | :--- | :--- |")
        for ch in report.changes:
            if ch.action == "ADDED":
                detail = _compact_record(ch.new_record)
            elif ch.action == "REMOVED":
                detail = _compact_record(ch.old_record)
            else:
                detail = "; ".join(
                    f"`{d.field_name}`: `{_fmt_val(d.old_value)}` -> `{_fmt_val(d.new_value)}`"
                    for d in ch.field_deltas
                )
            if ch.review_notes:
                detail += " **REVIEW: " + "; ".join(ch.review_notes) + "**"
            detail = detail.replace("|", r"\|")
            lines.append(
                f"| **{ch.impact}** | `{ch.section}` | `{ch.action}` | `{ch.key}` | {detail} |"
            )
        lines.append("")
        return "\n".join(lines)

    bc = report.summary_counts()
    lines.append(
        f"- **Summary**: **{bc['manifest_changes']}** manifest change(s), **{bc['file_diffs']}** SDC/clock-list diff(s)"
    )
    lines.append("")
    if not report.has_changes:
        lines.append("> No semantic build differences found.")
        lines.append("")
        return "\n".join(lines)

    if report.manifest_changes:
        lines.append("## Manifest & Cut Changes")
        lines.append("")
        lines.append("| Impact | Scope | Action | Field | Delta |")
        lines.append("| :---: | :--- | :---: | :--- | :--- |")
        for ch in report.manifest_changes:
            delta = (
                "; ".join(
                    f"`{_fmt_val(d.old_value)}` -> `{_fmt_val(d.new_value)}`"
                    for d in ch.field_deltas
                )
                or ch.action
            )
            delta_esc = delta.replace("|", r"\|")
            lines.append(
                f"| **{ch.impact}** | `{ch.section}` | `{ch.action}` | `{ch.key}` | {delta_esc} |"
            )
        lines.append("")

    if report.file_diffs:
        lines.append("## SDC & Clock-List Command Diffs")
        lines.append("")
        for fd_item in report.file_diffs:
            lines.append(
                f"### `{fd_item.cut}` / `{fd_item.dialect}` / `{fd_item.kind}:{fd_item.name}` (`{fd_item.action}`)"
            )
            lines.append("")
            if fd_item.cmd_summary:
                cmd_parts = [
                    f"`{c}` (`+{v['added']}/-{v['removed']}`)"
                    for c, v in sorted(fd_item.cmd_summary.items())
                ]
                lines.append(f"- **Affected Commands**: {', '.join(cmd_parts)}")
                lines.append("")
            lines.append("```diff")
            for ln in fd_item.removed_lines[:40]:
                lines.append(f"- {ln}")
            if len(fd_item.removed_lines) > 40:
                lines.append(
                    f"# ... ({len(fd_item.removed_lines) - 40} more removed lines)"
                )
            for ln in fd_item.added_lines[:40]:
                lines.append(f"+ {ln}")
            if len(fd_item.added_lines) > 40:
                lines.append(
                    f"# ... ({len(fd_item.added_lines) - 40} more added lines)"
                )
            lines.append("```")
            lines.append("")

    return "\n".join(lines)


def format_diff_json(report: SpecDiffReport | BuildDiffReport) -> str:
    """Format a diff report as structured JSON for CI bots or LLM review."""
    payload = asdict(report)
    payload["summary"] = report.summary_counts()
    return json.dumps(payload, indent=2, ensure_ascii=False)
