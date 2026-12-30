"""Self-contained v2.0 fixtures mirroring soc_crg v1.2 (5 CRGs x 4 modes) & pinmux_gen v1.3."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import yaml
from soc_sdc.excel_io import write_template_excel
from soc_sdc.model import DFT_MODES, DIALECTS, SubsysHandoff
from soc_sdc.upstream import dump_subsys_handoff

MODES_SPEC: dict[str, dict[str, Any]] = {
    "LP": {
        "osc": 41.6667,
        "pll_sys": 5.0,
        "pll_cpu": 4.0,
        "pll_npu": 6.0,
        "clken_ratio": 2,
        "v_top": 750,
        "v_cpu": 700,
        "v_npu": 680,
    },
    "MID": {
        "osc": 41.6667,
        "pll_sys": 3.3333,
        "pll_cpu": 2.5,
        "pll_npu": 4.0,
        "clken_ratio": 2,
        "v_top": 800,
        "v_cpu": 800,
        "v_npu": 750,
    },
    "NOM": {
        "osc": 41.6667,
        "pll_sys": 2.5,
        "pll_cpu": 1.6667,
        "pll_npu": 2.5,
        "clken_ratio": 4,
        "v_top": 850,
        "v_cpu": 850,
        "v_npu": 850,
    },
    "TURBO": {
        "osc": 41.6667,
        "pll_sys": 2.0,
        "pll_cpu": 1.0,
        "pll_npu": 1.6667,
        "clken_ratio": 4,
        "v_top": 900,
        "v_cpu": 950,
        "v_npu": 900,
    },
}


def _render_crg_core_sdc(mode_name: str, cfg: dict[str, Any], dialect: str) -> str:
    osc_p = cfg["osc"]
    sys_p = cfg["pll_sys"]
    cpu_p = cfg["pll_cpu"]
    npu_p = cfg["pll_npu"]
    opt_md = "-datapath_only" if dialect == "vivado" else "-ignore_clock_latency"
    sync_in = (
        "DIRECTION == IN && !IS_CLOCK"
        if dialect == "vivado"
        else (
            "direction == in && is_clock == false"
            if dialect == "cadence"
            else "pin_direction == in && is_clock_pin == false"
        )
    )
    sizeof = "llength" if dialect == "vivado" else "sizeof_collection"

    return "\n".join(
        [
            "# @crg_preamble_begin",
            "set _crg_hp {}",
            "set _crg_blk_hp {}",
            "# @crg_preamble_end",
            "",
            "# @crg_ext_root_begin clk_ext_ref",
            'create_clock -name clk_ext_ref -period 25.0000 -waveform {0.0000 12.5000} [get_pins "${_crg_hp}u_top_crg/clk_ext_ref"]',
            "# @crg_ext_root_end",
            "",
            "# @crg_shared_root_begin osc_24m",
            f'create_clock -name osc_24m -period {osc_p:.4f} -waveform {{0.0000 {osc_p / 2:.4f}}} [get_pins [list "${{_crg_hp}}u_top_crg/osc_24m" "${{_crg_hp}}u_aon_crg/osc_24m" "${{_crg_hp}}u_npu_sub/u_npu_crg/osc_24m"]]',
            "# @crg_shared_root_end",
            "",
            "# @crg_inst_begin top u_top_crg",
            'set_case_analysis 0 [get_pins "${_crg_hp}u_top_crg/dft_scan_mode"]',
            f'create_clock -name pll_sys -period {sys_p:.4f} -waveform {{0.0000 {sys_p / 2:.4f}}} [get_pins "${{_crg_hp}}u_top_crg/pll_sys"]',
            'create_generated_clock -name clk_axi_fab -source [get_pins "${_crg_hp}u_top_crg/pll_sys"] -master_clock [get_clocks pll_sys] -divide_by 2 -add [get_pins "${_crg_hp}u_top_crg/u_clk_tree/u_clk_axi_fab/clk_out"]',
            "# 5. Layer 2 Internal Synchronizer & Shadow Bus Delays (top)",
            f'set _sync_cell [get_pins -quiet -filter "{sync_in}" "${{_crg_hp}}u_top_crg/u_clk_tree/u_sync_top/d_async"]',
            f"if {{[{sizeof} $_sync_cell] > 0}} {{",
            f"    set_max_delay {sys_p:.4f} {opt_md} -to $_sync_cell",
            "}",
            "unset -nocomplain _sync_cell",
            "# 6. Optional Backend Signoff Review Templates (top)",
            "# @crg_inst_end top",
            "",
            "# @crg_inst_begin aon u_aon_crg",
            'set_case_analysis 0 [get_pins "${_crg_hp}u_aon_crg/dft_scan_mode"]',
            'create_clock -name osc_32k -period 30517.5781 -waveform {0.0000 15258.7891} [get_pins "${_crg_hp}u_aon_crg/osc_32k"]',
            "# @crg_inst_end aon",
            "",
            "# @crg_inst_begin peri u_peri_crg",
            'set_case_analysis 0 [get_pins "${_crg_hp}u_peri_crg/dft_scan_mode"]',
            'create_generated_clock -name peri_clk_spi0 -source [get_pins "${_crg_hp}u_top_crg/pll_sys"] -master_clock [get_clocks pll_sys] -divide_by 4 -add [get_pins "${_crg_hp}u_peri_crg/u_clk_tree/u_spi0/clk_out"]',
            "# @crg_inst_end peri",
            "",
            "# @crg_inst_begin cpu u_cpu_sub/u_cluster0/u_cpu_crg",
            'set_case_analysis 0 [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/dft_scan_mode"]',
            "# @crg_ext_root_begin clk_cpu_aux",
            'create_clock -name clk_cpu_aux -period 10.0000 -waveform {0.0000 5.0000} [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/clk_cpu_aux"]',
            "# @crg_ext_root_end",
            f'create_clock -name cpu_pll_cpu -period {cpu_p:.4f} -waveform {{0.0000 {cpu_p / 2:.4f}}} [get_pins "${{_crg_hp}}u_cpu_sub/u_cluster0/u_cpu_crg/pll_cpu"]',
            'create_generated_clock -name cpu_clk_dbg -source [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/pll_cpu"] -master_clock [get_clocks cpu_pll_cpu] -divide_by 2 -add [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/u_clk_tree/u_dbg/clk_out"]',
            "# @crg_inst_end cpu",
            "",
            "# @crg_inst_begin npu u_npu_sub/u_npu_crg",
            'set_case_analysis 0 [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/dft_scan_mode"]',
            f'create_clock -name npu_pll_npu -period {npu_p:.4f} -waveform {{0.0000 {npu_p / 2:.4f}}} [get_pins "${{_crg_hp}}u_npu_sub/u_npu_crg/pll_npu"]',
            'create_generated_clock -name npu_clk_npu_bus -source [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/pll_npu"] -master_clock [get_clocks npu_pll_npu] -divide_by 2 -add [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/u_clk_tree/u_bus/clk_out"]',
            "# @crg_inst_end npu",
            "",
            "# @crg_hw_req_cross_begin top npu hw_req_npu_to_top",
            f'set_max_delay {min(sys_p, npu_p):.4f} {opt_md} -from [get_clocks npu_clk_npu_bus] -to [get_pins -quiet "${{_crg_hp}}u_top_crg/u_clk_tree/u_sync_npu_req/d_async"]',
            "# @crg_hw_req_cross_end top npu hw_req_npu_to_top",
            "",
            "# @crg_epilogue",
            "unset -nocomplain _crg_hp _crg_blk_hp",
            "",
        ]
    )


def _render_crg_dft_sdc(dft_mode: str) -> str:
    return "\n".join(
        [
            "# @crg_preamble_begin",
            "set _crg_hp {}",
            "set _crg_blk_hp {}",
            "# @crg_preamble_end",
            "# @crg_inst_begin top u_top_crg",
            f'set_case_analysis 1 [get_pins "${{_crg_hp}}u_top_crg/dft_scan_mode"] # {dft_mode}',
            'set_case_analysis 1 [get_pins "${_crg_hp}u_top_crg/dft_scan_en"] # @dft_scan_en',
            "# @crg_inst_end top",
            "# @crg_inst_begin npu u_npu_sub/u_npu_crg",
            'set_case_analysis 1 [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/dft_scan_mode"]',
            'set_case_analysis 1 [get_pins "${_crg_hp}u_npu_sub/u_npu_crg/dft_scan_en"] # @dft_scan_en',
            "# @crg_inst_end npu",
            "# @crg_inst_begin cpu u_cpu_sub/u_cluster0/u_cpu_crg",
            'set_case_analysis 1 [get_pins "${_crg_hp}u_cpu_sub/u_cluster0/u_cpu_crg/dft_scan_mode"]',
            "# @crg_inst_end cpu",
            "# @crg_epilogue",
            "unset -nocomplain _crg_hp _crg_blk_hp",
            "",
        ]
    )


def _make_view_snapshot(
    name: str, cfg: dict[str, Any], *, is_default: bool = False
) -> dict[str, Any]:
    osc_p = cfg["osc"]
    sys_p = cfg["pll_sys"]
    cpu_p = cfg["pll_cpu"]
    npu_p = cfg["pll_npu"]
    snap: dict[str, Any] = {
        "clock_periods_ns": {
            "osc_24m": osc_p,
            "osc_32k": 30517.5781,
            "clk_ext_ref": 25.0,
            "pll_sys": sys_p,
            "clk_axi_fab": sys_p * 2.0,
            "peri_clk_spi0": sys_p * 4.0,
            "cpu_pll_cpu": cpu_p,
            "cpu_clk_dbg": cpu_p * 2.0,
            "clk_cpu_aux": 10.0,
            "npu_pll_npu": npu_p,
            "npu_clk_npu_bus": npu_p * 2.0,
        },
        "clock_sources": {
            "osc_24m": {
                "scope": "crg_pin",
                "targets": [
                    {"kind": "pin", "path": "u_top_crg/osc_24m", "crg_id": "top"}
                ],
            },
            "osc_32k": {
                "scope": "crg_pin",
                "targets": [
                    {"kind": "pin", "path": "u_aon_crg/osc_32k", "crg_id": "aon"}
                ],
            },
            "pll_sys": {
                "scope": "crg_pin",
                "targets": [
                    {"kind": "pin", "path": "u_top_crg/pll_sys", "crg_id": "top"}
                ],
            },
            "cpu_pll_cpu": {
                "scope": "crg_pin",
                "targets": [
                    {
                        "kind": "pin",
                        "path": "u_cpu_sub/u_cluster0/u_cpu_crg/pll_cpu",
                        "crg_id": "cpu",
                    }
                ],
            },
            "npu_pll_npu": {
                "scope": "crg_pin",
                "targets": [
                    {
                        "kind": "pin",
                        "path": "u_npu_sub/u_npu_crg/pll_npu",
                        "crg_id": "npu",
                    }
                ],
            },
        },
        "output_clocks": {
            "clk_axi_fab": "clk_axi_fab",
            "peri_clk_spi0": "peri_clk_spi0",
        },
        "domains": {
            "dom_osc24m": ["osc_24m"],
            "dom_osc32k": ["osc_32k"],
            "dom_ext_ref": ["clk_ext_ref"],
            "dom_pll_sys": ["pll_sys", "clk_axi_fab", "peri_clk_spi0"],
            "dom_cpu_pll": ["cpu_pll_cpu", "cpu_clk_dbg"],
            "dom_cpu_aux": ["clk_cpu_aux"],
            "npu__dom_pll_npu": ["npu_pll_npu", "npu_clk_npu_bus"],
        },
        "exclusive_pairs": [
            {
                "name": "excl_sys_vs_aux",
                "relation": "logically_exclusive",
                "branches": [["clk_axi_fab"], ["clk_cpu_aux"]],
            }
        ],
        "explicit_async_pairs": [],
        "gated_off_outputs": [],
        "output_periods_ns": {"clk_axi_fab": sys_p * 2.0, "peri_clk_spi0": sys_p * 4.0},
        "clken_ratios": {"cpu_cluster0__aclken_cpu_dbg": cfg["clken_ratio"]},
        "clken_parent_clocks": {"cpu_cluster0__aclken_cpu_dbg": ["cpu_clk_dbg"]},
        "inst_clocks": {
            "top": ["pll_sys", "clk_axi_fab"],
            "aon": ["osc_32k"],
            "peri": ["peri_clk_spi0"],
            "cpu": ["cpu_pll_cpu", "cpu_clk_dbg", "clk_cpu_aux"],
            "npu": ["npu_pll_npu", "npu_clk_npu_bus"],
        },
        "hw_req_dst_clocks": {
            "hw_req_npu_to_top": ["clk_axi_fab"],
            "hw_req_ext_phy_vec": ["clk_axi_fab"],
            "hw_req_same_block": ["clk_axi_fab"],
        },
        "external_boundary_clocks": ["clk_ext_ref"],
        "shared_root_clocks": [
            {
                "clock": "osc_24m",
                "owner_crg": "top",
                "period_ns": osc_p,
                "duty_cycle": 50.0,
                "target_kind": "crg_pins",
                "pins": [
                    {"crg_id": "top", "rel_pin": "u_top_crg/osc_24m"},
                    {"crg_id": "aon", "rel_pin": "u_aon_crg/osc_24m"},
                    {"crg_id": "npu", "rel_pin": "u_npu_sub/u_npu_crg/osc_24m"},
                ],
            }
        ],
        "sub_modes": {
            "top": {"mode": name, "voltage_mv": cfg["v_top"]},
            "cpu": {"mode": name, "voltage_mv": cfg["v_cpu"]},
            "npu": {"mode": name, "voltage_mv": cfg["v_npu"]},
        },
    }
    if not is_default:
        snap["name"] = name
    return snap


def build_v2_fixture_workspace(
    root: Path,
    *,
    include_npu_reverse_clk: bool = False,
    same_domain_ext_hw: bool = False,
    dft_no_scan_en: bool = False,
    dft_emit_basic_clks: bool = False,
    extra_links: list[list[Any]] | None = None,
    extra_macro_clocks: list[list[Any]] | None = None,
    extra_exceptions: list[list[Any]] | None = None,
    extra_cdc: list[list[Any]] | None = None,
    raw_ip_fixme: bool = False,
) -> Path:
    """Create a complete realistic v2.0 project tree under `root` and return path to spec.xlsx."""
    root.mkdir(parents=True, exist_ok=True)
    crg_dir = root / "crg_out"
    pmx_dir = root / "pinmux_out"
    ho_dir = root / "handoffs"
    ho_dir.mkdir(parents=True, exist_ok=True)

    # 1. Build CRG v1.2 artifacts (3 dialects x 4 modes + default + 5 DFT modes)
    dialects_manifest: dict[str, Any] = {}
    for d in DIALECTS:
        mdir = crg_dir / d / "modes"
        ddir = crg_dir / d / "dft_modes"
        mdir.mkdir(parents=True, exist_ok=True)
        ddir.mkdir(parents=True, exist_ok=True)

        modes_map: dict[str, Any] = {}
        def_core = mdir / "soc_full_default_core.sdc"
        def_core.write_text(
            _render_crg_core_sdc("NOM", MODES_SPEC["NOM"], d), encoding="utf-8"
        )
        modes_map["default"] = {
            "core": f"{d}/modes/{def_core.name}",
            "standalone": f"{d}/modes/unused.sdc",
        }
        for mname, mcfg in MODES_SPEC.items():
            cpath = mdir / f"soc_full_mode_{mname.lower()}_core.sdc"
            cpath.write_text(_render_crg_core_sdc(mname, mcfg, d), encoding="utf-8")
            modes_map[mname] = {
                "core": f"{d}/modes/{cpath.name}",
                "standalone": f"{d}/modes/unused.sdc",
            }

        dft_map: dict[str, str] = {}
        for dm in DFT_MODES:
            dp = ddir / f"soc_full_dft_{dm}.sdc"
            dp.write_text(_render_crg_dft_sdc(dm), encoding="utf-8")
            dft_map[dm] = f"{d}/dft_modes/{dp.name}"

        dialects_manifest[d] = {"modes": modes_map, "dft_modes": dft_map}

    npu_drives = (
        [
            {
                "dst_crg": "top",
                "src_signal": "npu_clk_export",
                "dst_signal": "npu_ret_clk",
                "is_shared_root": False,
            }
        ]
        if include_npu_reverse_clk
        else []
    )
    crg_manifest: dict[str, Any] = {
        "schema_version": "1.2",
        "module": "soc_full",
        "hier_scope": "stitched_container",
        "cdc_constraint_mode": "layered",
        "cdc_default_max_delay": 20.0,
        "cdc_sync_margin": 0.8,
        "artifacts": {
            "sdc": {
                "hier_prefix_var": "CRG_HIER_PREFIX",
                "blk_hier_prefix_var": "CRG_BLK_HIER_PREFIX",
                "subst_vars": {
                    "hier_prefix": "_crg_hp",
                    "blk_hier_prefix": "_crg_blk_hp",
                },
                "dialects": dialects_manifest,
            }
        },
        "crg_instances": {
            "top": {
                "rel_hier": "u_top_crg",
                "module_name": "top_crg",
                "crg_role": "top",
                "subsys_name": "soc",
                "all_clocks": ["pll_sys", "clk_axi_fab"],
                "drives_clocks": [
                    {
                        "dst_crg": "peri",
                        "src_signal": "pll_sys",
                        "dst_signal": "sys_in",
                        "is_shared_root": False,
                    }
                ],
            },
            "aon": {
                "rel_hier": "u_aon_crg",
                "module_name": "aon_crg",
                "crg_role": "aon",
                "subsys_name": "aon",
                "all_clocks": ["osc_32k"],
                "drives_clocks": [],
            },
            "peri": {
                "rel_hier": "u_peri_crg",
                "module_name": "peri_crg",
                "crg_role": "sub",
                "subsys_name": "peri",
                "all_clocks": ["peri_clk_spi0"],
                "drives_clocks": [],
            },
            "cpu": {
                "rel_hier": "u_cpu_sub/u_cluster0/u_cpu_crg",
                "module_name": "cpu_crg",
                "crg_role": "sub",
                "subsys_name": "cpu",
                "all_clocks": ["cpu_pll_cpu", "cpu_clk_dbg", "clk_cpu_aux"],
                "drives_clocks": [],
            },
            "npu": {
                "rel_hier": "u_npu_sub/u_npu_crg",
                "module_name": "npu_crg",
                "crg_role": "sub",
                "subsys_name": "npu",
                "all_clocks": ["npu_pll_npu", "npu_clk_npu_bus"],
                "drives_clocks": npu_drives,
            },
        },
        "clock_inputs": [{"port": "osc_24m", "duty_cycle": 50.0}],
        "clock_outputs": [],
        "clken_outputs": [
            {
                "port": "cpu_cluster0__aclken_cpu_dbg",
                "crg_id": "cpu",
                "derived_from": "cpu_clk_dbg",
                "default_ratio": 4,
                "clken_pin": "u_cpu_sub/u_cluster0/u_cpu_crg/u_clk_tree/u_aclken_cpu_dbg/clken_out",
            }
        ],
        "hw_req_inputs": [
            {
                "port": "hw_req_npu_to_top",
                "crg_id": "top",
                "dst_clk": "clk_axi_fab",
                "dst_domains": ["dom_pll_sys"],
                "resolved_in_crg": True,
                "src_clk": "npu_clk_npu_bus",
                "src_crg_id": "npu",
                "sync_stages": 2,
                "is_vector": False,
                "data_pin_suffixes": ["/d_async"],
                "sync_inst_variants": ["u_top_crg/u_clk_tree/u_sync_npu_req"],
            },
            {
                "port": "hw_req_ext_phy_vec",
                "crg_id": "top",
                "dst_clk": "clk_axi_fab",
                "dst_domains": ["dom_pll_sys"],
                "resolved_in_crg": False,
                "src_clk": "clk_axi_fab" if same_domain_ext_hw else "ddr_dfi_clk",
                "src_crg_id": "",
                "sync_stages": 2,
                "is_vector": True,
                "bit_index": 3,
                "data_pin_suffixes": ["/d_async[3]"],
                "sync_inst_variants": ["u_top_crg/u_clk_tree/u_sync_div_grp"],
            },
            {
                "port": "hw_req_same_block",
                "crg_id": "top",
                "dst_clk": "clk_axi_fab",
                "dst_domains": ["dom_pll_sys"],
                "resolved_in_crg": True,
                "src_clk": "pll_sys",
                "src_crg_id": "top",
                "sync_stages": 2,
                "is_vector": False,
                "data_pin_suffixes": ["/d_async"],
                "sync_inst_variants": ["u_top_crg/u_clk_tree/u_sync_same"],
            },
        ],
        "reset_inputs": [
            {
                "port": "por_rst_n",
                "src_type": "POR",
                "active_low": True,
                "owner_when_integrated": "parent",
            },
            {
                "port": "npu_local_rst_n",
                "src_type": "LOCAL",
                "active_low": True,
                "owner_when_integrated": "crg",
            },
        ],
        "default_view": _make_view_snapshot(
            "default", MODES_SPEC["NOM"], is_default=True
        ),
        "modes": [_make_view_snapshot(mn, mc) for mn, mc in MODES_SPEC.items()],
    }
    crg_mf_path = crg_dir / "soc_full_sdc_manifest.yaml"
    crg_mf_path.write_text(
        yaml.safe_dump(crg_manifest, sort_keys=False), encoding="utf-8"
    )

    # 2. Build Pinmux v1.3 artifacts
    (pmx_dir / "sdc" / "scenarios").mkdir(parents=True, exist_ok=True)
    (pmx_dir / "sdc" / "dft_modes").mkdir(parents=True, exist_ok=True)
    (pmx_dir / "manifest").mkdir(parents=True, exist_ok=True)

    pmx_base = (
        "# @pinmux_preamble_begin\n"
        "set _pmx_hp {}\n"
        "set _pmx_padring u_padring\n"
        "# @pinmux_preamble_end\n"
        'set_case_analysis 0 [get_pins "${_pmx_hp}${_pmx_padring}/sel_func"]\n'
        "# @pinmux_epilogue_begin\n"
        "unset -nocomplain _pmx_hp _pmx_padring\n"
        "# @pinmux_epilogue_end\n"
    )
    (pmx_dir / "sdc" / "func_base.sdc").write_text(pmx_base, encoding="utf-8")
    (pmx_dir / "sdc" / "exceptions.sdc").write_text(
        "# @pinmux_preamble_begin\nset _pmx_hp {}\nset _pmx_padring u_padring\n# @pinmux_preamble_end\n"
        'set_false_path -through [get_pins "${_pmx_hp}u_pinmux_ctrl/static_cfg*"]\n'
        "# @pinmux_epilogue\nunset -nocomplain _pmx_hp _pmx_padring\n",
        encoding="utf-8",
    )
    (pmx_dir / "sdc" / "scenarios" / "func_spi_boot.sdc").write_text(
        pmx_base, encoding="utf-8"
    )
    (pmx_dir / "sdc" / "dft_modes" / "scan.sdc").write_text(
        "# @pinmux_preamble_begin\nset _pmx_hp {}\nset _pmx_padring u_padring\n# @pinmux_preamble_end\n"
        'set_case_analysis 1 [get_pins "${_pmx_hp}${_pmx_padring}/dft_mode"]\n'
        "# @pinmux_epilogue\nunset -nocomplain _pmx_hp _pmx_padring\n",
        encoding="utf-8",
    )

    pmx_manifest = {
        "schema_version": "1.3",
        "padring": {"top_module": "padring_asic", "inst_name": "u_padring"},
        "artifacts": {
            "sdc": {
                "hier_prefix_var": "PINMUX_HIER_PREFIX",
                "padring_inst_var": "PINMUX_PADRING_INST",
                "subst_vars": {
                    "hier_prefix": "_pmx_hp",
                    "padring_inst": "_pmx_padring",
                },
                "func_base": "sdc/func_base.sdc",
                "exceptions": "sdc/exceptions.sdc",
                "scenarios": {"func_spi_boot": "sdc/scenarios/func_spi_boot.sdc"},
                "dft_modes": {"scan": "sdc/dft_modes/scan.sdc"},
            }
        },
        "scenario_selections": {
            "func_spi_boot": {
                "pads": {
                    "PAD_SPI0_SCLK": {
                        "signal": "SPI0_SCLK",
                        "func_idx": 1,
                        "dir": "O",
                        "is_clock": True,
                        "owner_ip": "spi0",
                    },
                    "PAD_SPI0_MISO_A": {
                        "signal": "SPI0_MISO",
                        "func_idx": 1,
                        "dir": "I",
                        "is_clock": False,
                        "owner_ip": "spi0",
                    },
                    "PAD_SPI0_MISO_B": {
                        "signal": "SPI0_MISO",
                        "func_idx": 2,
                        "dir": "I",
                        "is_clock": False,
                        "owner_ip": "spi0",
                    },
                    "PAD_GPIO0": {
                        "signal": "GPIO0",
                        "func_idx": 0,
                        "dir": "IO",
                        "is_clock": False,
                        "owner_ip": "gpio",
                    },
                },
                "in_muxes": {
                    "SPI0_MISO": "PAD_SPI0_MISO_B",
                },
            }
        },
        "signal_to_pads": {
            "SPI0_SCLK": ["PAD_SPI0_SCLK"],
            "SPI0_MISO": ["PAD_SPI0_MISO_A", "PAD_SPI0_MISO_B"],
            "GPIO0": ["PAD_GPIO0"],
        },
        "clock_pins": [],
        "analog_connections": [],
    }
    pmx_mf_path = pmx_dir / "manifest" / "pinmux_manifest.yaml"
    pmx_mf_path.write_text(
        yaml.safe_dump(pmx_manifest, sort_keys=False), encoding="utf-8"
    )

    # 3. Build nested subsystem handoffs: cpu_sub -> core0, npu_sub
    core0_ho = SubsysHandoff(
        subsys_name="core0",
        top_module="cpu_core0_top",
        links=[
            {
                "link_id": "LNK_CORE0_CLKEN",
                "kind": "CLKEN",
                "mode_scope": "ALL",
                "view_scope": "INTERNAL",
                "crg_inst": "top_crg_wrap",
                "crg_signal": "cpu_cluster0__aclken_cpu_dbg",
                "peer_pattern": "u_core0_dbg/*",
                "owner": "alice",
                "reason": "Core0 internal debug APB multicycle",
            }
        ],
        exceptions=[
            {
                "ex_id": "EX_CORE0_INT",
                "type": "FP",
                "mode_scope": "ALL",
                "stage_scope": "ALL",
                "view_scope": "INTERNAL",
                "from_obj": "cell:u_core0_cfg/static_reg*",
                "owner": "alice",
                "reason": "Core0 internal static cfg",
            }
        ],
    )
    dump_subsys_handoff(core0_ho, ho_dir / "core0_handoff.yaml")

    cpu_sub_ho = SubsysHandoff(
        subsys_name="cpu_sub",
        top_module="cpu_sub_top",
        child_subsystems=[
            {
                "inst_id": "core0",
                "rel_hier": "u_cluster0/u_core0",
                "handoff_file": "core0_handoff.yaml",
                "default_cut": "rtl",
            }
        ],
        exceptions=[
            {
                "ex_id": "EX_CPU_SHELL",
                "type": "FP",
                "mode_scope": "ALL",
                "stage_scope": "ALL",
                "view_scope": "INTERFACE",
                "from_obj": "cell:u_cpu_shell/mode_cfg*",
                "owner": "bob",
                "reason": "CPU subsystem shell interface exception",
            }
        ],
    )
    dump_subsys_handoff(cpu_sub_ho, ho_dir / "cpu_sub_handoff.yaml")

    npu_sub_ho = SubsysHandoff(
        subsys_name="npu_sub",
        top_module="npu_sub_top",
        exceptions=[
            {
                "ex_id": "EX_NPU_INT",
                "type": "FP",
                "mode_scope": "ALL",
                "stage_scope": "ALL",
                "view_scope": "INTERNAL",
                "from_obj": "cell:u_npu_cfg/static_reg*",
                "owner": "carol",
                "reason": "NPU internal static cfg",
            }
        ],
    )
    dump_subsys_handoff(npu_sub_ho, ho_dir / "npu_sub_handoff.yaml")

    # 4. Write cuts.yaml
    cuts_p = root / "cuts.yaml"
    cuts_p.write_text(
        yaml.safe_dump(
            {
                "cuts": {
                    "all_rtl": {"default": "rtl"},
                    "all_etm": {"default": "etm"},
                    "tapeout_mix": {
                        "default": "rtl",
                        "u_npu_sub": "etm",
                        "u_cpu_sub": "rtl",
                        "u_cpu_sub/u_cluster0/u_core0": "etm",
                    },
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    # 5. Optional RAW_IP file
    raw_ip_p = root / "ip_sdc" / "eth_mac.sdc"
    raw_ip_p.parent.mkdir(parents=True, exist_ok=True)
    raw_ip_p.write_text(
        ("# FIXME_REVIEW [current_instance]\n" if raw_ip_fixme else "")
        + 'set_false_path -from [get_cells -quiet "u_peri_sub/u_eth_mac/cfg_reg*"]\n',
        encoding="utf-8",
    )

    # 6. Build 8-sheet spec.xlsx
    spec_path = root / "soc_top_sdc.xlsx"
    write_template_excel(spec_path, scope="CHIP_TOP")
    wb = openpyxl.load_workbook(spec_path)

    # Update 1_Overview KV & MODE_MATRIX
    ws1 = wb["1_Overview"]
    kv_updates = {
        "chip_name": "demo_soc",
        "scope": "CHIP_TOP",
        "top_module": "demo_soc_top",
        "cuts_file": "cuts.yaml",
        "dft_no_scan_en": "TRUE" if dft_no_scan_en else "FALSE",
        "dft_emit_basic_clks": "TRUE" if dft_emit_basic_clks else "FALSE",
        "scan_clk_port": "scan_clk",
        "scan_clk_period_ns": 20.0,
        "strip_internal_anchors": "TRUE",
    }
    mm_hdr_row = None
    for r in range(2, ws1.max_row + 1):
        k = ws1.cell(r, 1).value
        if isinstance(k, str) and k in kv_updates:
            ws1.cell(r, 2, kv_updates[k])
        if isinstance(k, str) and k.startswith("# SECTION: MODE_MATRIX"):
            mm_hdr_row = r + 1
    assert mm_hdr_row is not None
    # Clear default row and write 4 modes
    for idx, mname in enumerate(("LP", "MID", "NOM", "TURBO"), 1):
        rr = mm_hdr_row + idx
        ws1.cell(rr, 1, mname)
        ws1.cell(rr, 2, mname)
        ws1.cell(rr, 3, "func_spi_boot")
        ws1.cell(rr, 4, "TRUE")
        ws1.cell(rr, 5, f"{mname} mode")

    # 2_Instances
    ws2 = wb["2_Instances"]
    inst_rows = [
        [
            "top_crg_wrap",
            "CRG",
            "",
            "",
            "crg_out/soc_full_sdc_manifest.yaml",
            "MANIFEST",
            "",
            "",
            "",
        ],
        [
            "pinmux",
            "PINMUX",
            "u_pinmux",
            "",
            "pinmux_out/manifest/pinmux_manifest.yaml",
            "MANIFEST",
            "",
            "",
            "",
        ],
        [
            "cpu_sub",
            "SUBSYS",
            "u_cpu_sub",
            "",
            "handoffs/cpu_sub_handoff.yaml",
            "MANIFEST",
            "",
            "rtl",
            "",
        ],
        [
            "npu_sub",
            "SUBSYS",
            "u_npu_sub",
            "",
            "handoffs/npu_sub_handoff.yaml",
            "MANIFEST",
            "",
            "rtl",
            "",
        ],
        ["ddr_phy", "HARD_MACRO", "u_ddr_phy", "", "", "", "", "", "DDR PHY macro"],
        [
            "eth_mac",
            "RAW_IP",
            "u_peri_sub/u_eth_mac",
            "",
            "ip_sdc/eth_mac.sdc",
            "DIRECT",
            "",
            "",
            "",
        ],
    ]
    for r_idx, row in enumerate(inst_rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws2.cell(r_idx, c_idx, val)

    # 3_Macro_Clocks
    ws3 = wb["3_Macro_Clocks"]
    mc_rows = [
        [
            "ddr_dfi_clk",
            "ddr_phy",
            "PIN",
            "dfi_clk_out",
            4.0,
            50.0,
            "dom_ddr_dfi",
            "ALL",
            "ALL",
            "DDR PHY DFI clock",
        ],
        *(extra_macro_clocks or []),
    ]
    for r_idx, row in enumerate(mc_rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws3.cell(r_idx, c_idx, val)

    # 4_Links
    ws4 = wb["4_Links"]
    link_rows = [
        [
            "LNK_EXT_HW_VEC",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_req_ext_phy_vec",
            "clk_axi_fab" if same_domain_ext_hw else "ddr_dfi_clk",
            "dave",
            "External DDR PHY vector hw_req",
        ],
        [
            "LNK_NPU_TO_TOP_FB",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_req_npu_to_top",
            "ASYNC",
            "dave",
            "Fallback when npu_sub is ETM",
        ],
        *(extra_links or []),
    ]
    for r_idx, row in enumerate(link_rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws4.cell(r_idx, c_idx, val)

    # 5_IO_Timing (CHIP_TOP PAD_INTERFACES)
    ws5 = wb["5_IO_Timing"]
    io_rows = [
        [
            "IF_SPI0_MISO",
            "SPI0_MISO",
            "IN",
            "ALL",
            "SYS_SYNC",
            "peri_clk_spi0",
            "TRUE",
            2.5,
            0.5,
            "SPI0_SCLK",
            "",
            "",
            "SPI0 source-sync",
        ],
        [
            "IF_GPIO0",
            "GPIO0",
            "INOUT",
            "ALL",
            "ASYNC",
            "",
            "FALSE",
            None,
            None,
            "",
            "",
            "",
            "Async GPIO",
        ],
    ]
    for r_idx, row in enumerate(io_rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws5.cell(r_idx, c_idx, val)

    # 6_CDC
    ws6 = wb["6_CDC"]
    cdc_rows = [
        [
            "CDC_GLOBAL_2FF",
            "GLOBAL",
            "ALL",
            "INTERNAL",
            "ANY",
            "ANY",
            "*SYNC2FF*",
            "",
            2,
            0.8,
            None,
            "dave",
            "Global 2-FF sync cells",
        ],
        [
            "CDC_AXI_FIFO",
            "BRIDGE",
            "ALL",
            "INTERFACE",
            "clk_axi_fab",
            "ddr_dfi_clk",
            "std_async_fifo",
            "u_ddr_ctrl/u_afifo",
            2,
            0.8,
            None,
            "dave",
            "AXI to DDR async FIFO",
        ],
        *(extra_cdc or []),
    ]
    for r_idx, row in enumerate(cdc_rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws6.cell(r_idx, c_idx, val)

    # 7_Exceptions
    ws7 = wb["7_Exceptions"]
    ex_rows = [
        [
            "EX_TOP_CSR",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_top_csr/static_cfg*",
            "",
            "",
            "",
            "dave",
            "Top static CSR",
        ],
        *(extra_exceptions or []),
    ]
    for r_idx, row in enumerate(ex_rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws7.cell(r_idx, c_idx, val)

    wb.save(spec_path)
    return spec_path
