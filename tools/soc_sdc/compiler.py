"""9-Section pure-static SDC compiler, DFT 5-mode compiler, clock lists, and physical skeletons."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .audit import generate_audit_report, generate_self_check_script
from .cut_engine import (
    ActiveCutScope,
    build_hierarchy_tree,
    check_etm_reverse_clocks,
    collect_active_cut_scope,
    compute_pruned_clks,
    compute_pruned_crgs,
    prune_and_split_crg_core_sdc,
    prune_crg_dft_sdc,
)
from .dialects import DialectSpec, get_dialect
from .domain_solver import SolvedClockRelations, solve_surviving_clock_relations
from .linter import run_static_lint
from .model import (
    DFT_MODES,
    DIALECTS,
    AuditCheckItem,
    BuildResult,
    CompiledDftResult,
    CompiledModeResult,
    CrgHwReqInfo,
    CrgViewSnapshot,
    CutBuildResult,
    CutProfile,
    InstanceSpec,
    LinkSpec,
    LintIssue,
    MacroClockSpec,
    ModeRow,
    SocSdcSpec,
    SubsysHandoff,
    UpstreamCrgManifest,
    UpstreamPinmuxManifest,
    escape_tcl_brackets,
    hier_prefix,
    join_hier,
    mode_in_scope,
    norm_hier,
    parse_kv_params,
    sanitize_ident,
)
from .text_rules import parse_cuts_yaml
from .upstream import (
    dump_subsys_handoff,
    expand_pinmux_sdc,
    load_and_strip_crg_sdc,
    load_crg_manifest,
    load_pinmux_manifest,
    resolve_crg_sdc_path,
    resolve_pinmux_sdc_path,
    resolve_pinmux_signal,
)

_TEMPLATES_DIR = Path(__file__).parent / "templates"


def _fmt_wf(period: float, duty_pct: float) -> str:
    fall = period * (duty_pct / 100.0)
    return f"{{0.0000 {fall:.4f}}}"


def _subst_template(text: str, mapping: dict[str, str]) -> str:
    out = text
    for k, v in mapping.items():
        out = out.replace(f"${{{k}}}", v)
    return out


def _load_template(kind: str, name: str, base_dir: Path) -> str:
    """Load built-in templates/<kind>/<name>.{tcl,sdc} or external file path."""
    cand_ext = (base_dir / name).resolve()
    if cand_ext.is_file():
        return cand_ext.read_text(encoding="utf-8")
    tdir = _TEMPLATES_DIR / kind
    for suf in ("", ".tcl", ".sdc"):
        p = tdir / f"{name}{suf}"
        if p.is_file():
            return p.read_text(encoding="utf-8")
    raise FileNotFoundError(
        f"Template '{name}' ({kind}) not found under {tdir} or {base_dir}"
    )


def _lookup_ci(mapping: dict[str, str], key: str) -> str | None:
    if key in mapping:
        return mapping[key]
    kl = key.lower()
    for k, v in mapping.items():
        if k.lower() == kl:
            return v
    return None


def _resolve_ext_dft_files(spec: SocSdcSpec, dft_mode: str) -> list[str]:
    out: list[str] = []
    for inst in spec.instances:
        if inst.inst_type != "EXT_DFT_SDC" or not inst.manifest_or_file:
            continue
        for entry in inst.manifest_or_file.split(";"):
            tok = entry.strip()
            if not tok or ":" not in tok:
                continue
            mname, fpath = tok.split(":", 1)
            if mname.strip().lower() == dft_mode.lower():
                out.append(fpath.strip())
    return out


def _resolve_raw_ip_lines(
    ip: InstanceSpec, issues: list[LintIssue] | None = None
) -> list[str]:
    if not ip.manifest_or_file:
        return []
    p = Path(ip.manifest_or_file)
    if not p.is_file():
        if issues is not None:
            issues.append(
                LintIssue(
                    "SOC-L08",
                    "ERROR",
                    f"RAW_IP '{ip.inst_id}' SDC file not found: {p}",
                    ip.inst_id,
                )
            )
        return [f"# ERROR: RAW_IP SDC file not found: {p}"]
    raw = p.read_text(encoding="utf-8").splitlines()
    out: list[str] = [
        f"# RAW_IP: {ip.inst_id} ({ip.integration_mode}, hier={ip.hier_path or '<root>'})"
    ]
    hier = norm_hier(ip.hier_path)
    var = ip.hier_var_name.strip()
    for line in raw:
        rendered = line
        if ip.integration_mode == "HIER_VAR" and var:
            rendered = rendered.replace(f"${{{var}}}", hier).replace(f"${var}", hier)
        out.append(rendered)
    return out


_RAW_GUARD_CMDS = (
    "set_false_path ",
    "set_multicycle_path ",
    "set_case_analysis ",
    "set_max_delay ",
    "set_min_delay ",
)
_OBJ_QUERY_RE = re.compile(r"\[(?:get_cells|get_pins|get_ports)\b")


def _extract_top_level_obj_queries(stmt: str) -> list[tuple[int, int, str]]:
    """Find balanced top-level [get_cells|get_pins|get_ports ...] spans in a single SDC line."""
    spans: list[tuple[int, int, str]] = []
    pos = 0
    n = len(stmt)
    while pos < n:
        m = _OBJ_QUERY_RE.search(stmt, pos)
        if not m:
            break
        depth = 0
        in_quote = False
        brace_depth = 0
        i = m.start()
        end_idx = -1
        while i < n:
            ch = stmt[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"' and brace_depth == 0:
                in_quote = not in_quote
            elif not in_quote:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}" and brace_depth > 0:
                    brace_depth -= 1
                elif brace_depth == 0:
                    if ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth -= 1
                        if depth == 0:
                            end_idx = i
                            break
            i += 1
        if end_idx < 0:
            break
        spans.append((m.start(), end_idx + 1, stmt[m.start() : end_idx + 1]))
        pos = end_idx + 1
    return spans


def _guard_raw_sdc_exception(
    stmt: str,
    *,
    ex_idx: int,
    dialect: DialectSpec,
) -> tuple[list[str], list[str]]:
    """Guard inline get_cells/get_pins/get_ports queries in single-line RAW_SDC exceptions.

    Returns (emitted_lines, audit_query_exprs).
    """
    stripped = stmt.strip()
    spans = _extract_top_level_obj_queries(stmt)
    audit_exprs = [q for _, _, q in spans]
    if (
        not spans
        or "\n" in stripped
        or ";" in stripped
        or not stripped.startswith(_RAW_GUARD_CMDS)
    ):
        return [stmt], audit_exprs

    setup_lines: list[str] = []
    guard_vars: list[str] = []
    rebuilt: list[str] = []
    last = 0
    for q_idx, (s_pos, e_pos, q_expr) in enumerate(spans, 1):
        vname = f"_ex_raw_{ex_idx}_{q_idx}"
        setup_lines.append(f"set {vname} {q_expr}")
        guard_vars.append(vname)
        rebuilt.append(stmt[last:s_pos])
        rebuilt.append(f"${vname}")
        last = e_pos
    rebuilt.append(stmt[last:])
    guarded_cmd = "".join(rebuilt)
    cond = " && ".join(f"[{dialect.sizeof} ${v}] > 0" for v in guard_vars)
    lines = [
        *setup_lines,
        f"if {{{cond}}} {{",
        f"    {guarded_cmd}",
        "}",
        f"unset -nocomplain {' '.join(guard_vars)}",
    ]
    return lines, audit_exprs


def _resolve_exception_obj(
    tok: str,
    *,
    subsys_hier: str,
    surviving_clks: set[str],
    ex_id: str,
    issues: list[LintIssue],
) -> tuple[str | None, str | None]:
    """Smart object inference per Spec §3.1.

    Returns (tcl_expr, audit_query_expr).
    """
    t = tok.strip()
    if not t:
        return None, None

    hp = hier_prefix(subsys_hier)
    if t.startswith("["):
        expr = t.replace("${_hier}", hp)
        return expr, expr

    if t.startswith("clk:"):
        name = t[4:].strip()
        return f"[get_clocks {name}]", None
    if t.startswith("port:"):
        name = t[5:].strip()
        expr = f"[get_ports {name}]"
        return expr, expr
    if t.startswith("cell:"):
        rel = t[5:].strip().lstrip("/")
        expr = f'[get_cells -quiet "{escape_tcl_brackets(hp + rel)}"]'
        return expr, expr
    if t.startswith("pin:"):
        rel = t[4:].strip().lstrip("/")
        expr = f'[get_pins -quiet "{escape_tcl_brackets(hp + rel)}"]'
        return expr, expr
    if t.startswith("top_cell:"):
        pat = t[9:].strip().lstrip("/")
        expr = f'[get_cells -quiet "{escape_tcl_brackets(pat)}"]'
        return expr, expr
    if t.startswith("top_pin:"):
        pat = t[8:].strip().lstrip("/")
        expr = f'[get_pins -quiet "{escape_tcl_brackets(pat)}"]'
        return expr, expr

    # Unprefixed smart inference
    if t in surviving_clks:
        return f"[get_clocks {t}]", None
    if "/" in t:
        full = hp + t.lstrip("/")
        esc = escape_tcl_brackets(full)
        if full.endswith(("_reg", "_reg*")):
            expr = f'[get_cells -quiet "{esc}"]'
        else:
            expr = f'[get_pins -quiet "{esc}"]'
        return expr, expr

    # SOC-L10: bare unknown identifier
    issues.append(
        LintIssue(
            "SOC-L10",
            "ERROR",
            f"Exception '{ex_id}' has unprefixed bare token '{t}' (neither a surviving clock nor a '/' path; use clk:/port:/cell:/pin:)",
            ex_id,
        )
    )
    return None, None


def _emit_ext_hw_req(
    hw: CrgHwReqInfo,
    *,
    link: LinkSpec | None,
    crg_hp: str,
    captures: list[str],
    solved: SolvedClockRelations,
    dialect: DialectSpec,
    idx: int,
) -> tuple[list[str], AuditCheckItem | None, dict[str, Any]]:
    """Emit exact single-bit EXT_HW_REQ set_max_delay per Spec §6.2."""
    port = hw.port
    if link is None or not link.peer_clk_or_pattern.strip():
        return (
            [
                f"# UNBOUND EXT_HW_REQ '{port}' (no 4_Links launch clock or ASYNC waiver)"
            ],
            None,
            {"port": port, "status": "UNBOUND", "crg_id": hw.crg_id},
        )

    peer = link.peer_clk_or_pattern.strip()
    if peer.upper() == "ASYNC":
        return (
            [
                f"# EXT_HW_REQ '{port}' explicitly marked ASYNC (waived by {link.link_id})"
            ],
            None,
            {
                "port": port,
                "status": "ASYNC_WAIVED",
                "link_id": link.link_id,
                "crg_id": hw.crg_id,
            },
        )

    src_clk = peer
    if not captures:
        return (
            [f"# Skipped EXT_HW_REQ '{port}' (capture clock gated OFF in this mode)"],
            None,
            {
                "port": port,
                "status": "CAPTURE_GATED_OFF",
                "src_clk": src_clk,
                "crg_id": hw.crg_id,
            },
        )

    if any(solved.relations.is_same_clock_group(src_clk, cap) for cap in captures):
        return (
            [f"# Retain synchronous setup on mixed/same-domain EXT_HW_REQ: {port}"],
            None,
            {
                "port": port,
                "status": "SAME_DOMAIN_SKIP",
                "src_clk": src_clk,
                "dst_clks": captures,
                "crg_id": hw.crg_id,
            },
        )

    if all(solved.relations.is_exclusive_pair(src_clk, cap) for cap in captures):
        return (
            [f"# Skipped EXT_HW_REQ '{port}' (exclusive with all capture clocks)"],
            None,
            {
                "port": port,
                "status": "EXCLUSIVE_SKIP",
                "src_clk": src_clk,
                "crg_id": hw.crg_id,
            },
        )

    t_src = solved.clock_periods_ns.get(src_clk)
    cap_periods = [
        solved.clock_periods_ns[c] for c in captures if c in solved.clock_periods_ns
    ]
    if t_src is None or not cap_periods:
        return (
            [
                f"# Skipped EXT_HW_REQ '{port}' (missing period for src '{src_clk}' or captures {captures})"
            ],
            None,
            {
                "port": port,
                "status": "MISSING_PERIOD",
                "src_clk": src_clk,
                "dst_clks": captures,
            },
        )

    budget = min(t_src, min(cap_periods))
    insts = hw.sync_inst_variants or [f"u_clk_tree/u_sync_{port}"]
    sufs = hw.data_pin_suffixes or ["/d_async"]

    data_pins = [
        f'"{escape_tcl_brackets(crg_hp + inst + suf)}"'
        for inst in insts
        for suf in sufs
    ]

    sync_cells: list[str] = []
    if hw.is_vector and hw.bit_index is not None:
        b = hw.bit_index
        for inst in insts:
            for pat in (
                f"{crg_hp}{inst}/gen_sync_bit[{b}]/sync_ff0_q_reg*",
                f"{crg_hp}{inst}/gen_sync_bit[{b}].sync_ff0_q_reg*",
                f"{crg_hp}{inst}/gen_sync_bit[{b}]/gen_rst*/u_sync_cell",
                f"{crg_hp}{inst}/gen_sync_bit[{b}].gen_rst*.u_sync_cell",
            ):
                sync_cells.append(f'"{escape_tcl_brackets(pat)}"')
    else:
        for inst in insts:
            for pat in (
                f"{crg_hp}{inst}/sync_ff0_q_reg*",
                f"{crg_hp}{inst}/u_sync_cell",
                f"{crg_hp}{inst}/gen_sync_bit*sync_ff0_q_reg*",
                f"{crg_hp}{inst}/gen_sync_bit*/sync_ff0_q_reg*",
                f"{crg_hp}{inst}/gen_sync_bit*gen_rst*.u_sync_cell",
                f"{crg_hp}{inst}/gen_sync_bit*/gen_rst*/u_sync_cell",
            ):
                sync_cells.append(f'"{escape_tcl_brackets(pat)}"')

    dv = f"_ext_hw_data_{idx}"
    cv = f"_ext_hw_cell_{idx}"
    pv = f"_ext_hw_pin_{idx}"

    data_expr = f"[get_pins -quiet [list {' '.join(data_pins)}]]"
    cell_expr = f"[get_cells -quiet [list {' '.join(sync_cells)}]]"
    pin_expr = f'[get_pins -quiet -of_objects ${cv} -filter "{dialect.filter_sync_in}"]'

    lines: list[str] = [
        f"# EXT_HW_REQ '{port}' ({link.link_id}): {src_clk} -> {captures} budget={budget:.4f}ns",
        f"set {dv} {data_expr}",
        f"set {cv} {cell_expr}",
        *dialect.guard_nonempty(
            cv,
            [
                f"set {pv} {pin_expr}",
                *dialect.guard_nonempty(
                    pv,
                    [
                        f"if {{[{dialect.sizeof} ${dv}] > 0}} {{",
                        f"    set_max_delay {budget:.4f} {dialect.opt_max_delay} -from [get_clocks {src_clk}] -through ${dv} -to ${pv}",
                        "} else {",
                        f"    set_max_delay {budget:.4f} {dialect.opt_max_delay} -from [get_clocks {src_clk}] -to ${pv}",
                        "}",
                    ],
                ),
            ],
        ),
        f"unset -nocomplain {dv} {cv} {pv}",
    ]
    audit_item = AuditCheckItem(
        rule_id=link.link_id,
        kind="EXT_HW_REQ",
        expr=cell_expr,
        description=f"EXT_HW_REQ {port} ({src_clk} -> {','.join(captures)})",
    )
    ledger = {
        "port": port,
        "status": "EMITTED",
        "link_id": link.link_id,
        "src_clk": src_clk,
        "dst_clks": captures,
        "budget_ns": round(budget, 4),
        "is_vector": hw.is_vector,
        "bit_index": hw.bit_index,
        "crg_id": hw.crg_id,
    }
    return lines, audit_item, ledger


def _emit_clken_mcp(
    lk: LinkSpec,
    *,
    crg_manifest: UpstreamCrgManifest,
    crg_hp: str,
    view: CrgViewSnapshot,
    pruned_crgs: set[str],
    dialect: DialectSpec,
    idx: int,
) -> tuple[list[str], AuditCheckItem | None, dict[str, Any]]:
    sig = lk.crg_signal
    info = crg_manifest.clken_outputs.get(sig)
    if info is None:
        return (
            [],
            None,
            {"link_id": lk.link_id, "signal": sig, "status": "MISSING_IN_CRG"},
        )
    if info.crg_id and info.crg_id in pruned_crgs:
        return [], None, {"link_id": lk.link_id, "signal": sig, "status": "PRUNED_CRG"}

    ratio = view.clken_ratios.get(sig, info.default_ratio)
    parents = view.clken_parent_clocks.get(sig, [])
    if ratio is None or ratio <= 1 or not parents:
        reason = f"ratio={ratio}" if (ratio is None or ratio <= 1) else "no_parent_clks"
        return (
            [f"# Skipped CLKEN '{sig}' ({lk.link_id}): {reason}"],
            None,
            {
                "link_id": lk.link_id,
                "signal": sig,
                "status": f"SKIPPED_{reason.upper()}",
            },
        )

    hold_n = ratio - 1
    en_pin = escape_tcl_brackets(f"{crg_hp}{info.clken_pin}")
    hp_sub = hier_prefix(lk.subsys_hier)
    raw_pats = [p.strip() for p in lk.peer_clk_or_pattern.split(";") if p.strip()]
    esc_pats = [escape_tcl_brackets(hp_sub + p.lstrip("/")) for p in raw_pats]
    reg_expr = dialect.cell_subtree_expr(esc_pats, seq_only=True)
    en_expr = f'[get_pins -quiet "{en_pin}"]'

    rv = f"_clken_regs_{idx}"
    ev = f"_clken_pin_{idx}"
    lines = [
        f"# CLKEN '{sig}' ({lk.link_id}): ratio=/{ratio} parents={parents}",
        f"set {rv} {reg_expr}",
        f"set {ev} {en_expr}",
        *dialect.guard_nonempty(
            rv,
            [
                f"set_multicycle_path {ratio} -setup -from ${rv} -to ${rv}",
                f"set_multicycle_path {hold_n} -hold -from ${rv} -to ${rv}",
                *dialect.guard_nonempty(
                    ev,
                    [
                        f"set_multicycle_path 1 -setup -through ${ev} -to ${rv}",
                        f"set_multicycle_path 0 -hold -through ${ev} -to ${rv}",
                    ],
                ),
            ],
        ),
        f"unset -nocomplain {rv} {ev}",
    ]
    audit_item = AuditCheckItem(
        rule_id=lk.link_id,
        kind="CLKEN",
        expr=reg_expr,
        description=f"CLKEN {sig} ratio=/{ratio} consumers",
    )
    ledger = {
        "link_id": lk.link_id,
        "signal": sig,
        "status": "EMITTED",
        "ratio": ratio,
        "clken_pin": en_pin,
        "patterns": esc_pats,
    }
    return lines, audit_item, ledger


def _target_dict_to_tcl(t: dict[str, Any], crg_hp: str) -> str | None:
    """Convert a soc_crg v1.2 clock_sources target dict to a Tcl get_pins/get_ports expr."""
    kind = str(t.get("kind") or "").lower()
    path = str(t.get("path") or "")
    if kind == "port" and path:
        return f"[get_ports {path}]"
    if kind == "pin" and path:
        return f'[get_pins "{escape_tcl_brackets(crg_hp + path)}"]'
    pin = str(t.get("pin") or t.get("rel_pin") or "")
    if pin:
        return f'[get_pins "{escape_tcl_brackets(crg_hp + pin)}"]'
    port = str(t.get("port") or "")
    if port:
        return f"[get_ports {port}]"
    return None


def _find_gen_clk_target_in_body(ref_clk: str, crg_body_lines: list[str]) -> str | None:
    """Extract target [get_pins|get_ports ...] of a generated clock from surviving CRG body lines."""
    pat = re.compile(
        rf"(?m)^create_generated_clock\s+-name\s+{re.escape(ref_clk)}\b.*(\[get_(?:pins|ports)\s+[^\]]+\])\s*$"
    )
    for line in crg_body_lines:
        m = pat.match(line.strip())
        if m:
            return m.group(1)
    return None


def _find_real_source_pin(
    ref_clk: str,
    solved: SolvedClockRelations,
    macro_clocks: list[MacroClockSpec],
    crg_hp: str,
    pruned_crgs: set[str],
    virtual_clocks: set[str],
    crg_body_lines: list[str] | None = None,
) -> tuple[str | None, str | None]:
    """Return (tcl_source_expr, error_reason) for SYS_SYNC derived I/O clock."""
    if ref_clk in virtual_clocks:
        return (
            None,
            f"Ref_Clock '{ref_clk}' is VIRTUAL and cannot source a derived I/O clock",
        )

    src_info = solved.clock_sources.get(ref_clk) or {}
    targets = src_info.get("targets") or []
    for t in targets:
        if isinstance(t, dict):
            if str(t.get("crg_id") or "") in pruned_crgs:
                continue
            expr = _target_dict_to_tcl(t, crg_hp)
            if expr:
                return expr, None
    if isinstance(src_info.get("pin"), str) and src_info["pin"]:
        return f'[get_pins "{escape_tcl_brackets(crg_hp + src_info["pin"])}"]', None
    if isinstance(src_info.get("port"), str) and src_info["port"]:
        return f"[get_ports {src_info['port']}]", None

    # Fallback for generated clocks omitted from soc_crg v1.2 clock_sources
    if crg_body_lines:
        gen_tgt = _find_gen_clk_target_in_body(ref_clk, crg_body_lines)
        if gen_tgt:
            return gen_tgt, None

    for mc in macro_clocks:
        if mc.clk_name == ref_clk:
            if mc.target_type == "VIRTUAL":
                return None, f"Ref_Clock '{ref_clk}' is VIRTUAL"
            if mc.target_type == "PORT":
                return f"[get_ports {mc.rel_pin_or_port}]", None
            hp = hier_prefix(mc.abs_hier)
            return f'[get_pins "{escape_tcl_brackets(hp + mc.rel_pin_or_port)}"]', None

    return None, f"No surviving source_pin found for Ref_Clock '{ref_clk}'"


def _resolve_budget_ns(raw: str, period_ns: float | None) -> float | None:
    s = raw.strip()
    if not s:
        return None
    if s.endswith("%"):
        if period_ns is None:
            return None
        return float(s[:-1].strip()) * 0.01 * period_ns
    return float(s)


def _emit_clock_list_tcl(
    cut_name: str, mode_name: str, solved: SolvedClockRelations
) -> str:
    lines = [
        f"# AUTO-GENERATED by soc_sdc v{__version__} (Cut: {cut_name} | Mode: {mode_name})",
        f"set SOC_ALL_CLKS  [list {' '.join(solved.all_clocks)}]",
        f"set SOC_REAL_CLKS [list {' '.join(solved.real_clocks)}]",
        f"set SOC_VCLKS     [list {' '.join(solved.virtual_clocks)}]",
    ]
    for dom, clist in solved.domain_to_clocks.items():
        var = f"SOC_DOM_{sanitize_ident(dom)}"
        lines.append(f"set {var} [list {' '.join(clist)}]")
    lines.append("")
    return "\n".join(lines)


def _wrap_innovus_mmmc_guard(body_lines: list[str]) -> str:
    """Wrap physical stage SDC commands with Innovus MMMC interactive-mode guard/restore."""
    indented = "\n".join(f"    {ln}" for ln in body_lines)
    return (
        "if {[llength $SOC_REAL_CLKS] > 0} {\n"
        "    set _soc_icm_restore 0\n"
        "    if {[info commands set_interactive_constraint_modes] ne {} && [info commands all_constraint_modes] ne {}} {\n"
        "        set _soc_prev_icm {}\n"
        "        if {[info commands get_interactive_constraint_modes] ne {}} {\n"
        "            set _soc_prev_icm [get_interactive_constraint_modes]\n"
        "        } elseif {[info commands get_db] ne {}} {\n"
        "            catch {set _soc_prev_icm [get_db interactive_constraint_modes]}\n"
        "        }\n"
        "        if {[llength $_soc_prev_icm] == 0} {\n"
        "            set _soc_active_cm [all_constraint_modes -active]\n"
        "            if {[llength $_soc_active_cm] > 0} {\n"
        "                set_interactive_constraint_modes $_soc_active_cm\n"
        "                set _soc_icm_restore 1\n"
        "            }\n"
        "        }\n"
        "    }\n"
        f"{indented}\n"
        "    if {$_soc_icm_restore} {\n"
        "        set_interactive_constraint_modes {}\n"
        "    }\n"
        "    unset -nocomplain _soc_icm_restore _soc_prev_icm _soc_active_cm\n"
        "}\n"
    )


def _write_physical_skeletons(out_dir: Path) -> dict[str, Path]:
    pdir = out_dir / "physical"
    pdir.mkdir(parents=True, exist_ok=True)

    pre_cts = pdir / "stage_pre_cts.tcl"
    pre_cts.write_text(
        "# AUTO-GENERATED by soc_sdc v2.0 (Pre-CTS physical skeleton)\n"
        "# Applies ideal clock latency/transition ONLY to real clocks (excludes SOC_VCLKS).\n"
        "if {![info exists SOC_REAL_CLKS]} {\n"
        '    error "SOC_REAL_CLKS not defined; source clock_lists/<mode>_clocks.tcl first"\n'
        "}\n"
        + _wrap_innovus_mmmc_guard(
            [
                "set_clock_latency -source 0.0 [get_clocks $SOC_REAL_CLKS]",
                "set_clock_transition 0.1 [get_clocks $SOC_REAL_CLKS]",
            ]
        ),
        encoding="utf-8",
    )

    post_cts = pdir / "stage_post_cts.tcl"
    post_cts.write_text(
        "# AUTO-GENERATED by soc_sdc v2.0 (Post-CTS physical skeleton)\n"
        "# Sets propagated clocks ONLY on real clocks (never [all_clocks]).\n"
        "if {![info exists SOC_REAL_CLKS]} {\n"
        '    error "SOC_REAL_CLKS not defined; source clock_lists/<mode>_clocks.tcl first"\n'
        "}\n"
        + _wrap_innovus_mmmc_guard(
            [
                "set_propagated_clock [get_clocks $SOC_REAL_CLKS]",
            ]
        ),
        encoding="utf-8",
    )

    corner = pdir / "corner_template.tcl"
    corner.write_text(
        "# AUTO-GENERATED by soc_sdc v2.0 (PD/STA Signoff Corner Template)\n"
        "# Fill in corner-specific values below in your backend flow.\n"
        "#\n"
        "# 1. Separate clock/data max transition:\n"
        "# set_max_transition <clk_slew_ns> -clock_path [get_clocks $SOC_REAL_CLKS]\n"
        "# set_max_transition <data_slew_ns> -data_path [current_design]\n"
        "#\n"
        "# 2. 4D OCV Derate / POCV / AOCV:\n"
        "# set_timing_derate -early <val> -clock -cell_delay\n"
        "# set_timing_derate -late  <val> -clock -cell_delay\n"
        "# set_timing_derate -early <val> -data  -cell_delay\n"
        "# set_timing_derate -late  <val> -data  -net_delay\n"
        "# read_aocvm / read_pocvm <table_file>\n"
        "#\n"
        "# 3. Integrated Clock Gating (ICG) check:\n"
        "# set_clock_gating_check -setup <val> -hold <val> [current_design]\n"
        "#\n"
        "# 4. Uncertainty (intra-domain setup/hold & inter-clock derived):\n"
        "# set_clock_uncertainty -setup <val> [get_clocks $SOC_REAL_CLKS]\n"
        "# set_clock_uncertainty -hold  <val> [get_clocks $SOC_REAL_CLKS]\n",
        encoding="utf-8",
    )
    return {"pre_cts": pre_cts, "post_cts": post_cts, "corner_template": corner}


def _rebase_rel_path(raw_path: str, src_base: Path, dst_base: Path) -> str:
    if not raw_path:
        return ""
    p = Path(raw_path)
    abs_p = p.resolve() if p.is_absolute() else (src_base / p).resolve()
    try:
        return Path(os.path.relpath(abs_p, dst_base.resolve())).as_posix()
    except ValueError:
        return str(abs_p)


def _build_subsys_handoff(spec: SocSdcSpec, handoff_out_path: Path) -> SubsysHandoff:
    """Build strictly self-only <subsys>_handoff.yaml with paths rebased to handoff_out_path.parent."""
    src_base = spec.source_path.parent if spec.source_path else Path.cwd()
    dst_base = handoff_out_path.parent
    hard_macros: list[dict[str, Any]] = []
    raw_ips: list[dict[str, Any]] = []
    child_subsystems: list[dict[str, Any]] = []
    for inst in spec.instances:
        if inst.inst_type == "HARD_MACRO":
            hard_macros.append(
                {"inst_id": inst.inst_id, "rel_hier": norm_hier(inst.hier_path)}
            )
        elif inst.inst_type == "RAW_IP":
            raw_ips.append(
                {
                    "inst_id": inst.inst_id,
                    "rel_hier": norm_hier(inst.hier_path),
                    "integration_mode": inst.integration_mode or "HIER_VAR",
                    "hier_var_name": inst.hier_var_name,
                    "sdc_file": _rebase_rel_path(
                        inst.manifest_or_file, src_base, dst_base
                    ),
                }
            )
        elif inst.inst_type == "SUBSYS":
            child_subsystems.append(
                {
                    "inst_id": inst.inst_id,
                    "rel_hier": norm_hier(inst.hier_path),
                    "handoff_file": _rebase_rel_path(
                        inst.manifest_or_file, src_base, dst_base
                    ),
                    "default_cut": inst.default_cut or "rtl",
                }
            )

    macro_clocks = [
        {
            "clk_name": mc.clk_name,
            "inst_id": mc.inst_id,
            "target_type": mc.target_type,
            "rel_pin_or_port": mc.rel_pin_or_port,
            "period_ns": mc.period_ns,
            "duty_pct": mc.duty_pct,
            "domain": mc.domain,
            "mode_scope": mc.mode_scope,
            "cut_scope": mc.cut_scope,
            "notes": mc.notes,
        }
        for mc in spec.macro_clocks
    ]
    links = [
        {
            "link_id": lk.link_id,
            "kind": lk.kind,
            "mode_scope": lk.mode_scope,
            "view_scope": lk.view_scope,
            "crg_inst": lk.crg_inst,
            "crg_signal": lk.crg_signal,
            "peer_pattern": lk.peer_clk_or_pattern,
            "owner": lk.owner,
            "reason": lk.reason,
        }
        for lk in spec.links
    ]
    cdc_rules = [
        {
            "rule_id": cr.rule_id,
            "type": cr.rule_type,
            "mode_scope": cr.mode_scope,
            "view_scope": cr.view_scope,
            "src_clk": cr.src_clk,
            "dst_clk": cr.dst_clk,
            "ref_or_template_or_file": cr.ref_or_template_or_file,
            "target_pattern": cr.target_pattern,
            "stages": cr.stages,
            "margin": cr.margin,
            "bus_factor": cr.bus_factor,
            "owner": cr.owner,
            "reason": cr.reason,
        }
        for cr in spec.cdc_rules
    ]
    exceptions = [
        {
            "ex_id": ex.ex_id,
            "type": ex.ex_type,
            "mode_scope": ex.mode_scope,
            "stage_scope": ex.stage_scope,
            "view_scope": ex.view_scope,
            "from_obj": ex.from_obj,
            "through_obj": ex.through_obj,
            "to_obj": ex.to_obj,
            "value_or_sdc": ex.value_or_sdc,
            "owner": ex.owner,
            "reason": ex.reason,
            "source_file": ex.source_file,
        }
        for ex in spec.exceptions
    ]
    return SubsysHandoff(
        schema_version="2.0",
        subsys_name=spec.overview.chip_name,
        top_module=spec.overview.top_module,
        spec_sha256=spec.spec_sha256,
        hard_macros=hard_macros,
        raw_ips=raw_ips,
        child_subsystems=child_subsystems,
        macro_clocks=macro_clocks,
        links=links,
        cdc_rules=cdc_rules,
        exceptions=exceptions,
    )


def _find_crg_and_pinmux(
    spec: SocSdcSpec,
) -> tuple[
    tuple[InstanceSpec | None, UpstreamCrgManifest | None],
    tuple[InstanceSpec | None, UpstreamPinmuxManifest | None],
]:
    base_dir = spec.source_path.parent if spec.source_path else Path.cwd()
    crg_inst: InstanceSpec | None = None
    crg_mf: UpstreamCrgManifest | None = None
    pmx_inst: InstanceSpec | None = None
    pmx_mf: UpstreamPinmuxManifest | None = None

    for inst in spec.instances:
        if inst.inst_type == "CRG" and crg_inst is None:
            crg_inst = inst
            if inst.manifest_or_file:
                crg_mf = load_crg_manifest((base_dir / inst.manifest_or_file).resolve())
        elif inst.inst_type == "PINMUX" and pmx_inst is None:
            pmx_inst = inst
            if inst.manifest_or_file:
                pmx_mf = load_pinmux_manifest(
                    (base_dir / inst.manifest_or_file).resolve()
                )

    return (crg_inst, crg_mf), (pmx_inst, pmx_mf)


def _resolve_crg_blk_hp(
    spec: SocSdcSpec,
    crg_inst: InstanceSpec | None,
    crg_mf: UpstreamCrgManifest | None,
) -> str:
    """Resolve ${_crg_blk_hp} (parent block prefix for single-CRG crg_inst mounts)."""
    if crg_inst is None:
        return ""
    if crg_inst.parent_inst:
        for inst in spec.instances:
            if inst.inst_id == crg_inst.parent_inst:
                return hier_prefix(inst.hier_path)
    nh = norm_hier(crg_inst.hier_path)
    if crg_mf is not None and crg_mf.hier_scope == "crg_inst" and "/" in nh:
        return hier_prefix(nh.rsplit("/", 1)[0])
    return ""


def _compile_func_mode(
    *,
    spec: SocSdcSpec,
    cut_profile: CutProfile,
    active_scope: ActiveCutScope,
    mode: ModeRow,
    dialect_name: str,
    crg_inst: InstanceSpec | None,
    crg_mf: UpstreamCrgManifest | None,
    pmx_inst: InstanceSpec | None,
    pmx_mf: UpstreamPinmuxManifest | None,
    pruned_crgs: set[str],
    out_dir: Path,
    issues: list[LintIssue],
    emit_audit_script: bool,
) -> tuple[CompiledModeResult, dict[str, Any]]:
    dialect = get_dialect(dialect_name)
    base_dir = spec.source_path.parent if spec.source_path else Path.cwd()
    mode_slug = sanitize_ident(mode.chip_mode).lower()
    crg_hp = hier_prefix(crg_inst.hier_path) if crg_inst else ""
    crg_blk_hp = _resolve_crg_blk_hp(spec, crg_inst, crg_mf)
    crg_inst_id = crg_inst.inst_id if crg_inst else ""

    view: CrgViewSnapshot
    if crg_mf is not None:
        maybe_v = crg_mf.get_view(mode.crg_mode)
        if maybe_v is None:
            if dialect_name == DIALECTS[0]:
                issues.append(
                    LintIssue(
                        "SOC-L02",
                        "ERROR",
                        f"MODE_MATRIX mode '{mode.chip_mode}' references missing CRG_Mode '{mode.crg_mode}'",
                        mode.chip_mode,
                    )
                )
            view = crg_mf.default_view
        else:
            view = maybe_v
    else:
        view = CrgViewSnapshot(name=mode.crg_mode)

    # Check Pinmux scenario existence
    if pmx_mf is not None and mode.pinmux_scenario:
        sc = mode.pinmux_scenario
        sc_ok = (
            sc.upper() == "FUNC_BASE"
            or _lookup_ci(pmx_mf.scenarios, sc) is not None
            or any(k.lower() == sc.lower() for k in pmx_mf.scenario_selections)
        )
        if not sc_ok and dialect_name == DIALECTS[0]:
            issues.append(
                LintIssue(
                    "SOC-L02",
                    "ERROR",
                    f"MODE_MATRIX mode '{mode.chip_mode}' references missing Pinmux_Scenario '{sc}'",
                    mode.chip_mode,
                )
            )

    # Section 3: Prune & split CRG core SDC
    crg_body_lines: list[str] = []
    crg_l2_lines: list[str] = []
    pruned_shared_clks: set[str] = set()
    reemitted_shared: list[dict[str, Any]] = []
    downgraded_hw: list[dict[str, Any]] = []
    if crg_mf is not None:
        crg_sdc_p = resolve_crg_sdc_path(crg_mf, dialect_name, view.name, dft=False)
        if crg_sdc_p is not None and crg_sdc_p.is_file():
            raw_crg = load_and_strip_crg_sdc(
                crg_sdc_p, crg_hp, crg_blk_hp, crg_mf.subst_vars
            )
            pruned_res = prune_and_split_crg_core_sdc(
                raw_crg,
                crg_inst_id=crg_inst_id,
                crg_hp=crg_hp,
                pruned_crgs=pruned_crgs,
                view=view,
                clock_inputs=crg_mf.clock_inputs,
                strip_internal_anchors=spec.overview.strip_internal_anchors,
            )
            crg_body_lines = pruned_res.crg_body_lines
            crg_l2_lines = pruned_res.crg_l2_cdc_lines
            pruned_shared_clks = pruned_res.pruned_shared_clks
            reemitted_shared = pruned_res.reemitted_shared_roots
            downgraded_hw = pruned_res.dynamically_downgraded_hw_reqs

    pruned_clks = compute_pruned_clks(view, pruned_crgs, pruned_shared_clks)

    # Collect active macro clocks for this mode & check SOC-L01 duplicates
    active_mcs = [
        mc
        for mc in active_scope.macro_clocks
        if mode_in_scope(mode.chip_mode, mc.mode_scope)
    ]
    seen_clk_names: set[str] = set()
    for dlist in view.domains.values():
        for c in dlist:
            if c not in pruned_clks:
                seen_clk_names.add(c)
    for mc in active_mcs:
        if mc.clk_name in seen_clk_names and dialect_name == DIALECTS[0]:
            issues.append(
                LintIssue(
                    "SOC-L01",
                    "ERROR",
                    f"Duplicate clock name '{mc.clk_name}' in cut '{cut_profile.name}' mode '{mode.chip_mode}'",
                    mc.clk_name,
                )
            )
        seen_clk_names.add(mc.clk_name)

    # Determine extra virtual clocks & SYS_SYNC derived I/O clocks
    virtual_extra: list[tuple[str, float, str]] = []
    virtual_extra_seen: set[str] = set()
    derived_io_clks: list[tuple[str, float, str]] = []
    derived_io_cmds: list[str] = []
    pinmux_mappings: list[dict[str, Any]] = []
    pad_resolutions: dict[str, list[str]] = {}

    if spec.overview.scope == "CHIP_TOP":
        for pi in spec.pad_interfaces:
            if not mode_in_scope(mode.chip_mode, pi.mode_scope):
                continue
            pads: list[str] = []
            for sig in [
                s.strip() for s in re.split(r"[,;]", pi.signal_or_pad) if s.strip()
            ]:
                rpads, status, err = resolve_pinmux_signal(
                    pmx_mf, mode.pinmux_scenario, sig
                )
                pinmux_mappings.append(
                    {
                        "if_id": pi.if_id,
                        "scenario": mode.pinmux_scenario,
                        "signal": sig,
                        "pads": rpads,
                        "status": status,
                        "error": err or "",
                    }
                )
                if err and dialect_name == DIALECTS[0]:
                    issues.append(
                        LintIssue(
                            "SOC-L03",
                            "ERROR",
                            f"PAD_INTERFACES '{pi.if_id}': {err}",
                            pi.if_id,
                        )
                    )
                pads.extend(rpads)
            pad_resolutions[pi.if_id] = pads

            if pi.timing_type == "ASYNC":
                if "vclk_async_io" not in virtual_extra_seen:
                    virtual_extra_seen.add("vclk_async_io")
                    virtual_extra.append(("vclk_async_io", 20.0, "dom_vclk_async_io"))
            elif pi.timing_type in ("SYS_SYNC", "TEMPLATE") and pi.ref_clock:
                ref_per = view.clock_periods_ns.get(pi.ref_clock)
                if ref_per is None:
                    for mc in active_mcs:
                        if mc.clk_name == pi.ref_clock:
                            ref_per = mc.period_ns
                            break
                if ref_per is None:
                    ref_per = 10.0
                if pi.use_vclk:
                    vn = f"vclk_{pi.ref_clock}"
                    if vn not in virtual_extra_seen:
                        virtual_extra_seen.add(vn)
                        # Put vclk in same domain as ref_clock
                        ref_dom = ""
                        for d, cl in view.domains.items():
                            if pi.ref_clock in cl:
                                ref_dom = d
                                break
                        if not ref_dom:
                            for mc in active_mcs:
                                if mc.clk_name == pi.ref_clock:
                                    ref_dom = mc.domain
                                    break
                        virtual_extra.append(
                            (
                                vn,
                                ref_per,
                                ref_dom or f"dom_{sanitize_ident(pi.ref_clock)}",
                            )
                        )
                if pi.timing_type == "SYS_SYNC" and pi.derived_clk_signal:
                    dpads, dstat, derr = resolve_pinmux_signal(
                        pmx_mf, mode.pinmux_scenario, pi.derived_clk_signal
                    )
                    pinmux_mappings.append(
                        {
                            "if_id": f"{pi.if_id}:derived_clk",
                            "scenario": mode.pinmux_scenario,
                            "signal": pi.derived_clk_signal,
                            "pads": dpads,
                            "status": dstat,
                            "error": derr or "",
                        }
                    )
                    if derr and dialect_name == DIALECTS[0]:
                        issues.append(
                            LintIssue(
                                "SOC-L03",
                                "ERROR",
                                f"Derived clk '{pi.if_id}': {derr}",
                                pi.if_id,
                            )
                        )
                    elif dpads:
                        dclk_name = f"clk_io_{sanitize_ident(pi.if_id)}"
                        if dclk_name in seen_clk_names and dialect_name == DIALECTS[0]:
                            issues.append(
                                LintIssue(
                                    "SOC-L01",
                                    "ERROR",
                                    f"Duplicate derived clock '{dclk_name}'",
                                    pi.if_id,
                                )
                            )
                        seen_clk_names.add(dclk_name)
                        ref_dom = ""
                        for d, cl in view.domains.items():
                            if pi.ref_clock in cl:
                                ref_dom = d
                                break
                        if not ref_dom:
                            for mc in active_mcs:
                                if mc.clk_name == pi.ref_clock:
                                    ref_dom = mc.domain
                                    break
                        derived_io_clks.append(
                            (
                                dclk_name,
                                ref_per,
                                ref_dom or f"dom_{sanitize_ident(pi.ref_clock)}",
                            )
                        )
    else:
        for bb in spec.boundary_budgets:
            if not mode_in_scope(mode.chip_mode, bb.mode_scope):
                continue
            if (
                bb.is_virtual
                and bb.ref_clock
                and bb.ref_clock not in seen_clk_names
                and bb.ref_clock not in virtual_extra_seen
            ):
                virtual_extra_seen.add(bb.ref_clock)
                virtual_extra.append(
                    (bb.ref_clock, 10.0, f"dom_{sanitize_ident(bb.ref_clock)}")
                )

    # Solve surviving ClockRelations in pure Python
    solved = solve_surviving_clock_relations(
        scope_name=spec.overview.chip_name,
        mode_name=mode.chip_mode,
        view=view,
        pruned_clks=pruned_clks,
        pruned_crgs=pruned_crgs,
        macro_clocks=active_mcs,
        virtual_clocks_extra=virtual_extra,
        derived_io_clocks=derived_io_clks,
        clock_group_rules=spec.clock_groups,
    )

    # Now build derived I/O clock commands (Section 5) with verified real source_pin (SOC-L04)
    virtual_set = set(solved.virtual_clocks)
    derived_io_clk_by_if: dict[str, str] = {}
    if spec.overview.scope == "CHIP_TOP":
        for pi in spec.pad_interfaces:
            if not mode_in_scope(mode.chip_mode, pi.mode_scope):
                continue
            if pi.timing_type == "SYS_SYNC" and pi.derived_clk_signal:
                dpads, _dstat, derr = resolve_pinmux_signal(
                    pmx_mf, mode.pinmux_scenario, pi.derived_clk_signal
                )
                if derr or not dpads:
                    continue
                src_expr, src_err = _find_real_source_pin(
                    pi.ref_clock,
                    solved,
                    active_mcs,
                    crg_hp,
                    pruned_crgs,
                    virtual_set,
                    crg_body_lines,
                )
                if src_err:
                    if dialect_name == DIALECTS[0]:
                        issues.append(
                            LintIssue(
                                "SOC-L04",
                                "ERROR",
                                f"PAD_INTERFACES '{pi.if_id}': {src_err}",
                                pi.if_id,
                            )
                        )
                    continue
                dclk_name = f"clk_io_{sanitize_ident(pi.if_id)}"
                pad_port = dpads[0]
                if src_expr == f"[get_ports {pad_port}]":
                    if dialect_name == DIALECTS[0]:
                        issues.append(
                            LintIssue(
                                "SOC-L04",
                                "ERROR",
                                f"PAD_INTERFACES '{pi.if_id}': derived clock self-references '{pad_port}'",
                                pi.if_id,
                            )
                        )
                    continue
                if (
                    pad_port in pad_resolutions.get(pi.if_id, [])
                    and dialect_name == DIALECTS[0]
                ):
                    issues.append(
                        LintIssue(
                            "SOC-L04",
                            "ERROR",
                            f"PAD_INTERFACES '{pi.if_id}': Signal_or_Pad resolves to derived clock pad '{pad_port}' (cannot apply I/O delay on clock pad itself)",
                            pi.if_id,
                        )
                    )
                derived_io_clk_by_if[pi.if_id] = dclk_name
                derived_io_cmds.append(
                    f"create_generated_clock -name {dclk_name} -source {src_expr} "
                    f"-master_clock [get_clocks {pi.ref_clock}] -divide_by 1 -add [get_ports {pad_port}]"
                )

    # ------------------------------------------------------------------
    # Assemble 9 static sections
    # ------------------------------------------------------------------
    audit_items: list[AuditCheckItem] = []
    hw_req_ledger: list[dict[str, Any]] = []
    clken_ledger: list[dict[str, Any]] = []
    cdc_ledger: list[dict[str, Any]] = []
    exception_ledger: list[dict[str, Any]] = []

    # Section 2: Pinmux functional case & static exceptions
    sec2: list[str] = []
    if spec.overview.scope == "CHIP_TOP" and pmx_mf is not None:
        pmx_hier = pmx_inst.hier_path if pmx_inst else ""
        pr_inst = pmx_mf.padring_inst_name
        sc = mode.pinmux_scenario
        sc_rel = (
            _lookup_ci(pmx_mf.scenarios, sc)
            if (sc and sc.upper() != "FUNC_BASE")
            else None
        )
        if sc_rel:
            sp = resolve_pinmux_sdc_path(pmx_mf, sc_rel)
            if sp is not None and sp.is_file():
                sec2.extend(expand_pinmux_sdc(sp, pmx_hier, pr_inst, pmx_mf.subst_vars))
        elif pmx_mf.func_base:
            sp = resolve_pinmux_sdc_path(pmx_mf, pmx_mf.func_base)
            if sp is not None and sp.is_file():
                sec2.extend(expand_pinmux_sdc(sp, pmx_hier, pr_inst, pmx_mf.subst_vars))
        if pmx_mf.exceptions:
            ep = resolve_pinmux_sdc_path(pmx_mf, pmx_mf.exceptions)
            if ep is not None and ep.is_file():
                sec2.extend(expand_pinmux_sdc(ep, pmx_hier, pr_inst, pmx_mf.subst_vars))

    # Section 3: Surviving CRG Core + RAW_IPs
    sec3: list[str] = list(crg_body_lines)
    if crg_body_lines:
        sec3.append("unset -nocomplain _sw_csr _sw_rst")
    for rip in active_scope.raw_ips:
        sec3.extend(
            _resolve_raw_ip_lines(rip, issues if dialect_name == DIALECTS[0] else None)
        )

    # Section 4: Hard Macro Clocks & Virtual Clocks
    sec4: list[str] = []
    for mc in active_mcs:
        wf = _fmt_wf(mc.period_ns, mc.duty_pct)
        if mc.target_type == "VIRTUAL":
            sec4.append(
                f"create_clock -name {mc.clk_name} -period {mc.period_ns:.4f} -waveform {wf}"
            )
        elif mc.target_type == "PORT":
            sec4.append(
                f"create_clock -name {mc.clk_name} -period {mc.period_ns:.4f} -waveform {wf} "
                f"[get_ports {mc.rel_pin_or_port}]"
            )
        else:
            hp = hier_prefix(mc.abs_hier)
            sec4.append(
                f"create_clock -name {mc.clk_name} -period {mc.period_ns:.4f} -waveform {wf} "
                f'[get_pins "{escape_tcl_brackets(hp + mc.rel_pin_or_port)}"]'
            )
    for vclk, per, _dom in virtual_extra:
        wf = _fmt_wf(per, 50.0)
        sec4.append(f"create_clock -name {vclk} -period {per:.4f} -waveform {wf}")

    # Section 5: Derived I/O Clocks
    sec5 = list(derived_io_cmds)

    # Section 6: Global Clock Groups & Layer 1 Async Bounds
    sec6: list[str] = []
    for name, flag, branches in solved.exclusive_groups:
        g_args = " ".join(f"-group {dialect.clk_expr(br)}" for br in branches)
        sec6.append(f"set_clock_groups {flag} -name {sanitize_ident(name)} {g_args}")
    if dialect.emit_async_clock_group:
        for name, grp_set in solved.async_groups:
            g_args = " ".join(f"-group {dialect.clk_expr(g)}" for g in grp_set)
            sec6.append(
                f"set_clock_groups -asynchronous -allow_paths -name {sanitize_ident(name)} {g_args}"
            )
    l1_max = spec.overview.cdc_default_max_delay
    for src_g, dst_g in solved.l1_async_pairs:
        s_expr = dialect.clk_expr(src_g)
        d_expr = dialect.clk_expr(dst_g)
        sec6.append(
            f"set_max_delay {l1_max:.4f} {dialect.opt_max_delay} -from {s_expr} -to {d_expr}"
        )
        sec6.append(
            f"set_max_delay {l1_max:.4f} {dialect.opt_max_delay} -from {d_expr} -to {s_expr}"
        )
        if dialect.emit_async_hold_fp:
            sec6.append(f"set_false_path -hold -from {s_expr} -to {d_expr}")
            sec6.append(f"set_false_path -hold -from {d_expr} -to {s_expr}")

    # Section 7: Layer 2 CDC & CLKEN MCP (strictly AFTER Section 6)
    sec7: list[str] = []
    if crg_l2_lines:
        sec7.append("# 7.1 Surviving CRG Internal CDC & Cross-CRG hw_req")
        sec7.extend(crg_l2_lines)
        sec7.append("unset -nocomplain _sync_cell _sync_pins _data _mb_src _mb_dst")

    # 7.2 EXT_HW_REQ (resolved_in_crg == false OR dynamically downgraded)
    downgraded_ports = {str(d["port"]) for d in downgraded_hw}
    ext_hw_links_by_port: dict[str, LinkSpec] = {}
    for lk in active_scope.links:
        if lk.kind == "EXT_HW_REQ" and mode_in_scope(mode.chip_mode, lk.mode_scope):
            ext_hw_links_by_port[lk.crg_signal] = lk

    if crg_mf is not None:
        sec7.append("# 7.2 External / Dynamically Downgraded EXT_HW_REQ")
        hw_idx = 0
        for port, hw in crg_mf.hw_req_inputs.items():
            if hw.crg_id and hw.crg_id in pruned_crgs:
                hw_req_ledger.append(
                    {"port": port, "status": "PRUNED_DST_CRG", "crg_id": hw.crg_id}
                )
                continue
            is_cross = bool(hw.src_crg_id and hw.crg_id and hw.src_crg_id != hw.crg_id)
            if hw.resolved_in_crg and port not in downgraded_ports:
                if port in ext_hw_links_by_port:
                    if not is_cross:
                        if dialect_name == DIALECTS[0]:
                            issues.append(
                                LintIssue(
                                    "SOC-L06",
                                    "WARN",
                                    f"4_Links binds EXT_HW_REQ for same-block resolved_in_crg=true port '{port}' (ignored)",
                                    ext_hw_links_by_port[port].link_id,
                                )
                            )
                        hw_req_ledger.append(
                            {
                                "port": port,
                                "status": "DUPLICATE_IGNORED",
                                "crg_id": hw.crg_id,
                            }
                        )
                    else:
                        hw_req_ledger.append(
                            {
                                "port": port,
                                "status": "CRG_CROSS_SURVIVED_SKIP_PREFILL",
                                "crg_id": hw.crg_id,
                            }
                        )
                else:
                    hw_req_ledger.append(
                        {"port": port, "status": "RESOLVED_IN_CRG", "crg_id": hw.crg_id}
                    )
                continue

            # Needs EXT_HW_REQ handling
            lk = ext_hw_links_by_port.get(port)
            if lk is None and dialect_name == DIALECTS[0]:
                reason = (
                    "dynamically downgraded (ETM source CRG)"
                    if port in downgraded_ports
                    else "resolved_in_crg=false"
                )
                issues.append(
                    LintIssue(
                        "SOC-L06",
                        "WARN",
                        f"Surviving hw_req '{port}' ({reason}) has no 4_Links EXT_HW_REQ launch clock or ASYNC waiver",
                        port,
                    )
                )
            if lk is not None:
                peer_chk = lk.peer_clk_or_pattern.strip()
                if (
                    peer_chk
                    and peer_chk.upper() != "ASYNC"
                    and peer_chk not in solved.clock_periods_ns
                    and peer_chk not in pruned_clks
                    and dialect_name == DIALECTS[0]
                ):
                    issues.append(
                        LintIssue(
                            "SOC-L06",
                            "WARN",
                            f"EXT_HW_REQ '{port}' ({lk.link_id}) references unknown launch clock '{peer_chk}' in mode '{mode.chip_mode}'",
                            lk.link_id,
                        )
                    )
            raw_caps = view.hw_req_dst_clocks.get(
                port, [hw.dst_clk] if hw.dst_clk else []
            )
            caps = [c for c in raw_caps if c not in pruned_clks]
            hw_idx += 1
            hw_lines, hw_audit, hw_led = _emit_ext_hw_req(
                hw,
                link=lk,
                crg_hp=crg_hp,
                captures=caps,
                solved=solved,
                dialect=dialect,
                idx=hw_idx,
            )
            sec7.extend(hw_lines)
            if hw_audit is not None:
                audit_items.append(hw_audit)
            hw_req_ledger.append(hw_led)

    # 7.3 6_CDC (GLOBAL, BRIDGE, INST)
    sec7.append("# 7.3 User & Subsystem CDC Rules (GLOBAL / BRIDGE / INST)")
    cdc_idx = 0
    surviving_clks_cdc = set(solved.all_clocks)
    for rule in active_scope.cdc_rules:
        if not mode_in_scope(mode.chip_mode, rule.mode_scope):
            continue
        # Validate Src_Clk / Dst_Clk against surviving vs pruned clocks for BRIDGE / INST
        if rule.rule_type in ("BRIDGE", "INST"):
            req_clks = []
            if rule.rule_type == "BRIDGE":
                req_clks = [rule.src_clk, rule.dst_clk]
            elif rule.ref_or_template_or_file.upper() == "QUASI_STATIC":
                req_clks = [rule.dst_clk]
            else:
                req_clks = [rule.src_clk, rule.dst_clk]
            pruned_hit = [
                c for c in req_clks if c and c.upper() != "ANY" and c in pruned_clks
            ]
            if pruned_hit:
                sec7.append(
                    f"# Skipped CDC '{rule.rule_id}': clock(s) {pruned_hit} pruned in cut '{cut_profile.name}'"
                )
                cdc_ledger.append(
                    {
                        "id": rule.rule_id,
                        "type": f"{rule.rule_type}:PRUNED_CLK",
                        "mode": rule.mode_scope,
                        "view": rule.view_scope,
                        "owner": rule.owner,
                        "reason": rule.reason,
                        "origin": rule.origin,
                    }
                )
                continue
            missing_clks = [
                c
                for c in req_clks
                if c and c.upper() != "ANY" and c not in surviving_clks_cdc
            ]
            if missing_clks:
                if dialect_name == DIALECTS[0] and spec.overview.scope == "CHIP_TOP":
                    issues.append(
                        LintIssue(
                            "SOC-L10",
                            "ERROR",
                            f"6_CDC '{rule.rule_id}' references unknown clock(s) {missing_clks} in cut '{cut_profile.name}' mode '{mode.chip_mode}'",
                            rule.rule_id,
                        )
                    )
                if spec.overview.scope == "CHIP_TOP":
                    sec7.append(
                        f"# Skipped CDC '{rule.rule_id}': unknown clock(s) {missing_clks}"
                    )
                    continue
        cdc_idx += 1
        margin = spec.overview.cdc_sync_margin if rule.margin is None else rule.margin
        t_src = solved.clock_periods_ns.get(rule.src_clk)
        t_dst = solved.clock_periods_ns.get(rule.dst_clk)
        t_min = (
            min(t_src, t_dst)
            if (t_src is not None and t_dst is not None)
            else (t_dst or t_src or spec.overview.cdc_default_max_delay)
        )
        t_dst_eff = t_dst or t_min
        bus_factor = (
            rule.bus_factor
            if rule.bus_factor is not None
            else (margin * max(1, rule.stages - 1))
        )
        t_bus = bus_factor * t_dst_eff
        inst_hier = hier_prefix(join_hier(rule.subsys_hier, rule.target_pattern))

        if rule.rule_type == "GLOBAL":
            cv = f"_cdc_gcell_{cdc_idx}"
            pv = f"_cdc_gpin_{cdc_idx}"
            cell_expr = f'[get_cells -quiet -hier -filter "{dialect.filter_ref_name(rule.ref_or_template_or_file)}"]'
            pin_expr = f'[get_pins -quiet -of_objects ${cv} -filter "{dialect.filter_sync_in}"]'
            budget = (
                margin * t_dst_eff
                if t_dst is not None
                else spec.overview.cdc_default_max_delay
            )
            sec7.append(
                f"# CDC GLOBAL {rule.rule_id} ({rule.ref_or_template_or_file}) owner={rule.owner}"
            )
            sec7.append(f"set {cv} {cell_expr}")
            sec7.extend(
                dialect.guard_nonempty(
                    cv,
                    [
                        f"set {pv} {pin_expr}",
                        *dialect.guard_nonempty(
                            pv,
                            [
                                f"set_max_delay {budget:.4f} {dialect.opt_max_delay} -to ${pv}",
                            ],
                        ),
                    ],
                )
            )
            sec7.append(f"unset -nocomplain {cv} {pv}")
            audit_items.append(
                AuditCheckItem(
                    rule.rule_id,
                    "CDC",
                    cell_expr,
                    f"GLOBAL {rule.ref_or_template_or_file}",
                )
            )
            cdc_ledger.append(
                {
                    "id": rule.rule_id,
                    "type": "GLOBAL",
                    "mode": rule.mode_scope,
                    "view": rule.view_scope,
                    "owner": rule.owner,
                    "reason": rule.reason,
                    "origin": rule.origin,
                }
            )
        elif rule.rule_type == "BRIDGE":
            tpl_text = _load_template("cdc", rule.ref_or_template_or_file, base_dir)
            mapping = {
                "INST_HIER": inst_hier,
                "SRC_CLK": rule.src_clk,
                "DST_CLK": rule.dst_clk,
                "T_SRC": f"{(t_src or t_min):.4f}",
                "T_DST": f"{t_dst_eff:.4f}",
                "T_MIN": f"{t_min:.4f}",
                "T_BUS": f"{t_bus:.4f}",
                **dialect.template_vars(),
            }
            sec7.append(
                f"# CDC BRIDGE {rule.rule_id} ({rule.ref_or_template_or_file}) owner={rule.owner}"
            )
            sec7.extend(_subst_template(tpl_text, mapping).splitlines())
            br_pat = escape_tcl_brackets(inst_hier)
            if not br_pat.endswith("*"):
                br_pat += "*"
            audit_expr = dialect.cell_subtree_expr([br_pat], seq_only=False)
            audit_items.append(
                AuditCheckItem(
                    rule.rule_id,
                    "CDC",
                    audit_expr,
                    f"BRIDGE {rule.ref_or_template_or_file}",
                )
            )
            cdc_ledger.append(
                {
                    "id": rule.rule_id,
                    "type": "BRIDGE",
                    "mode": rule.mode_scope,
                    "view": rule.view_scope,
                    "owner": rule.owner,
                    "reason": rule.reason,
                    "origin": rule.origin,
                }
            )
        elif rule.rule_type == "INST":
            sub = rule.ref_or_template_or_file.upper()
            pv = f"_cdc_ipin_{cdc_idx}"
            sec7.append(
                f"# CDC INST {rule.rule_id} ({sub}) {rule.src_clk} -> {rule.dst_clk} owner={rule.owner}"
            )
            inst_target = escape_tcl_brackets(
                norm_hier(join_hier(rule.subsys_hier, rule.target_pattern))
            )
            if not inst_target.endswith("*"):
                inst_target += "*"
            if sub == "QUASI_STATIC":
                q_expr = f'[get_cells -quiet "{inst_target}"]'
                sec7.append(f"set {pv} {q_expr}")
                sec7.extend(
                    dialect.guard_nonempty(
                        pv,
                        [f"set_false_path -from ${pv} -to [get_clocks {rule.dst_clk}]"],
                    )
                )
                sec7.append(f"unset -nocomplain {pv}")
                audit_items.append(
                    AuditCheckItem(rule.rule_id, "CDC", q_expr, "INST QUASI_STATIC")
                )
            else:
                delay = t_bus if sub == "DMUX_DATA" else t_min
                cv = f"_cdc_icell_{cdc_idx}"
                cell_expr = f'[get_cells -quiet "{inst_target}"]'
                pin_expr = f'[get_pins -quiet -of_objects ${cv} -filter "{dialect.filter_sync_in}"]'
                sec7.append(f"set {cv} {cell_expr}")
                sec7.extend(
                    dialect.guard_nonempty(
                        cv,
                        [
                            f"set {pv} {pin_expr}",
                            *dialect.guard_nonempty(
                                pv,
                                [
                                    f"set_max_delay {delay:.4f} {dialect.opt_max_delay} -from [get_clocks {rule.src_clk}] -to ${pv}"
                                ],
                            ),
                        ],
                    )
                )
                sec7.append(f"unset -nocomplain {cv} {pv}")
                audit_items.append(
                    AuditCheckItem(rule.rule_id, "CDC", cell_expr, f"INST {sub}")
                )
            cdc_ledger.append(
                {
                    "id": rule.rule_id,
                    "type": f"INST:{sub}",
                    "mode": rule.mode_scope,
                    "view": rule.view_scope,
                    "owner": rule.owner,
                    "reason": rule.reason,
                    "origin": rule.origin,
                }
            )

    # 7.4 Surviving CLKEN MCP
    sec7.append("# 7.4 Surviving CLKEN Multicycle Paths")
    if crg_mf is not None:
        clken_idx = 0
        for lk in active_scope.links:
            if lk.kind != "CLKEN" or not mode_in_scope(mode.chip_mode, lk.mode_scope):
                continue
            clken_idx += 1
            ck_lines, ck_audit, ck_led = _emit_clken_mcp(
                lk,
                crg_manifest=crg_mf,
                crg_hp=crg_hp,
                view=view,
                pruned_crgs=pruned_crgs,
                dialect=dialect,
                idx=clken_idx,
            )
            sec7.extend(ck_lines)
            if ck_audit is not None:
                audit_items.append(ck_audit)
            clken_ledger.append(ck_led)

    # Section 8: Exceptions (subsystem -> top)
    sec8: list[str] = []
    surviving_clks_set = set(solved.all_clocks)
    ex_idx = 0
    for ex in active_scope.exceptions:
        if not mode_in_scope(mode.chip_mode, ex.mode_scope):
            continue
        hdr = f"# @id {ex.ex_id} | @mode {ex.mode_scope} | @stage {ex.stage_scope} | @view {ex.view_scope} | @owner {ex.owner} | @reason {ex.reason}"
        if ex.stage_scope in ("PRE_CTS", "POST_CTS"):
            hdr += f" | @stage_scope {ex.stage_scope}"
        if ex.ex_type == "RAW_SDC":
            ex_idx += 1
            stmt = ex.value_or_sdc.replace("${_hier}", hier_prefix(ex.subsys_hier))
            guarded_lines, raw_aud_exprs = _guard_raw_sdc_exception(
                stmt, ex_idx=ex_idx, dialect=dialect
            )
            sec8.append(hdr)
            sec8.extend(guarded_lines)
            for q_expr in raw_aud_exprs:
                audit_items.append(
                    AuditCheckItem(
                        ex.ex_id, "EXCEPTION", q_expr, f"RAW_SDC {ex.reason}"
                    )
                )
            exception_ledger.append(
                {
                    "id": ex.ex_id,
                    "type": ex.ex_type,
                    "mode": ex.mode_scope,
                    "stage": ex.stage_scope,
                    "view": ex.view_scope,
                    "owner": ex.owner,
                    "reason": ex.reason,
                    "origin": ex.origin,
                }
            )
            continue

        f_expr, f_aud = _resolve_exception_obj(
            ex.from_obj,
            subsys_hier=ex.subsys_hier,
            surviving_clks=surviving_clks_set,
            ex_id=ex.ex_id,
            issues=issues if dialect_name == DIALECTS[0] else [],
        )
        th_expr, th_aud = _resolve_exception_obj(
            ex.through_obj,
            subsys_hier=ex.subsys_hier,
            surviving_clks=surviving_clks_set,
            ex_id=ex.ex_id,
            issues=issues if dialect_name == DIALECTS[0] else [],
        )
        to_expr, to_aud = _resolve_exception_obj(
            ex.to_obj,
            subsys_hier=ex.subsys_hier,
            surviving_clks=surviving_clks_set,
            ex_id=ex.ex_id,
            issues=issues if dialect_name == DIALECTS[0] else [],
        )
        ex_idx += 1
        setup_lines: list[str] = []
        guard_vars: list[str] = []
        opts: list[str] = []
        case_tgt = to_expr

        for opt_flag, expr_val, aud_val, suffix in (
            ("-from", f_expr, f_aud, "from"),
            ("-through", th_expr, th_aud, "thru"),
            ("-to", to_expr, to_aud, "to"),
        ):
            if not expr_val:
                continue
            if aud_val is not None:
                vname = f"_ex_{suffix}_{ex_idx}"
                setup_lines.append(f"set {vname} {expr_val}")
                guard_vars.append(vname)
                opts.append(f"{opt_flag} ${vname}")
                if suffix == "to":
                    case_tgt = f"${vname}"
            else:
                opts.append(f"{opt_flag} {expr_val}")

        body_cmds: list[str] = []
        if ex.ex_type == "FP":
            if not opts:
                sec8.append(
                    f"# Skipped invalid FP exception '{ex.ex_id}' (no resolved target)"
                )
            else:
                flag = (
                    ex.value_or_sdc.strip()
                    if ex.value_or_sdc.strip() in ("-hold", "-setup")
                    else ""
                )
                body_cmds.append(
                    " ".join(x for x in ["set_false_path", flag, *opts] if x)
                )
        elif ex.ex_type == "MCP":
            if not opts:
                sec8.append(
                    f"# Skipped invalid MCP exception '{ex.ex_id}' (no resolved target)"
                )
            else:
                raw_v = ex.value_or_sdc.strip() or "2"
                if ":" in raw_v:
                    su_s, ho_s = raw_v.split(":", 1)
                    su_n, ho_n = int(su_s.strip()), int(ho_s.strip())
                else:
                    su_n = int(raw_v)
                    ho_n = su_n - 1
                body_cmds.append(f"set_multicycle_path {su_n} -setup {' '.join(opts)}")
                body_cmds.append(f"set_multicycle_path {ho_n} -hold {' '.join(opts)}")
        elif ex.ex_type == "CASE" and case_tgt:
            body_cmds.append(
                f"set_case_analysis {ex.value_or_sdc.strip() or '0'} {case_tgt}"
            )

        if body_cmds:
            sec8.append(hdr)
            if guard_vars:
                sec8.extend(setup_lines)
                cond = " && ".join(f"[{dialect.sizeof} ${v}] > 0" for v in guard_vars)
                sec8.append(f"if {{{cond}}} {{")
                for cmd in body_cmds:
                    sec8.append(f"    {cmd}")
                sec8.append("}")
                sec8.append(f"unset -nocomplain {' '.join(guard_vars)}")
            else:
                sec8.extend(body_cmds)

        for aq in (f_aud, th_aud, to_aud):
            if aq:
                audit_items.append(
                    AuditCheckItem(
                        ex.ex_id, "EXCEPTION", aq, f"{ex.ex_type} {ex.reason}"
                    )
                )
        exception_ledger.append(
            {
                "id": ex.ex_id,
                "type": ex.ex_type,
                "mode": ex.mode_scope,
                "stage": ex.stage_scope,
                "view": ex.view_scope,
                "owner": ex.owner,
                "reason": ex.reason,
                "origin": ex.origin,
            }
        )

    # Section 9: Boundary / Pad I/O Delays & Top Async Resets
    sec9: list[str] = []
    if spec.overview.scope == "CHIP_TOP":
        for pi in spec.pad_interfaces:
            if not mode_in_scope(mode.chip_mode, pi.mode_scope):
                continue
            pads = pad_resolutions.get(pi.if_id, [])
            if not pads:
                continue
            pad_list = " ".join(pads)
            pad_expr = (
                f"[get_ports {pads[0]}]"
                if len(pads) == 1
                else f"[get_ports [list {pad_list}]]"
            )
            if pi.timing_type == "ASYNC":
                sec9.append(f"# PAD_INTERFACE {pi.if_id} (ASYNC)")
                if pi.direction in ("IN", "INOUT"):
                    sec9.append(
                        f"set_input_delay -clock [get_clocks vclk_async_io] 0.0 {pad_expr}"
                    )
                    sec9.append(f"set_false_path -from {pad_expr}")
                if pi.direction in ("OUT", "INOUT"):
                    sec9.append(
                        f"set_output_delay -clock [get_clocks vclk_async_io] 0.0 {pad_expr}"
                    )
                    sec9.append(f"set_false_path -to {pad_expr}")
            elif pi.timing_type == "SYS_SYNC":
                clk_name = (
                    f"vclk_{pi.ref_clock}"
                    if pi.use_vclk
                    else derived_io_clk_by_if.get(pi.if_id, pi.ref_clock)
                )
                max_d = 0.0 if pi.max_delay_ns is None else pi.max_delay_ns
                min_d = 0.0 if pi.min_delay_ns is None else pi.min_delay_ns
                sec9.append(f"# PAD_INTERFACE {pi.if_id} (SYS_SYNC ref={clk_name})")
                if pi.direction in ("IN", "INOUT"):
                    sec9.append(
                        f"set_input_delay -clock [get_clocks {clk_name}] -max {max_d:.4f} {pad_expr}"
                    )
                    sec9.append(
                        f"set_input_delay -clock [get_clocks {clk_name}] -min {min_d:.4f} {pad_expr}"
                    )
                if pi.direction in ("OUT", "INOUT"):
                    sec9.append(
                        f"set_output_delay -clock [get_clocks {clk_name}] -max {max_d:.4f} {pad_expr}"
                    )
                    sec9.append(
                        f"set_output_delay -clock [get_clocks {clk_name}] -min {min_d:.4f} {pad_expr}"
                    )
            elif pi.timing_type == "TEMPLATE" and pi.template_name:
                tpl_text = _load_template("io", pi.template_name, base_dir)
                params = parse_kv_params(pi.template_params)
                vclk = f"vclk_{pi.ref_clock}" if pi.use_vclk else pi.ref_clock
                derived_pad = ""
                if params.get("clk_sig"):
                    cpads, _, _ = resolve_pinmux_signal(
                        pmx_mf, mode.pinmux_scenario, params["clk_sig"]
                    )
                    derived_pad = cpads[0] if cpads else params["clk_sig"]
                ref_per = solved.clock_periods_ns.get(pi.ref_clock, 10.0)
                mapping = {
                    "REF_CLK": pi.ref_clock,
                    "VCLK": vclk,
                    "PADS": pad_list,
                    "DERIVED_CLK_PAD": derived_pad,
                    "T_SRC": f"{ref_per:.4f}",
                    "T_DST": f"{ref_per:.4f}",
                    **dialect.template_vars(),
                    **{k.upper(): v for k, v in params.items()},
                }
                sec9.append(f"# PAD_INTERFACE {pi.if_id} (TEMPLATE {pi.template_name})")
                sec9.extend(_subst_template(tpl_text, mapping).splitlines())

        # Top async resets owned by parent
        if crg_mf is not None:
            parent_rsts = [
                r.port
                for r in crg_mf.reset_inputs
                if r.owner_when_integrated == "parent" and r.port
            ]
            if parent_rsts:
                sec9.append(
                    "# Top-level async resets (owner_when_integrated == parent)"
                )
                for rp in dict.fromkeys(parent_rsts):
                    sec9.append(f"set_false_path -from [get_ports {rp}]")
    else:
        # SUBSYS BOUNDARY_BUDGETS (ALL_OTHER excludes clock ports, reset ports, and explicit ports)
        explicit_ports: list[str] = []
        excl_ports: list[str] = []
        if crg_mf is not None:
            for r in crg_mf.reset_inputs:
                if r.port:
                    excl_ports.append(r.port)
            for ci in crg_mf.clock_inputs:
                if ci.get("port") and str(ci.get("source_pin_scope") or "").lower() in (
                    "port",
                    "external_top_in",
                    "",
                ):
                    excl_ports.append(str(ci["port"]))
        for src in solved.clock_sources.values():
            for t in src.get("targets") or []:
                if (
                    isinstance(t, dict)
                    and str(t.get("kind") or "").lower() == "port"
                    and t.get("path")
                ):
                    excl_ports.append(str(t["path"]))
                elif isinstance(t, dict) and t.get("port"):
                    excl_ports.append(str(t["port"]))
        for mc in active_mcs:
            if mc.target_type == "PORT" and mc.rel_pin_or_port:
                excl_ports.append(mc.rel_pin_or_port)
        for bb in spec.boundary_budgets:
            if not mode_in_scope(mode.chip_mode, bb.mode_scope):
                continue
            if bb.ports_or_all_other.strip().upper() == "ALL_OTHER":
                continue
            for p in re.split(r"[,;\s]+", bb.ports_or_all_other.strip()):
                if p.strip():
                    explicit_ports.append(p.strip())
        excl_all = list(dict.fromkeys([*excl_ports, *explicit_ports]))
        for bb in spec.boundary_budgets:
            if not mode_in_scope(mode.chip_mode, bb.mode_scope):
                continue
            per = solved.clock_periods_ns.get(bb.ref_clock)
            is_all_other = bb.ports_or_all_other.strip().upper() == "ALL_OTHER"
            toks = [t for t in re.split(r"[,;\s]+", bb.ports_or_all_other.strip()) if t]
            single_or_list = (
                f"[get_ports {toks[0]}]"
                if len(toks) == 1
                else f"[get_ports [list {' '.join(toks)}]]"
            )
            if bb.direction in ("IN", "INOUT"):
                p_expr = (
                    dialect.remove_ports_expr("[all_inputs]", excl_all)
                    if is_all_other
                    else single_or_list
                )
                imax = _resolve_budget_ns(bb.input_max, per)
                imin = _resolve_budget_ns(bb.input_min, per)
                if imax is not None:
                    sec9.append(
                        f"set_input_delay -clock [get_clocks {bb.ref_clock}] -max {imax:.4f} {p_expr}"
                    )
                if imin is not None:
                    sec9.append(
                        f"set_input_delay -clock [get_clocks {bb.ref_clock}] -min {imin:.4f} {p_expr}"
                    )
            if bb.direction in ("OUT", "INOUT"):
                p_expr = (
                    dialect.remove_ports_expr("[all_outputs]", excl_all)
                    if is_all_other
                    else single_or_list
                )
                omax = _resolve_budget_ns(bb.output_max, per)
                omin = _resolve_budget_ns(bb.output_min, per)
                if omax is not None:
                    sec9.append(
                        f"set_output_delay -clock [get_clocks {bb.ref_clock}] -max {omax:.4f} {p_expr}"
                    )
                if omin is not None:
                    sec9.append(
                        f"set_output_delay -clock [get_clocks {bb.ref_clock}] -min {omin:.4f} {p_expr}"
                    )

    # Combine all 9 sections
    all_body = "\n".join([*sec2, *sec3, *sec4, *sec5, *sec6, *sec7, *sec8, *sec9])
    header = [
        "#==============================================================================",
        f"# soc_sdc v{__version__} | Static SDC ({dialect_name})",
        f"# Chip: {spec.overview.chip_name} | Scope: {spec.overview.scope} | Top: {spec.overview.top_module}",
        f"# Cut: {cut_profile.name} | Partitions: {active_scope.partition_views}",
        f"# Mode: {mode.chip_mode} -> CRG_Mode: {view.name} x Pinmux_Scenario: {mode.pinmux_scenario or 'N/A'}",
        f"# Spec SHA256: {spec.spec_sha256}",
    ]
    if crg_mf is not None:
        header.append(f"# Upstream CRG SHA256: {crg_mf.sha256}")
    if pmx_mf is not None:
        header.append(f"# Upstream Pinmux SHA256: {pmx_mf.sha256}")
    if dialect.unmanaged_header and f"if {{[{dialect.sizeof} " in all_body:
        header.append(dialect.unmanaged_header)
    header.append(
        "#=============================================================================="
    )

    sections: list[tuple[str, list[str]]] = [
        ("Section 1: Header & Provenance", header),
        ("Section 2: Pinmux Functional Case & Static Exceptions", sec2),
        ("Section 3: Surviving CRG Core (Clocks / Cases / Resets)", sec3),
        ("Section 4: Hard Macro Clocks & Virtual Clocks", sec4),
        ("Section 5: Derived I/O Clocks", sec5),
        ("Section 6: Global Clock Groups & Layer 1 Async Bounds", sec6),
        ("Section 7: Layer 2 CDC & CLKEN MCP", sec7),
        ("Section 8: Exceptions", sec8),
        ("Section 9: Boundary / Pad I/O Delays & Top Async Resets", sec9),
    ]
    out_lines: list[str] = []
    for title, slines in sections:
        if title.startswith("Section 1"):
            out_lines.extend(slines)
        else:
            out_lines.append("")
            out_lines.append(f"# --- {title} ---")
            out_lines.extend(slines)
    out_lines.append("")

    sdc_dir = out_dir / dialect_name / "cuts" / cut_profile.name / "modes"
    cl_dir = out_dir / dialect_name / "cuts" / cut_profile.name / "clock_lists"
    sdc_dir.mkdir(parents=True, exist_ok=True)
    cl_dir.mkdir(parents=True, exist_ok=True)

    sdc_path = sdc_dir / f"func_{mode_slug}.sdc"
    sdc_path.write_text("\n".join(out_lines), encoding="utf-8")

    cl_path = cl_dir / f"{mode_slug}_clocks.tcl"
    cl_path.write_text(
        _emit_clock_list_tcl(cut_profile.name, mode.chip_mode, solved), encoding="utf-8"
    )

    audit_path: Path | None = None
    if emit_audit_script:
        adir = out_dir / "audit"
        adir.mkdir(parents=True, exist_ok=True)
        audit_path = adir / f"pt_tempus_self_check_{cut_profile.name}_{mode_slug}.tcl"
        audit_path.write_text(
            generate_self_check_script(cut_profile.name, mode.chip_mode, audit_items),
            encoding="utf-8",
        )

    res = CompiledModeResult(
        cut_name=cut_profile.name,
        mode_name=mode.chip_mode,
        crg_mode=view.name,
        pinmux_scenario=mode.pinmux_scenario,
        dialect=dialect_name,
        sdc_path=sdc_path,
        clock_list_path=cl_path,
        audit_script_path=audit_path,
        all_clocks=solved.all_clocks,
        real_clocks=solved.real_clocks,
        virtual_clocks=solved.virtual_clocks,
        domains=solved.domain_to_clocks,
        clock_periods_ns=solved.clock_periods_ns,
        clock_sources=solved.clock_sources,
        audit_items=audit_items,
        pinmux_mappings=pinmux_mappings,
        hw_req_ledger=hw_req_ledger,
        clken_ledger=clken_ledger,
        cdc_ledger=cdc_ledger,
        exception_ledger=exception_ledger,
        exclusive_groups=solved.exclusive_groups,
        async_groups=solved.async_groups,
    )
    meta = {
        "pruned_clks": sorted(pruned_clks),
        "pruned_shared_clks": sorted(pruned_shared_clks),
        "reemitted_shared_roots": reemitted_shared,
        "dynamically_downgraded_hw_reqs": downgraded_hw,
    }
    return res, meta


def _compile_dft_mode(
    *,
    spec: SocSdcSpec,
    cut_profile: CutProfile,
    dft_mode: str,
    dialect_name: str,
    crg_inst: InstanceSpec | None,
    crg_mf: UpstreamCrgManifest | None,
    pmx_inst: InstanceSpec | None,
    pmx_mf: UpstreamPinmuxManifest | None,
    pruned_crgs: set[str],
    func_root_clks: list[tuple[str, float, str]],  # (clk, period_ns, pin_expr)
    out_dir: Path,
) -> CompiledDftResult:
    dft_dir = out_dir / dialect_name / "cuts" / cut_profile.name / "dft"
    dft_dir.mkdir(parents=True, exist_ok=True)
    case_lines: list[str] = [
        f"# AUTO-GENERATED by soc_sdc v{__version__} | DFT Case Only ({dialect_name})",
        f"# Cut: {cut_profile.name} | DFT Mode: {dft_mode}",
        "# Strictly zero create_clock / create_generated_clock / set_clock_groups.",
        "",
    ]

    # Pinmux DFT case
    if pmx_mf is not None:
        pmx_key = spec.overview.dft_pinmux_mode_map.get(dft_mode, "scan")
        rel = _lookup_ci(pmx_mf.dft_modes, pmx_key)
        if rel:
            sp = resolve_pinmux_sdc_path(pmx_mf, rel)
            if sp is not None and sp.is_file():
                case_lines.append(f"# Pinmux DFT mode: {pmx_key}")
                case_lines.extend(
                    expand_pinmux_sdc(
                        sp,
                        pmx_inst.hier_path if pmx_inst else "",
                        pmx_mf.padring_inst_name,
                        pmx_mf.subst_vars,
                    )
                )
                case_lines.append("")

    # CRG DFT case
    if crg_mf is not None:
        crg_p = resolve_crg_sdc_path(crg_mf, dialect_name, dft_mode, dft=True)
        if crg_p is not None and crg_p.is_file():
            crg_hp = hier_prefix(crg_inst.hier_path) if crg_inst else ""
            crg_blk_hp = _resolve_crg_blk_hp(spec, crg_inst, crg_mf)
            raw = load_and_strip_crg_sdc(crg_p, crg_hp, crg_blk_hp, crg_mf.subst_vars)
            case_lines.append(f"# CRG DFT mode: {dft_mode}")
            case_lines.extend(
                prune_crg_dft_sdc(
                    raw,
                    pruned_crgs,
                    dft_no_scan_en=spec.overview.dft_no_scan_en,
                    strip_internal_anchors=spec.overview.strip_internal_anchors,
                )
            )

    case_text = "\n".join(case_lines) + "\n"
    for forbidden in ("create_clock ", "create_generated_clock ", "set_clock_groups "):
        if re.search(rf"(?m)^\s*{re.escape(forbidden)}", case_text):
            raise ValueError(
                f"DFT case_{dft_mode}.sdc violated zero-clock rule (found '{forbidden.strip()}')"
            )

    case_path = dft_dir / f"case_{dft_mode}.sdc"
    case_path.write_text(case_text, encoding="utf-8")

    # Optional isolated basic_clks_<m>.sdc
    basic_path: Path | None = None
    if spec.overview.dft_emit_basic_clks:
        scan_port = spec.overview.scan_clk_port or "scan_clk"
        scan_per = spec.overview.scan_clk_period_ns
        b_lines = [
            f"# AUTO-GENERATED by soc_sdc v{__version__} | Optional Basic DFT Clocks",
            f"# Cut: {cut_profile.name} | DFT Mode: {dft_mode}",
            f"create_clock -name dft_scan_clk -period {scan_per:.4f} [get_ports {scan_port}]",
        ]
        if (
            dft_mode in ("atspeed_capture", "mbist")
            and spec.overview.atspeed_use_func_clks
            and func_root_clks
        ):
            names: list[str] = []
            for cname, per, tgt in func_root_clks:
                b_lines.append(f"create_clock -name {cname} -period {per:.4f} {tgt}")
                names.append(cname)
            b_lines.append(
                f"set_clock_groups -asynchronous -group [get_clocks dft_scan_clk] "
                f"-group [get_clocks [list {' '.join(names)}]]"
            )
        basic_path = dft_dir / f"basic_clks_{dft_mode}.sdc"
        basic_path.write_text("\n".join(b_lines) + "\n", encoding="utf-8")

    ext_files = _resolve_ext_dft_files(spec, dft_mode)
    rel_case = str(case_path.relative_to(out_dir))
    if ext_files:
        dft_clk_files = list(ext_files)
    elif basic_path is not None:
        dft_clk_files = [str(basic_path.relative_to(out_dir))]
    else:
        dft_clk_files = []
    load_order = [rel_case, *dft_clk_files]

    return CompiledDftResult(
        cut_name=cut_profile.name,
        dft_mode=dft_mode,
        dialect=dialect_name,
        case_path=case_path,
        basic_clks_path=basic_path,
        ext_dft_files=ext_files,
        dft_clock_files=dft_clk_files,
        load_order=load_order,
    )


def _extract_func_root_clocks(
    crg_mf: UpstreamCrgManifest | None,
    crg_hp: str,
    pruned_crgs: set[str],
    pruned_shared: set[str],
) -> list[tuple[str, float, str]]:
    if crg_mf is None:
        return []
    out: list[tuple[str, float, str]] = []
    seen: set[str] = set()
    view = crg_mf.default_view
    dead = compute_pruned_clks(view, pruned_crgs, pruned_shared)
    for clk, src in view.clock_sources.items():
        if clk in dead or clk in seen:
            continue
        if str(src.get("kind") or "root") != "root" and "targets" not in src:
            continue
        per = view.clock_periods_ns.get(clk)
        if per is None:
            continue
        targets = src.get("targets") or []
        tgt_expr = ""
        for t in targets:
            if isinstance(t, dict) and str(t.get("crg_id") or "") not in pruned_crgs:
                expr = _target_dict_to_tcl(t, crg_hp)
                if expr:
                    tgt_expr = expr
                    break
        if not tgt_expr:
            if src.get("port"):
                tgt_expr = f"[get_ports {src['port']}]"
            elif src.get("pin"):
                tgt_expr = f'[get_pins "{escape_tcl_brackets(crg_hp + src["pin"])}"]'
        if tgt_expr:
            seen.add(clk)
            out.append((clk, float(per), tgt_expr))
    return out


def resolve_cut_profiles(
    spec: SocSdcSpec,
    cli_cut_name: str | None = None,
    cli_cuts: dict[str, str] | None = None,
) -> list[CutProfile]:
    base_dir = spec.source_path.parent if spec.source_path else Path.cwd()
    cuts_path = (
        (base_dir / spec.overview.cuts_file).resolve()
        if spec.overview.cuts_file
        else None
    )
    if cuts_path is None:
        default_cuts = (base_dir / "cuts.yaml").resolve()
        if default_cuts.is_file():
            cuts_path = default_cuts
    profiles = parse_cuts_yaml(cuts_path)
    if cli_cut_name and cli_cuts:
        overrides = {norm_hier(k) or k: v.lower() for k, v in cli_cuts.items()}
        profiles.append(
            CutProfile(name=cli_cut_name, default_view="rtl", overrides=overrides)
        )
    return profiles


def build_project(
    spec: SocSdcSpec,
    out_dir: Path,
    *,
    strict: bool = False,
    cli_cut_name: str | None = None,
    cli_cuts: dict[str, str] | None = None,
) -> BuildResult:
    """Compile the full v2.0 static package: 3 dialects x Cuts x Func/DFT + physical + audit."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    issues: list[LintIssue] = []

    (crg_inst, crg_mf), (pmx_inst, pmx_mf) = _find_crg_and_pinmux(spec)
    roots, tree_issues = build_hierarchy_tree(spec)
    issues.extend(tree_issues)
    profiles = resolve_cut_profiles(spec, cli_cut_name=cli_cut_name, cli_cuts=cli_cuts)
    active_modes = spec.active_modes()
    if not active_modes:
        active_modes = [
            ModeRow(
                chip_mode="DEFAULT",
                crg_mode="default",
                pinmux_scenario="FUNC_BASE",
                active=True,
            )
        ]

    cuts_out: dict[str, CutBuildResult] = {}
    all_active_scopes: list[ActiveCutScope] = []
    all_emitted_sdcs: list[Path] = []
    crg_hp = hier_prefix(crg_inst.hier_path) if crg_inst else ""

    for cp in profiles:
        active_scope = collect_active_cut_scope(spec, roots, cp)
        all_active_scopes.append(active_scope)
        pruned_crgs = (
            compute_pruned_crgs(crg_inst.hier_path, crg_mf, active_scope.etm_partitions)
            if (crg_inst and crg_mf)
            else set()
        )

        # SOC-L13: check ETM reverse clock-out
        if crg_mf is not None:
            issues.extend(
                check_etm_reverse_clocks(
                    crg_mf,
                    pruned_crgs,
                    active_scope.macro_clocks,
                    active_scope.etm_inst_ids,
                    active_scope.etm_partitions,
                )
            )

        cut_res = CutBuildResult(
            cut_name=cp.name,
            partition_views=dict(active_scope.partition_views),
            etm_partitions=list(active_scope.etm_partitions),
            pruned_crgs=sorted(pruned_crgs),
            pruned_clocks_by_mode={},
            reemitted_shared_roots=[],
            dynamically_downgraded_hw_reqs=[],
        )

        seen_shared: set[str] = set()
        seen_downgraded: set[str] = set()
        pruned_shared_union: set[str] = set()

        for dname in DIALECTS:
            cut_res.func_modes[dname] = {}
            cut_res.dft_modes[dname] = {}
            for mr in active_modes:
                m_res, m_meta = _compile_func_mode(
                    spec=spec,
                    cut_profile=cp,
                    active_scope=active_scope,
                    mode=mr,
                    dialect_name=dname,
                    crg_inst=crg_inst,
                    crg_mf=crg_mf,
                    pmx_inst=pmx_inst,
                    pmx_mf=pmx_mf,
                    pruned_crgs=pruned_crgs,
                    out_dir=out_dir,
                    issues=issues,
                    emit_audit_script=(dname == DIALECTS[0]),
                )
                cut_res.func_modes[dname][mr.chip_mode] = m_res
                all_emitted_sdcs.append(m_res.sdc_path)
                if dname == DIALECTS[0]:
                    cut_res.pruned_clocks_by_mode[mr.chip_mode] = m_meta["pruned_clks"]
                    pruned_shared_union.update(m_meta["pruned_shared_clks"])
                    for sr in m_meta["reemitted_shared_roots"]:
                        k = f"{sr['clock']}:{sr['surviving_pins']}"
                        if k not in seen_shared:
                            seen_shared.add(k)
                            cut_res.reemitted_shared_roots.append(sr)
                    for dw in m_meta["dynamically_downgraded_hw_reqs"]:
                        k = f"{dw['port']}:{dw['src_crg']}"
                        if k not in seen_downgraded:
                            seen_downgraded.add(k)
                            cut_res.dynamically_downgraded_hw_reqs.append(dw)

            func_roots = _extract_func_root_clocks(
                crg_mf, crg_hp, pruned_crgs, pruned_shared_union
            )
            for dm in DFT_MODES:
                d_res = _compile_dft_mode(
                    spec=spec,
                    cut_profile=cp,
                    dft_mode=dm,
                    dialect_name=dname,
                    crg_inst=crg_inst,
                    crg_mf=crg_mf,
                    pmx_inst=pmx_inst,
                    pmx_mf=pmx_mf,
                    pruned_crgs=pruned_crgs,
                    func_root_clks=func_roots,
                    out_dir=out_dir,
                )
                cut_res.dft_modes[dname][dm] = d_res
                all_emitted_sdcs.append(d_res.case_path)
                if d_res.basic_clks_path is not None:
                    all_emitted_sdcs.append(d_res.basic_clks_path)
                    if d_res.ext_dft_files and dname == DIALECTS[0]:
                        issues.append(
                            LintIssue(
                                "SOC-DFT-INFO",
                                "INFO",
                                f"DFT mode '{dm}' has both EXT_DFT_SDC ({d_res.ext_dft_files}) and basic_clks; prioritizing EXT_DFT_SDC in load_order",
                                f"{cp.name}:{dm}",
                            )
                        )

        cuts_out[cp.name] = cut_res

    # Physical skeletons
    physical_paths = _write_physical_skeletons(out_dir)

    # Full static lint (SOC-L01..L15)
    lint_issues = run_static_lint(
        spec=spec,
        cuts=cuts_out,
        active_scopes=all_active_scopes,
        crg_manifest=crg_mf,
        pinmux_manifest=pmx_mf,
        emitted_sdcs=all_emitted_sdcs,
        existing_issues=issues,
        strict=strict,
    )

    # Audit report
    audit_dir = out_dir / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    audit_report_path = audit_dir / "signoff_audit_report.md"
    audit_report_path.write_text(
        generate_audit_report(spec=spec, cuts=cuts_out, lint_issues=lint_issues),
        encoding="utf-8",
    )

    # Self-only subsystem handoff v2.0
    handoff_path: Path | None = None
    if spec.overview.scope == "SUBSYS":
        handoff_path = out_dir / f"{spec.overview.chip_name}_handoff.yaml"
        dump_subsys_handoff(_build_subsys_handoff(spec, handoff_path), handoff_path)

    # manifest.yaml v2.0
    upstream_dict: dict[str, Any] = {}
    if crg_inst and crg_mf:
        upstream_dict[crg_inst.inst_id] = {
            "kind": "soc_crg",
            "manifest": crg_inst.manifest_or_file,
            "sha256": crg_mf.sha256,
        }
    if pmx_inst and pmx_mf:
        upstream_dict[pmx_inst.inst_id] = {
            "kind": "pinmux_gen",
            "manifest": pmx_inst.manifest_or_file,
            "sha256": pmx_mf.sha256,
        }

    cuts_yaml: dict[str, Any] = {}
    for cname, cres in cuts_out.items():
        dialects_yaml: dict[str, Any] = {}
        for dname in DIALECTS:
            f_map: dict[str, Any] = {}
            for mname, mres in cres.func_modes.get(dname, {}).items():
                entry: dict[str, Any] = {
                    "crg_mode": mres.crg_mode,
                    "pinmux_scenario": mres.pinmux_scenario,
                    "sdc_files": [str(mres.sdc_path.relative_to(out_dir))],
                    "clock_list": str(mres.clock_list_path.relative_to(out_dir)),
                }
                if mres.audit_script_path is not None:
                    entry["audit_script"] = str(
                        mres.audit_script_path.relative_to(out_dir)
                    )
                elif cres.func_modes.get(DIALECTS[0], {}).get(mname):
                    ref_ap = cres.func_modes[DIALECTS[0]][mname].audit_script_path
                    if ref_ap is not None:
                        entry["audit_script"] = str(ref_ap.relative_to(out_dir))
                f_map[mname] = entry
            d_map: dict[str, Any] = {}
            for dm, dres in cres.dft_modes.get(dname, {}).items():
                d_entry: dict[str, Any] = {
                    "case_file": str(dres.case_path.relative_to(out_dir)),
                    "dft_clock_files": list(dres.dft_clock_files),
                    "load_order": dres.load_order,
                }
                d_map[dm] = d_entry
            dialects_yaml[dname] = {"func_modes": f_map, "dft_modes": d_map}
        cuts_yaml[cname] = {
            "partition_views": cres.partition_views,
            "pruned_crgs": cres.pruned_crgs,
            "pruned_clocks_by_mode": cres.pruned_clocks_by_mode,
            "dynamically_downgraded_hw_reqs": cres.dynamically_downgraded_hw_reqs,
            "dialects": dialects_yaml,
        }

    manifest_data: dict[str, Any] = {
        "schema_version": "2.0",
        "chip_name": spec.overview.chip_name,
        "scope": spec.overview.scope,
        "top_module": spec.overview.top_module,
        "generated_by": f"soc_sdc v{__version__}",
        "provenance": {
            "spec_sha256": spec.spec_sha256,
            "upstream": upstream_dict,
        },
        "cuts": cuts_yaml,
        "physical_skeleton": {
            k: str(v.relative_to(out_dir)) for k, v in physical_paths.items()
        },
        "audit": {
            "report": str(audit_report_path.relative_to(out_dir)),
        },
    }
    manifest_path = out_dir / "manifest.yaml"
    manifest_path.write_text(
        yaml.safe_dump(manifest_data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    return BuildResult(
        out_dir=out_dir,
        manifest_path=manifest_path,
        handoff_path=handoff_path,
        audit_report_path=audit_report_path,
        physical_paths=physical_paths,
        cuts=cuts_out,
        lint_issues=lint_issues,
    )
