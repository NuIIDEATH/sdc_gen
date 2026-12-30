"""Upstream contract loaders for soc_crg v1.2, pinmux_gen v1.3, and subsys handoff v2.0."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import yaml

from .model import (
    CrgClkenInfo,
    CrgHwReqInfo,
    CrgInstanceInfo,
    CrgResetInfo,
    CrgViewSnapshot,
    PinmuxPadSelection,
    PinmuxScenarioSelection,
    SubsysHandoff,
    UpstreamCrgManifest,
    UpstreamPinmuxManifest,
    hier_prefix,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# soc_crg v1.2 Manifest & Static SDC Stripping
# ---------------------------------------------------------------------------


def _parse_crg_view(
    raw: dict[str, Any], default_name: str = "default"
) -> CrgViewSnapshot:
    v_mv = raw.get("voltage_mv")
    sub_modes_raw = raw.get("sub_modes") or {}
    sub_modes: dict[str, dict[str, Any]] = {}
    if isinstance(sub_modes_raw, dict):
        for cid, sm in sub_modes_raw.items():
            if isinstance(sm, dict):
                sub_modes[str(cid)] = dict(sm)

    clken_ratios: dict[str, int | None] = {}
    for k, v in (raw.get("clken_ratios") or {}).items():
        clken_ratios[str(k)] = None if v is None else int(v)

    return CrgViewSnapshot(
        name=str(raw.get("name") or default_name),
        voltage_mv=None if v_mv is None else float(v_mv),
        sub_modes=sub_modes,
        clock_periods_ns={
            str(k): float(v)
            for k, v in (raw.get("clock_periods_ns") or {}).items()
            if v is not None
        },
        clock_sources={
            str(k): dict(v) if isinstance(v, dict) else {}
            for k, v in (raw.get("clock_sources") or {}).items()
        },
        output_clocks=dict(raw.get("output_clocks") or {}),
        domains={
            str(d): [str(c) for c in (clist or [])]
            for d, clist in (raw.get("domains") or {}).items()
        },
        exclusive_pairs=[
            dict(ep)
            for ep in (raw.get("exclusive_pairs") or [])
            if isinstance(ep, dict)
        ],
        explicit_async_pairs=[
            [str(x) for x in pair]
            for pair in (raw.get("explicit_async_pairs") or [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ],
        gated_off_outputs=[str(x) for x in (raw.get("gated_off_outputs") or [])],
        output_periods_ns={
            str(k): float(v)
            for k, v in (raw.get("output_periods_ns") or {}).items()
            if v is not None
        },
        clken_ratios=clken_ratios,
        clken_parent_clocks={
            str(k): [str(c) for c in (clist or [])]
            for k, clist in (raw.get("clken_parent_clocks") or {}).items()
        },
        inst_clocks={
            str(cid): [str(c) for c in (clist or [])]
            for cid, clist in (raw.get("inst_clocks") or {}).items()
        },
        hw_req_dst_clocks={
            str(p): [str(c) for c in (clist or [])]
            for p, clist in (raw.get("hw_req_dst_clocks") or {}).items()
        },
        external_boundary_clocks=[
            str(c) for c in (raw.get("external_boundary_clocks") or [])
        ],
        shared_root_clocks=[
            dict(sr)
            for sr in (raw.get("shared_root_clocks") or [])
            if isinstance(sr, dict)
        ],
    )


def validate_crg_view_conservation(manifest_path: Path, view: CrgViewSnapshot) -> None:
    """Verify (U inst_clocks) U external_boundary_clocks U shared_root_clocks == U domains."""
    lhs: set[str] = set()
    for clist in view.inst_clocks.values():
        lhs.update(clist)
    lhs.update(view.external_boundary_clocks)
    for sr in view.shared_root_clocks:
        clk = sr.get("clock")
        if clk:
            lhs.add(str(clk))

    rhs: set[str] = set()
    for clist in view.domains.values():
        rhs.update(clist)

    # Skip strict error only if upstream manifest omitted inst_clocks completely (legacy minimal fixture)
    if (
        not view.inst_clocks
        and not view.external_boundary_clocks
        and not view.shared_root_clocks
        and rhs
    ):
        raise ValueError(
            f"{manifest_path} view '{view.name}': missing inst_clocks / external_boundary_clocks / shared_root_clocks"
        )

    if lhs != rhs:
        only_lhs = sorted(lhs - rhs)
        only_rhs = sorted(rhs - lhs)
        raise ValueError(
            f"{manifest_path} view '{view.name}': CRG clock set conservation failed! "
            f"Only in inst/ext/shared: {only_lhs}; Only in domains: {only_rhs}"
        )


def load_crg_manifest(manifest_path: Path) -> UpstreamCrgManifest:
    """Load and validate a soc_crg v1.2 manifest YAML."""
    path = Path(manifest_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"CRG manifest not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    artifacts_sdc = (data.get("artifacts") or {}).get("sdc") or {}

    subst_raw = artifacts_sdc.get("subst_vars") or {}
    subst_vars = {
        "hier_prefix": str(subst_raw.get("hier_prefix") or "_crg_hp"),
        "blk_hier_prefix": str(subst_raw.get("blk_hier_prefix") or "_crg_blk_hp"),
    }

    dialects: dict[str, dict[str, Any]] = {}
    for dname, dentry in (artifacts_sdc.get("dialects") or {}).items():
        if not isinstance(dentry, dict):
            continue
        # Strictly keep only `core` under modes (ignore `standalone`)
        modes_core: dict[str, str] = {}
        for mname, mval in (dentry.get("modes") or {}).items():
            if isinstance(mval, dict) and mval.get("core"):
                modes_core[str(mname)] = str(mval["core"])
        dft_modes: dict[str, str] = {
            str(dm): str(p) for dm, p in (dentry.get("dft_modes") or {}).items() if p
        }
        dialects[str(dname)] = {"modes": modes_core, "dft_modes": dft_modes}

    crg_instances: dict[str, CrgInstanceInfo] = {}
    for cid, info in (data.get("crg_instances") or {}).items():
        if not isinstance(info, dict):
            continue
        crg_instances[str(cid)] = CrgInstanceInfo(
            crg_id=str(cid),
            rel_hier=str(info.get("rel_hier") or ""),
            module_name=str(info.get("module_name") or ""),
            crg_role=str(info.get("crg_role") or ""),
            subsys_name=str(info.get("subsys_name") or ""),
            all_clocks=[str(c) for c in (info.get("all_clocks") or [])],
            drives_clocks=[
                dict(d)
                for d in (info.get("drives_clocks") or [])
                if isinstance(d, dict)
            ],
        )

    clken_outputs: dict[str, CrgClkenInfo] = {}
    for item in data.get("clken_outputs") or []:
        if not isinstance(item, dict):
            continue
        port = str(item.get("port") or "")
        if not port:
            continue
        def_r = item.get("default_ratio")
        clken_outputs[port] = CrgClkenInfo(
            port=port,
            crg_id=str(item.get("crg_id") or ""),
            derived_from=str(item.get("derived_from") or ""),
            default_ratio=None if def_r is None else int(def_r),
            clken_pin=str(item.get("clken_pin") or ""),
        )

    hw_req_inputs: dict[str, CrgHwReqInfo] = {}
    for item in data.get("hw_req_inputs") or []:
        if not isinstance(item, dict):
            continue
        port = str(item.get("port") or "")
        if not port:
            continue
        b_idx = item.get("bit_index")
        hw_req_inputs[port] = CrgHwReqInfo(
            port=port,
            crg_id=str(item.get("crg_id") or ""),
            dst_clk=str(item.get("dst_clk") or ""),
            dst_domains=[str(d) for d in (item.get("dst_domains") or [])],
            dst_root_ports=[str(p) for p in (item.get("dst_root_ports") or [])],
            resolved_in_crg=bool(item.get("resolved_in_crg", True)),
            src_clk=str(item.get("src_clk") or ""),
            src_crg_id=str(item.get("src_crg_id") or ""),
            sync_stages=int(item.get("sync_stages") or 2),
            is_vector=bool(item.get("is_vector", False)),
            bit_index=None if b_idx is None else int(b_idx),
            data_pin_suffixes=[str(s) for s in (item.get("data_pin_suffixes") or [])],
            sync_inst_variants=[str(s) for s in (item.get("sync_inst_variants") or [])],
        )

    reset_inputs: list[CrgResetInfo] = []
    for item in data.get("reset_inputs") or []:
        if not isinstance(item, dict):
            continue
        reset_inputs.append(
            CrgResetInfo(
                port=str(item.get("port") or ""),
                src_type=str(item.get("src_type") or ""),
                active_low=bool(item.get("active_low", True)),
                owner_when_integrated=str(item.get("owner_when_integrated") or "crg"),
            )
        )

    default_view = _parse_crg_view(
        data.get("default_view") or {}, default_name="default"
    )
    validate_crg_view_conservation(path, default_view)

    modes: dict[str, CrgViewSnapshot] = {}
    for m_raw in data.get("modes") or []:
        if not isinstance(m_raw, dict):
            continue
        mv = _parse_crg_view(m_raw, default_name="mode")
        validate_crg_view_conservation(path, mv)
        modes[mv.name] = mv

    return UpstreamCrgManifest(
        manifest_path=path,
        sha256=sha256_file(path),
        schema_version=str(data.get("schema_version") or "1.2"),
        module=str(data.get("module") or path.stem),
        hier_scope=str(data.get("hier_scope") or "stitched_container"),
        cdc_constraint_mode=str(data.get("cdc_constraint_mode") or "layered"),
        cdc_default_max_delay=float(data.get("cdc_default_max_delay", 20.0)),
        cdc_sync_margin=float(data.get("cdc_sync_margin", 0.8)),
        subst_vars=subst_vars,
        dialects=dialects,
        crg_instances=crg_instances,
        clock_inputs=[
            dict(x) for x in (data.get("clock_inputs") or []) if isinstance(x, dict)
        ],
        clock_outputs=[
            dict(x) for x in (data.get("clock_outputs") or []) if isinstance(x, dict)
        ],
        clken_outputs=clken_outputs,
        hw_req_inputs=hw_req_inputs,
        reset_inputs=reset_inputs,
        default_view=default_view,
        modes=modes,
    )


def resolve_crg_sdc_path(
    manifest: UpstreamCrgManifest,
    dialect: str,
    mode_name: str,
    *,
    dft: bool = False,
) -> Path | None:
    d_entry = manifest.dialects.get(dialect)
    if not d_entry:
        return None
    bucket = d_entry.get("dft_modes" if dft else "modes") or {}
    rel = bucket.get(mode_name)
    if not rel:
        for k, v in bucket.items():
            if k.lower() == mode_name.lower():
                rel = v
                break
    if not rel:
        return None
    return (manifest.manifest_path.parent / rel).resolve()


def load_and_strip_crg_sdc(
    sdc_path: Path,
    crg_hp: str,
    blk_hp: str,
    subst_vars: dict[str, str],
) -> list[str]:
    """Strip # @crg_preamble_begin/end and # @crg_epilogue, then substitute ${_<var>}."""
    if not sdc_path.is_file():
        raise FileNotFoundError(f"CRG SDC file not found: {sdc_path}")
    raw_lines = sdc_path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    in_preamble = False
    skip_epilogue_unset = False

    hp_var = subst_vars.get("hier_prefix", "_crg_hp")
    blk_var = subst_vars.get("blk_hier_prefix", "_crg_blk_hp")

    for line in raw_lines:
        s = line.strip()
        if s == "# @crg_preamble_begin":
            in_preamble = True
            continue
        if s == "# @crg_preamble_end":
            in_preamble = False
            continue
        if in_preamble:
            continue
        if s == "# @crg_epilogue":
            skip_epilogue_unset = True
            continue
        if skip_epilogue_unset:
            if not s:
                continue
            if s.startswith("unset "):
                skip_epilogue_unset = False
                continue
            skip_epilogue_unset = False
        rendered = line.replace(f"${{{hp_var}}}", crg_hp).replace(
            f"${{{blk_var}}}", blk_hp
        )
        out.append(rendered)

    joined = "\n".join(out)
    if re.search(r"\$\{_crg_", joined):
        raise ValueError(
            f"{sdc_path}: residual ${{_crg_*}} variable left after static expansion"
        )
    return out


# ---------------------------------------------------------------------------
# pinmux_gen v1.3 Manifest & Static SDC Expansion
# ---------------------------------------------------------------------------


def load_pinmux_manifest(manifest_path: Path) -> UpstreamPinmuxManifest:
    """Load a pinmux_gen v1.3 manifest YAML."""
    path = Path(manifest_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Pinmux manifest not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    artifacts_sdc = (data.get("artifacts") or {}).get("sdc") or {}

    subst_raw = artifacts_sdc.get("subst_vars") or {}
    subst_vars = {
        "hier_prefix": str(subst_raw.get("hier_prefix") or "_pmx_hp"),
        "padring_inst": str(subst_raw.get("padring_inst") or "_pmx_padring"),
    }

    padring_info = data.get("padring") or {}
    padring_inst = str(padring_info.get("inst_name") or "u_padring")

    sc_sels: dict[str, PinmuxScenarioSelection] = {}
    for sc_name, sc_raw in (data.get("scenario_selections") or {}).items():
        if not isinstance(sc_raw, dict):
            continue
        pads: dict[str, PinmuxPadSelection] = {}
        for pname, pentry in (sc_raw.get("pads") or {}).items():
            if not isinstance(pentry, dict):
                continue
            pads[str(pname)] = PinmuxPadSelection(
                signal=str(pentry.get("signal") or ""),
                func_idx=int(pentry.get("func_idx") or 0),
                direction=str(pentry.get("dir") or "IO").upper(),
                is_clock=bool(pentry.get("is_clock", False)),
                owner_ip=str(pentry.get("owner_ip") or ""),
            )
        in_muxes = dict(sc_raw.get("in_muxes") or {})
        sc_sels[str(sc_name)] = PinmuxScenarioSelection(pads=pads, in_muxes=in_muxes)

    return UpstreamPinmuxManifest(
        manifest_path=path,
        sha256=sha256_file(path),
        schema_version=str(data.get("schema_version") or "1.3"),
        padring_inst_name=padring_inst,
        subst_vars=subst_vars,
        func_base=str(artifacts_sdc.get("func_base") or ""),
        exceptions=str(artifacts_sdc.get("exceptions") or ""),
        scenarios={
            str(k): str(v) for k, v in (artifacts_sdc.get("scenarios") or {}).items()
        },
        dft_modes={
            str(k): str(v) for k, v in (artifacts_sdc.get("dft_modes") or {}).items()
        },
        scenario_selections=sc_sels,
        signal_to_pads={
            str(k): [str(p) for p in (v or [])]
            for k, v in (data.get("signal_to_pads") or {}).items()
        },
        clock_pins=[
            dict(x) for x in (data.get("clock_pins") or []) if isinstance(x, dict)
        ],
        analog_connections=[
            dict(x)
            for x in (data.get("analog_connections") or [])
            if isinstance(x, dict)
        ],
    )


def _pinmux_out_root(manifest: UpstreamPinmuxManifest) -> Path:
    # Typical layout: <out>/manifest/pinmux_manifest.yaml -> <out>/
    if manifest.manifest_path.parent.name == "manifest":
        return manifest.manifest_path.parent.parent
    return manifest.manifest_path.parent


def resolve_pinmux_sdc_path(
    manifest: UpstreamPinmuxManifest, rel_path: str
) -> Path | None:
    if not rel_path:
        return None
    p1 = (_pinmux_out_root(manifest) / rel_path).resolve()
    if p1.is_file():
        return p1
    p2 = (manifest.manifest_path.parent / rel_path).resolve()
    if p2.is_file():
        return p2
    return p1


def expand_pinmux_sdc(
    sdc_path: Path,
    pmx_hier: str,
    padring_inst: str,
    subst_vars: dict[str, str] | None = None,
) -> list[str]:
    """Strip # @pinmux_preamble_begin/end and # @pinmux_epilogue[_begin/end], replace ${_pmx_*}."""
    if not sdc_path.is_file():
        raise FileNotFoundError(f"Pinmux SDC file not found: {sdc_path}")
    sv = subst_vars or {}
    hp_var = sv.get("hier_prefix", "_pmx_hp")
    pr_var = sv.get("padring_inst", "_pmx_padring")
    pmx_hp = hier_prefix(pmx_hier)

    raw_lines = sdc_path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    in_preamble = False
    in_epilogue_block = False
    skip_epilogue_unset = False

    for line in raw_lines:
        s = line.strip()
        if s == "# @pinmux_preamble_begin":
            in_preamble = True
            continue
        if s == "# @pinmux_preamble_end":
            in_preamble = False
            continue
        if in_preamble:
            continue
        if s == "# @pinmux_epilogue_begin":
            in_epilogue_block = True
            continue
        if s == "# @pinmux_epilogue_end":
            in_epilogue_block = False
            continue
        if in_epilogue_block:
            continue
        if s == "# @pinmux_epilogue":
            skip_epilogue_unset = True
            continue
        if skip_epilogue_unset:
            if not s:
                continue
            if s.startswith("unset "):
                skip_epilogue_unset = False
                continue
            skip_epilogue_unset = False

        rendered = line.replace(f"${{{hp_var}}}", pmx_hp).replace(
            f"${{{pr_var}}}", padring_inst
        )
        out.append(rendered)

    joined = "\n".join(out)
    if re.search(r"\$\{_pmx_", joined):
        raise ValueError(
            f"{sdc_path}: residual ${{_pmx_*}} variable left after static expansion"
        )
    return out


def _extract_in_mux_selected_pad(entry: Any) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        for key in ("pad", "selected_pad", "source_pad", "active_pad", "selected"):
            val = entry.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
    return ""


def resolve_pinmux_signal(
    manifest: UpstreamPinmuxManifest | None,
    scenario: str,
    sig: str,
) -> tuple[list[str], str, str | None]:
    """Resolve logical signal name to physical pad(s) for a Pinmux Scenario.

    Returns (pads, status_tag, error_reason).
    """
    sig = sig.strip()
    if not sig:
        return [], "UNMAPPED", "empty signal name"
    if manifest is None:
        return [sig], "DIRECT_PAD", None

    sc_sel = manifest.scenario_selections.get(scenario)
    if sc_sel is None:
        # Case-insensitive fallback
        for k, v in manifest.scenario_selections.items():
            if k.lower() == scenario.lower():
                sc_sel = v
                break

    if sc_sel is None:
        if scenario.upper() == "FUNC_BASE" or not scenario:
            # FUNC_BASE: check direct pad in signal_to_pads or assume physical pad name
            if sig in manifest.signal_to_pads:
                return list(manifest.signal_to_pads[sig]), "MAPPED", None
            return [sig], "DIRECT_PAD", None
        return [], "UNMAPPED", f"Pinmux scenario '{scenario}' not found in manifest"

    # 1. Direct physical pad name match
    if sig in sc_sel.pads:
        return [sig], "DIRECT_PAD", None

    # 2. Logical signal match across active scenario pads
    matched_pads = [
        pname for pname, pinfo in sc_sel.pads.items() if pinfo.signal == sig
    ]

    # 3. Disambiguate multi-source input mux via in_muxes
    if sig in sc_sel.in_muxes:
        selected = _extract_in_mux_selected_pad(sc_sel.in_muxes[sig])
        if selected and selected in matched_pads:
            return [selected], "IN_MUX_RESOLVED", None
        if selected and selected in sc_sel.pads:
            return (
                [],
                "BLOCKED_BY_IN_MUX",
                f"in_muxes selects pad '{selected}' for '{sig}', which is assigned to '{sc_sel.pads[selected].signal}'",
            )
        return (
            [],
            "BLOCKED_BY_IN_MUX",
            f"in_muxes selects '{selected}' for '{sig}', which is not active in scenario '{scenario}'",
        )

    if not matched_pads:
        return (
            [],
            "UNMAPPED",
            f"signal '{sig}' is not mapped to any active pad in scenario '{scenario}'",
        )

    if len(matched_pads) > 1:
        return matched_pads, "MAPPED_BROADCAST", None
    return matched_pads, "MAPPED", None


# ---------------------------------------------------------------------------
# Subsystem Self-Only Handoff v2.0
# ---------------------------------------------------------------------------


def load_subsys_handoff(path: Path) -> SubsysHandoff:
    """Load a self-only <subsys>_handoff.yaml (schema v2.0)."""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Subsystem handoff file not found: {p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    insts = data.get("instances") or {}
    return SubsysHandoff(
        schema_version=str(data.get("schema_version") or "2.0"),
        subsys_name=str(data.get("subsys_name") or p.stem),
        top_module=str(data.get("top_module") or ""),
        spec_sha256=str(data.get("spec_sha256") or ""),
        hard_macros=[
            dict(x) for x in (insts.get("hard_macros") or []) if isinstance(x, dict)
        ],
        raw_ips=[dict(x) for x in (insts.get("raw_ips") or []) if isinstance(x, dict)],
        child_subsystems=[
            dict(x)
            for x in (insts.get("child_subsystems") or [])
            if isinstance(x, dict)
        ],
        macro_clocks=[
            dict(x) for x in (data.get("macro_clocks") or []) if isinstance(x, dict)
        ],
        links=[dict(x) for x in (data.get("links") or []) if isinstance(x, dict)],
        cdc_rules=[
            dict(x) for x in (data.get("cdc_rules") or []) if isinstance(x, dict)
        ],
        exceptions=[
            dict(x) for x in (data.get("exceptions") or []) if isinstance(x, dict)
        ],
        source_path=p,
    )


def dump_subsys_handoff(handoff: SubsysHandoff, out_path: Path) -> Path:
    """Write a self-only <subsys>_handoff.yaml (schema v2.0)."""
    payload: dict[str, Any] = {
        "schema_version": "2.0",
        "subsys_name": handoff.subsys_name,
        "top_module": handoff.top_module,
        "spec_sha256": handoff.spec_sha256,
        "instances": {
            "hard_macros": handoff.hard_macros,
            "raw_ips": handoff.raw_ips,
            "child_subsystems": handoff.child_subsystems,
        },
        "macro_clocks": handoff.macro_clocks,
        "links": handoff.links,
        "cdc_rules": handoff.cdc_rules,
        "exceptions": handoff.exceptions,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return out_path
