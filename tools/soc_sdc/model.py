"""Strong dataclass models and hierarchy helpers for soc_sdc v2.0."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DIALECTS: tuple[str, ...] = ("synopsys", "cadence", "vivado")

DFT_MODES: tuple[str, ...] = (
    "stuckat_shift",
    "stuckat_capture",
    "atspeed_shift",
    "atspeed_capture",
    "mbist",
)

DEFAULT_DFT_PINMUX_MAP: dict[str, str] = {
    "stuckat_shift": "scan",
    "stuckat_capture": "scan",
    "atspeed_shift": "scan",
    "atspeed_capture": "scan",
    "mbist": "scan",
}

VALID_INST_TYPES: tuple[str, ...] = (
    "CRG",
    "PINMUX",
    "SUBSYS",
    "HARD_MACRO",
    "RAW_IP",
    "EXT_DFT_SDC",
)

VALID_CUT_VIEWS: tuple[str, ...] = ("rtl", "ilm", "etm")


def norm_hier(path: str | None) -> str:
    """Normalize hierarchy path: strip leading/trailing '/', map '.' to ''."""
    if path is None:
        return ""
    s = str(path).strip().replace("\\", "/")
    s = s.strip("/")
    if s in ("", "."):
        return ""
    parts = [p for p in s.split("/") if p and p != "."]
    return "/".join(parts)


def join_hier(*parts: str | None) -> str:
    """Join hierarchy path segments cleanly."""
    segs: list[str] = []
    for p in parts:
        np = norm_hier(p)
        if np:
            segs.append(np)
    return "/".join(segs)


def hier_prefix(hier: str | None) -> str:
    """Return '' for root or '<hier>/' for non-empty hierarchy path."""
    nh = norm_hier(hier)
    return f"{nh}/" if nh else ""


def is_within(child: str, parent: str) -> bool:
    """Return True if child path equals or sits inside parent path."""
    c = norm_hier(child)
    p = norm_hier(parent)
    if not p:
        return False
    return c == p or c.startswith(p + "/")


def mode_in_scope(mode_name: str, scope: str | None) -> bool:
    """Check whether mode_name matches comma-separated Mode_Scope ('ALL' matches everything)."""
    if scope is None:
        return True
    s = str(scope).strip()
    if not s or s.upper() == "ALL":
        return True
    tokens = {t.strip().upper() for t in s.replace(";", ",").split(",") if t.strip()}
    return "ALL" in tokens or mode_name.strip().upper() in tokens


def parse_kv_params(raw: str | None) -> dict[str, str]:
    """Parse 'k1=v1;k2=v2' or 'k1:v1,k2:v2' parameter string into dict."""
    if not raw:
        return {}
    out: dict[str, str] = {}
    sep = ";" if ";" in raw else ","
    for item in str(raw).split(sep):
        tok = item.strip()
        if not tok:
            continue
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k.strip()] = v.strip()
        elif ":" in tok:
            k, v = tok.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def escape_tcl_brackets(path: str) -> str:
    """Escape '[' and ']' inside double-quoted Tcl pin/cell paths."""
    return path.replace("[", r"\[").replace("]", r"\]")


def sanitize_ident(name: str) -> str:
    """Sanitize a string for safe use in Tcl variable/group names."""
    chars = [c if (c.isalnum() or c == "_") else "_" for c in str(name)]
    out = "".join(chars).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "unnamed"


# ---------------------------------------------------------------------------
# Excel 8-Sheet Input Models
# ---------------------------------------------------------------------------


@dataclass
class OverviewConfig:
    chip_name: str
    scope: str  # "CHIP_TOP" | "SUBSYS"
    top_module: str
    cdc_default_max_delay: float = 20.0
    cdc_sync_margin: float = 0.8
    cuts_file: str = ""
    dft_no_scan_en: bool = False
    dft_pinmux_mode_map: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_DFT_PINMUX_MAP)
    )
    dft_emit_basic_clks: bool = False
    scan_clk_port: str = ""
    scan_clk_period_ns: float = 20.0
    atspeed_use_func_clks: bool = True
    strip_internal_anchors: bool = True


@dataclass
class ModeRow:
    chip_mode: str
    crg_mode: str
    pinmux_scenario: str = ""
    active: bool = True
    description: str = ""


@dataclass
class InstanceSpec:
    inst_id: str
    inst_type: str  # CRG | PINMUX | SUBSYS | HARD_MACRO | RAW_IP | EXT_DFT_SDC
    hier_path: str = ""
    parent_inst: str = ""
    manifest_or_file: str = ""
    integration_mode: str = ""  # MANIFEST | HIER_VAR | DIRECT
    hier_var_name: str = ""
    default_cut: str = "rtl"
    notes: str = ""


@dataclass
class MacroClockSpec:
    clk_name: str
    inst_id: str = ""
    target_type: str = "PIN"  # PIN | PORT | VIRTUAL
    rel_pin_or_port: str = ""
    period_ns: float = 10.0
    duty_pct: float = 50.0
    domain: str = ""
    mode_scope: str = "ALL"
    cut_scope: str = "ALL"  # ALL | ETM_ONLY
    notes: str = ""
    origin: str = "top"
    abs_hier: str = ""


@dataclass
class LinkSpec:
    link_id: str
    kind: str  # CLKEN | EXT_HW_REQ
    mode_scope: str = "ALL"
    view_scope: str = "INTERNAL"  # INTERNAL | INTERFACE
    crg_inst: str = ""
    crg_signal: str = ""
    peer_clk_or_pattern: str = ""
    owner: str = ""
    reason: str = ""
    origin: str = "top"
    subsys_hier: str = ""


@dataclass
class BoundaryBudgetSpec:
    """5_IO_Timing row when scope == SUBSYS."""

    rule_id: str
    direction: str  # IN | OUT | INOUT
    ports_or_all_other: str
    ref_clock: str
    is_virtual: bool = False
    input_max: str = ""
    input_min: str = ""
    output_max: str = ""
    output_min: str = ""
    mode_scope: str = "ALL"
    notes: str = ""


@dataclass
class PadInterfaceSpec:
    """5_IO_Timing row when scope == CHIP_TOP."""

    if_id: str
    signal_or_pad: str
    direction: str  # IN | OUT | INOUT
    mode_scope: str = "ALL"
    timing_type: str = "SYS_SYNC"  # ASYNC | SYS_SYNC | TEMPLATE
    ref_clock: str = ""
    use_vclk: bool = False
    max_delay_ns: float | None = None
    min_delay_ns: float | None = None
    derived_clk_signal: str = ""
    template_name: str = ""
    template_params: str = ""
    notes: str = ""


@dataclass
class CdcRuleSpec:
    rule_id: str
    rule_type: str  # GLOBAL | BRIDGE | INST | INCLUDE
    mode_scope: str = "ALL"
    view_scope: str = "INTERNAL"
    src_clk: str = "ANY"
    dst_clk: str = "ANY"
    ref_or_template_or_file: str = ""
    target_pattern: str = ""
    stages: int = 2
    margin: float | None = None
    bus_factor: float | None = None
    owner: str = ""
    reason: str = ""
    origin: str = "top"
    subsys_hier: str = ""


@dataclass
class ExceptionSpec:
    ex_id: str
    ex_type: str  # FP | MCP | CASE | RAW_SDC | FILE
    mode_scope: str = "ALL"
    stage_scope: str = "ALL"  # ALL | PRE_CTS | POST_CTS
    view_scope: str = "INTERNAL"  # INTERNAL | INTERFACE
    from_obj: str = ""
    through_obj: str = ""
    to_obj: str = ""
    value_or_sdc: str = ""
    owner: str = ""
    reason: str = ""
    origin: str = "top"
    subsys_hier: str = ""
    source_file: str = ""


@dataclass
class ClockGroupRuleSpec:
    rule_id: str
    relation: str  # SYNC_MERGE | ASYNC | PHYS_EXCL | LOG_EXCL
    mode_scope: str = "ALL"
    group_a: str = ""
    group_b: str = ""
    notes: str = ""


@dataclass
class SocSdcSpec:
    overview: OverviewConfig
    modes: list[ModeRow] = field(default_factory=list)
    instances: list[InstanceSpec] = field(default_factory=list)
    macro_clocks: list[MacroClockSpec] = field(default_factory=list)
    links: list[LinkSpec] = field(default_factory=list)
    boundary_budgets: list[BoundaryBudgetSpec] = field(default_factory=list)
    pad_interfaces: list[PadInterfaceSpec] = field(default_factory=list)
    cdc_rules: list[CdcRuleSpec] = field(default_factory=list)
    exceptions: list[ExceptionSpec] = field(default_factory=list)
    clock_groups: list[ClockGroupRuleSpec] = field(default_factory=list)
    source_path: Path | None = None
    spec_sha256: str = ""
    included_files: list[str] = field(default_factory=list)

    def active_modes(self) -> list[ModeRow]:
        return [m for m in self.modes if m.active]


# ---------------------------------------------------------------------------
# Upstream Manifests & Handoff Models
# ---------------------------------------------------------------------------


@dataclass
class CrgInstanceInfo:
    crg_id: str
    rel_hier: str = ""
    module_name: str = ""
    crg_role: str = ""
    subsys_name: str = ""
    all_clocks: list[str] = field(default_factory=list)
    drives_clocks: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class CrgHwReqInfo:
    port: str
    crg_id: str = ""
    dst_clk: str = ""
    dst_domains: list[str] = field(default_factory=list)
    dst_root_ports: list[str] = field(default_factory=list)
    resolved_in_crg: bool = True
    src_clk: str = ""
    src_crg_id: str = ""
    sync_stages: int = 2
    is_vector: bool = False
    bit_index: int | None = None
    data_pin_suffixes: list[str] = field(default_factory=list)
    sync_inst_variants: list[str] = field(default_factory=list)


@dataclass
class CrgClkenInfo:
    port: str
    crg_id: str = ""
    derived_from: str = ""
    default_ratio: int | None = None
    clken_pin: str = ""


@dataclass
class CrgResetInfo:
    port: str
    src_type: str = ""
    active_low: bool = True
    owner_when_integrated: str = "crg"


@dataclass
class CrgViewSnapshot:
    name: str  # "default" or mode name
    voltage_mv: float | None = None
    sub_modes: dict[str, dict[str, Any]] = field(default_factory=dict)
    clock_periods_ns: dict[str, float] = field(default_factory=dict)
    clock_sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    output_clocks: dict[str, Any] = field(default_factory=dict)
    domains: dict[str, list[str]] = field(default_factory=dict)
    exclusive_pairs: list[dict[str, Any]] = field(default_factory=list)
    explicit_async_pairs: list[list[str]] = field(default_factory=list)
    gated_off_outputs: list[str] = field(default_factory=list)
    output_periods_ns: dict[str, float] = field(default_factory=dict)
    clken_ratios: dict[str, int | None] = field(default_factory=dict)
    clken_parent_clocks: dict[str, list[str]] = field(default_factory=dict)
    inst_clocks: dict[str, list[str]] = field(default_factory=dict)
    hw_req_dst_clocks: dict[str, list[str]] = field(default_factory=dict)
    external_boundary_clocks: list[str] = field(default_factory=list)
    shared_root_clocks: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class UpstreamCrgManifest:
    manifest_path: Path
    sha256: str
    schema_version: str
    module: str
    hier_scope: str
    cdc_constraint_mode: str = "layered"
    cdc_default_max_delay: float = 20.0
    cdc_sync_margin: float = 0.8
    subst_vars: dict[str, str] = field(
        default_factory=lambda: {
            "hier_prefix": "_crg_hp",
            "blk_hier_prefix": "_crg_blk_hp",
        }
    )
    dialects: dict[str, dict[str, Any]] = field(default_factory=dict)
    crg_instances: dict[str, CrgInstanceInfo] = field(default_factory=dict)
    clock_inputs: list[dict[str, Any]] = field(default_factory=list)
    clock_outputs: list[dict[str, Any]] = field(default_factory=list)
    clken_outputs: dict[str, CrgClkenInfo] = field(default_factory=dict)
    hw_req_inputs: dict[str, CrgHwReqInfo] = field(default_factory=dict)
    reset_inputs: list[CrgResetInfo] = field(default_factory=list)
    default_view: CrgViewSnapshot = field(
        default_factory=lambda: CrgViewSnapshot(name="default")
    )
    modes: dict[str, CrgViewSnapshot] = field(default_factory=dict)

    def get_view(self, mode_name: str) -> CrgViewSnapshot | None:
        key = mode_name.strip()
        if key.lower() == "default":
            return self.default_view
        if key in self.modes:
            return self.modes[key]
        for k, v in self.modes.items():
            if k.lower() == key.lower():
                return v
        return None


@dataclass
class PinmuxPadSelection:
    signal: str
    func_idx: int = 0
    direction: str = "IO"
    is_clock: bool = False
    owner_ip: str = ""


@dataclass
class PinmuxScenarioSelection:
    pads: dict[str, PinmuxPadSelection] = field(default_factory=dict)
    in_muxes: dict[str, Any] = field(default_factory=dict)


@dataclass
class UpstreamPinmuxManifest:
    manifest_path: Path
    sha256: str
    schema_version: str
    padring_inst_name: str = "u_padring"
    subst_vars: dict[str, str] = field(
        default_factory=lambda: {
            "hier_prefix": "_pmx_hp",
            "padring_inst": "_pmx_padring",
        }
    )
    func_base: str = ""
    exceptions: str = ""
    scenarios: dict[str, str] = field(default_factory=dict)
    dft_modes: dict[str, str] = field(default_factory=dict)
    scenario_selections: dict[str, PinmuxScenarioSelection] = field(
        default_factory=dict
    )
    signal_to_pads: dict[str, list[str]] = field(default_factory=dict)
    clock_pins: list[dict[str, Any]] = field(default_factory=list)
    analog_connections: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SubsysHandoff:
    schema_version: str = "2.0"
    subsys_name: str = ""
    top_module: str = ""
    spec_sha256: str = ""
    hard_macros: list[dict[str, Any]] = field(default_factory=list)
    raw_ips: list[dict[str, Any]] = field(default_factory=list)
    child_subsystems: list[dict[str, Any]] = field(default_factory=list)
    macro_clocks: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    cdc_rules: list[dict[str, Any]] = field(default_factory=list)
    exceptions: list[dict[str, Any]] = field(default_factory=list)
    source_path: Path | None = None


# ---------------------------------------------------------------------------
# Cut Profile, Audit, Lint & Build Results
# ---------------------------------------------------------------------------


@dataclass
class CutProfile:
    name: str
    default_view: str = "rtl"
    overrides: dict[str, str] = field(default_factory=dict)
    force_default: bool = False  # True for built-in all_rtl / all_etm baselines
    has_explicit_default: bool = False  # True when cuts.yaml explicitly sets 'default:'


@dataclass
class LintIssue:
    code: str
    severity: str  # ERROR | WARN | INFO
    message: str
    location: str = ""

    def format_line(self) -> str:
        loc = f" [{self.location}]" if self.location else ""
        return f"{self.severity} {self.code}{loc}: {self.message}"


@dataclass
class AuditCheckItem:
    rule_id: str
    kind: str  # EXT_HW_REQ | CLKEN | CDC | EXCEPTION
    expr: str
    description: str = ""


@dataclass
class CompiledModeResult:
    cut_name: str
    mode_name: str
    crg_mode: str
    pinmux_scenario: str
    dialect: str
    sdc_path: Path
    clock_list_path: Path
    audit_script_path: Path | None
    all_clocks: list[str]
    real_clocks: list[str]
    virtual_clocks: list[str]
    domains: dict[str, list[str]]
    clock_periods_ns: dict[str, float]
    clock_sources: dict[str, dict[str, Any]]
    audit_items: list[AuditCheckItem] = field(default_factory=list)
    pinmux_mappings: list[dict[str, Any]] = field(default_factory=list)
    hw_req_ledger: list[dict[str, Any]] = field(default_factory=list)
    clken_ledger: list[dict[str, Any]] = field(default_factory=list)
    cdc_ledger: list[dict[str, Any]] = field(default_factory=list)
    exception_ledger: list[dict[str, Any]] = field(default_factory=list)
    exclusive_groups: list[tuple[str, str, list[list[str]]]] = field(
        default_factory=list
    )
    async_groups: list[tuple[str, list[list[str]]]] = field(default_factory=list)


@dataclass
class CompiledDftResult:
    cut_name: str
    dft_mode: str
    dialect: str
    case_path: Path
    basic_clks_path: Path | None = None
    ext_dft_files: list[str] = field(default_factory=list)
    dft_clock_files: list[str] = field(default_factory=list)
    load_order: list[str] = field(default_factory=list)


@dataclass
class CutBuildResult:
    cut_name: str
    partition_views: dict[str, str]
    etm_partitions: list[str]
    pruned_crgs: list[str]
    pruned_clocks_by_mode: dict[str, list[str]]
    reemitted_shared_roots: list[dict[str, Any]]
    dynamically_downgraded_hw_reqs: list[dict[str, Any]]
    func_modes: dict[str, dict[str, CompiledModeResult]] = field(default_factory=dict)
    dft_modes: dict[str, dict[str, CompiledDftResult]] = field(default_factory=dict)


@dataclass
class BuildResult:
    out_dir: Path
    manifest_path: Path
    handoff_path: Path | None
    audit_report_path: Path
    physical_paths: dict[str, Path]
    cuts: dict[str, CutBuildResult]
    lint_issues: list[LintIssue]
