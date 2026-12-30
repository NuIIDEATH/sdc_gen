"""Full real-SoC E2E simulation combining live soc_crg v2.2.2 + pinmux_gen v1.4.0 + soc_sdc v2.0."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import openpyxl
import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import BuildResult
from soc_sdc.raw_importer import import_raw_sdc


def _set_kv(ws: Any, updates: dict[str, Any]) -> None:
    for r in range(2, ws.max_row + 1):
        k = ws.cell(r, 1).value
        if isinstance(k, str) and k in updates:
            ws.cell(r, 2, updates[k])


def _set_modes(ws: Any, rows: list[list[Any]]) -> None:
    mm_hdr = None
    for r in range(2, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if isinstance(v, str) and v.startswith("# SECTION: MODE_MATRIX"):
            mm_hdr = r + 1
            break
    assert mm_hdr is not None
    for idx, row in enumerate(rows, 1):
        for c_idx, val in enumerate(row, 1):
            ws.cell(mm_hdr + idx, c_idx, val)


def build_real_soc_simulation(
    sim_root: Path, upstream_root: Path
) -> dict[str, BuildResult]:
    """Build 4 real SUBSYS handoffs and full CHIP_TOP against live soc_crg & pinmux_gen artifacts."""
    sim_root = Path(sim_root).resolve()
    upstream_root = Path(upstream_root).resolve()
    crg_mf = (
        upstream_root
        / "crg_out"
        / "soc_overview"
        / "sdc"
        / "soc_full_sdc_manifest.yaml"
    )
    pmx_mf = upstream_root / "pinmux_out" / "manifest" / "pinmux_manifest.yaml"
    assert crg_mf.is_file(), f"Missing live CRG manifest: {crg_mf}"
    assert pmx_mf.is_file(), f"Missing live Pinmux manifest: {pmx_mf}"

    # ------------------------------------------------------------------
    # 1. SUBSYS: core0 (leaf inside cpu_sub/u_cluster0/u_core0)
    # ------------------------------------------------------------------
    c0_dir = sim_root / "subsys" / "core0"
    c0_dir.mkdir(parents=True, exist_ok=True)
    (c0_dir / "core_ip.sdc").write_text(
        'set_false_path -from [get_cells -quiet "${CORE_HIER}/u_fuse_lat/lat_reg*"]\n',
        encoding="utf-8",
    )
    c0_xlsx = c0_dir / "core0_sdc.xlsx"
    write_template_excel(c0_xlsx, scope="SUBSYS")
    wb = openpyxl.load_workbook(c0_xlsx)
    _set_kv(wb["1_Overview"], {"chip_name": "core0", "top_module": "cpu_core0_top"})
    wb["2_Instances"].append(
        [
            "core_fuse",
            "RAW_IP",
            "u_core_fuse",
            "",
            "core_ip.sdc",
            "HIER_VAR",
            "CORE_HIER",
            "",
            "",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_C0_CLKEN",
            "CLKEN",
            "ALL",
            "INTERNAL",
            "top_crg_wrap",
            "cpu_cluster0__aclken_cpu_dbg",
            "u_dbg_apb/*",
            "alice",
            "Core0 debug APB multicycle",
        ]
    )
    wb["5_IO_Timing"].append(
        [
            "BB_C0_IN",
            "IN",
            "ALL_OTHER",
            "vclk_core0",
            "TRUE",
            "60%",
            "0.0",
            "",
            "",
            "ALL",
            "Core0 input budget",
        ]
    )
    wb["5_IO_Timing"].append(
        [
            "BB_C0_OUT",
            "OUT",
            "ALL_OTHER",
            "vclk_core0",
            "TRUE",
            "",
            "",
            "50%",
            "0.1",
            "ALL",
            "Core0 output budget",
        ]
    )
    wb["7_Exceptions"].append(
        [
            "EX_CORE0_CSR",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_core0_csr/static_cfg*",
            "",
            "",
            "",
            "alice",
            "Core0 static CSR",
        ]
    )
    wb.save(c0_xlsx)
    res_c0 = build_project(parse_excel(c0_xlsx), c0_dir / "out", strict=True)

    # ------------------------------------------------------------------
    # 2. SUBSYS: cpu_sub (mounts core0 handoff -> 2-level nested handoff)
    # ------------------------------------------------------------------
    cpu_dir = sim_root / "subsys" / "cpu_sub"
    cpu_dir.mkdir(parents=True, exist_ok=True)
    cpu_xlsx = cpu_dir / "cpu_sub_sdc.xlsx"
    write_template_excel(cpu_xlsx, scope="SUBSYS")
    wb = openpyxl.load_workbook(cpu_xlsx)
    _set_kv(wb["1_Overview"], {"chip_name": "cpu_sub", "top_module": "cpu_sub_top"})
    wb["2_Instances"].append(
        [
            "core0",
            "SUBSYS",
            "u_cluster0/u_core0",
            "",
            str(res_c0.handoff_path),
            "MANIFEST",
            "",
            "rtl",
            "Leaf core0",
        ]
    )
    wb["2_Instances"].append(
        ["l3_pll", "HARD_MACRO", "u_l3_pll", "", "", "", "", "", "L3 BIST PLL macro"]
    )
    wb["3_Macro_Clocks"].append(
        [
            "clk_l3_bist",
            "l3_pll",
            "PIN",
            "clk_bist_out",
            4.0,
            50.0,
            "dom_l3_bist",
            "ALL",
            "ALL",
            "Internal L3 BIST clock",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_C1_CLKEN",
            "CLKEN",
            "ALL",
            "INTERNAL",
            "top_crg_wrap",
            "cpu_cluster1__aclken_cpu_dbg",
            "u_cluster1/u_dbg_apb/*",
            "bob",
            "Cluster1 debug APB",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_C0_ACE_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "cpu_cluster0__hw_clk_req_clk_cpu_ace",
            "clk_axi_fab",
            "bob",
            "Cluster0 ACE vector hw_req",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_C1_ACE_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "cpu_cluster1__hw_clk_req_clk_cpu_ace",
            "clk_axi_fab",
            "bob",
            "Cluster1 ACE vector hw_req",
        ]
    )
    wb["5_IO_Timing"].append(
        [
            "BB_CPU_IN",
            "IN",
            "ALL_OTHER",
            "vclk_cpu_if",
            "TRUE",
            "55%",
            "0.0",
            "",
            "",
            "ALL",
            "CPU shell boundary",
        ]
    )
    wb["7_Exceptions"].append(
        [
            "EX_CPU_SHELL_IF",
            "FP",
            "ALL",
            "ALL",
            "INTERFACE",
            "cell:u_cpu_shell/mode_cfg*",
            "",
            "",
            "",
            "bob",
            "CPU shell interface waiver",
        ]
    )
    wb.save(cpu_xlsx)
    res_cpu = build_project(parse_excel(cpu_xlsx), cpu_dir / "out", strict=True)

    # ------------------------------------------------------------------
    # 3. SUBSYS: npu_sub
    # ------------------------------------------------------------------
    npu_dir = sim_root / "subsys" / "npu_sub"
    npu_dir.mkdir(parents=True, exist_ok=True)
    npu_xlsx = npu_dir / "npu_sub_sdc.xlsx"
    write_template_excel(npu_xlsx, scope="SUBSYS")
    wb = openpyxl.load_workbook(npu_xlsx)
    _set_kv(wb["1_Overview"], {"chip_name": "npu_sub", "top_module": "npu_sub_top"})
    wb["4_Links"].append(
        [
            "LNK_NPU_DMA_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_clk_req_clk_npu_dma",
            "clk_axi_fab",
            "carol",
            "NPU DMA scalar hw_req",
        ]
    )
    wb["6_CDC"].append(
        [
            "CDC_NPU_AXI_BR",
            "BRIDGE",
            "ALL",
            "INTERFACE",
            "clk_axi_fab",
            "npu_clk_npu_bus",
            "axi_async_bridge",
            "u_npu_axi_br",
            2,
            0.8,
            None,
            "carol",
            "NPU AXI4 async bridge",
        ]
    )
    wb["7_Exceptions"].append(
        [
            "EX_NPU_MAC_CSR",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_npu_mac/static_cfg*",
            "",
            "",
            "",
            "carol",
            "NPU static MAC cfg",
        ]
    )
    wb.save(npu_xlsx)
    res_npu = build_project(parse_excel(npu_xlsx), npu_dir / "out", strict=True)

    # ------------------------------------------------------------------
    # 4. SUBSYS: peri_sub (includes offline import-raw-sdc workflow!)
    # ------------------------------------------------------------------
    peri_dir = sim_root / "subsys" / "peri_sub"
    peri_dir.mkdir(parents=True, exist_ok=True)
    vendor_raw = peri_dir / "vendor_gmac_raw.sdc"
    vendor_raw.write_text(
        "# Legacy vendor GMAC constraints\n"
        "set_false_path -from [get_pins u_gmac_csr/cfg_q[0]] -to [get_cells u_gmac_tx/sync_reg*]\n"
        "set_input_delay 1.0 -clock gmac_clk [get_ports rx_d]\n",
        encoding="utf-8",
    )
    imported_p = peri_dir / "gmac_hier_imported.sdc"
    imported_txt, fixmes = import_raw_sdc(
        vendor_raw, "u_peri_sub/u_gmac", out_path=imported_p
    )
    assert fixmes == 1
    # Simulate manual signoff review: remove the flagged set_input_delay + FIXME_REVIEW line
    cleaned_lines = [
        ln
        for ln in imported_txt.splitlines()
        if "# FIXME_REVIEW" not in ln and "set_input_delay" not in ln
    ]
    cleaned_p = peri_dir / "gmac_hier_clean.sdc"
    cleaned_p.write_text("\n".join(cleaned_lines) + "\n", encoding="utf-8")

    peri_xlsx = peri_dir / "peri_sub_sdc.xlsx"
    write_template_excel(peri_xlsx, scope="SUBSYS")
    wb = openpyxl.load_workbook(peri_xlsx)
    _set_kv(wb["1_Overview"], {"chip_name": "peri_sub", "top_module": "peri_sub_top"})
    wb["2_Instances"].append(
        [
            "gmac_ip",
            "RAW_IP",
            "u_gmac",
            "",
            "gmac_hier_clean.sdc",
            "DIRECT",
            "",
            "",
            "Reviewed via import-raw-sdc",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_PERI_CLKEN",
            "CLKEN",
            "ALL",
            "INTERNAL",
            "top_crg_wrap",
            "pclken_peri_apb",
            "u_apb_slaves/u_uart*; u_apb_slaves/u_i2c*",
            "dave",
            "Peri APB multicycle",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_PERI_APB_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_clk_req_pclken_peri_apb",
            "ASYNC",
            "dave",
            "External async APB wakeup",
        ]
    )
    wb["7_Exceptions"].append(
        [
            "EX_PERI_IF_01",
            "MCP",
            "ALL",
            "POST_CTS",
            "INTERFACE",
            "cell:u_peri_if/slow_src*",
            "",
            "cell:u_peri_if/slow_dst*",
            "3:2",
            "dave",
            "Peri slow IF MCP",
        ]
    )
    wb.save(peri_xlsx)
    res_peri = build_project(parse_excel(peri_xlsx), peri_dir / "out", strict=True)

    # ------------------------------------------------------------------
    # 5. CHIP_TOP: full real SoC integration (all 8 sheets + text rules + cuts)
    # ------------------------------------------------------------------
    top_dir = sim_root / "chip_top"
    top_dir.mkdir(parents=True, exist_ok=True)

    # cuts.yaml
    (top_dir / "cuts.yaml").write_text(
        yaml.safe_dump(
            {
                "cuts": {
                    "all_rtl": {"default": "rtl"},
                    "all_etm": {"default": "etm"},
                    "tapeout_mix": {
                        "default": "rtl",
                        "u_npu_sub": "etm",
                        "u_peri_sub": "ilm",
                        "u_cpu_sub": "rtl",
                        "u_cpu_sub/u_cluster0/u_core0": "etm",
                    },
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    # cdc_rules.yaml
    (top_dir / "cdc_rules.yaml").write_text(
        yaml.safe_dump(
            {
                "rules": [
                    {
                        "rule_id": "CDC_TOP_ADB400",
                        "type": "BRIDGE",
                        "mode_scope": "ALL",
                        "view_scope": "INTERFACE",
                        "src_clk": "clk_axi_fab",
                        "dst_clk": "clk_ddr_ctrl",
                        "template": "arm_adb400",
                        "target_pattern": "u_sys_noc/u_ddr_adb400",
                        "stages": 2,
                        "margin": 0.8,
                        "owner": "eve",
                        "reason": "Sys AXI to DDR ctrl ADB-400 bridge",
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    # exceptions/soc_top_waivers.sdc
    (top_dir / "exceptions").mkdir(parents=True, exist_ok=True)
    (top_dir / "exceptions" / "soc_top_waivers.sdc").write_text(
        "# @id EX_TOP_EFUSE_01\n"
        "# @mode ALL\n"
        "# @stage ALL\n"
        "# @view INTERNAL\n"
        "# @owner eve\n"
        "# @reason One-time programmed eFuse readback path\n"
        'set_false_path -from [get_cells -quiet "${_hier}u_efuse_ctrl/otp_shadow_reg*"]\n',
        encoding="utf-8",
    )

    top_xlsx = top_dir / "real_soc_top_sdc.xlsx"
    write_template_excel(top_xlsx, scope="CHIP_TOP")
    wb = openpyxl.load_workbook(top_xlsx)
    _set_kv(
        wb["1_Overview"],
        {
            "chip_name": "real_soc",
            "scope": "CHIP_TOP",
            "top_module": "real_soc_top",
            "cdc_default_max_delay": 20.0,
            "cdc_sync_margin": 0.8,
            "cuts_file": "cuts.yaml",
            "dft_no_scan_en": "TRUE",
            "dft_emit_basic_clks": "TRUE",
            "scan_clk_port": "dft_scan_clk",
            "scan_clk_period_ns": 20.0,
            "atspeed_use_func_clks": "TRUE",
            "strip_internal_anchors": "TRUE",
        },
    )
    _set_modes(
        wb["1_Overview"],
        [
            ["LP", "LP", "func_qspi_boot", "TRUE", "Low-power mode"],
            ["MID", "MID", "func_qspi_boot", "TRUE", "Mid performance mode"],
            ["NOM", "NOM", "func_qspi_boot", "TRUE", "Nominal mode"],
            ["TURBO", "TURBO", "func_qspi_boot", "TRUE", "Turbo signoff mode"],
        ],
    )

    # 2_Instances
    for row in [
        [
            "top_crg_wrap",
            "CRG",
            "",
            "",
            str(crg_mf),
            "MANIFEST",
            "",
            "",
            "Live soc_crg v2.2.2 (5 CRGs)",
        ],
        [
            "pinmux",
            "PINMUX",
            "u_pinmux",
            "",
            str(pmx_mf),
            "MANIFEST",
            "",
            "",
            "Live pinmux_gen v1.4.0 ASIC",
        ],
        [
            "cpu_sub",
            "SUBSYS",
            "u_cpu_sub",
            "",
            str(res_cpu.handoff_path),
            "MANIFEST",
            "",
            "rtl",
            "Nested CPU subsys",
        ],
        [
            "npu_sub",
            "SUBSYS",
            "u_npu_sub",
            "",
            str(res_npu.handoff_path),
            "MANIFEST",
            "",
            "rtl",
            "NPU subsys",
        ],
        [
            "peri_sub",
            "SUBSYS",
            "u_peri_sub",
            "",
            str(res_peri.handoff_path),
            "MANIFEST",
            "",
            "rtl",
            "Peri subsys",
        ],
        [
            "ddr_phy",
            "HARD_MACRO",
            "u_ddr_phy",
            "",
            "",
            "",
            "",
            "",
            "LPDDR5 PHY hard macro",
        ],
        [
            "ext_dft",
            "EXT_DFT_SDC",
            "",
            "",
            "stuckat_shift:ext_dft/tessent_shift.sdc",
            "",
            "",
            "",
            "External Tessent shift SDC",
        ],
    ]:
        wb["2_Instances"].append(row)

    # 3_Macro_Clocks
    for row in [
        [
            "ddr_dfi_clk",
            "ddr_phy",
            "PIN",
            "dfi_clk_out",
            4.0,
            50.0,
            "dom_ddr_dfi",
            "LP",
            "ALL",
            "DDR PHY LP",
        ],
        [
            "ddr_dfi_clk",
            "ddr_phy",
            "PIN",
            "dfi_clk_out",
            2.0,
            50.0,
            "dom_ddr_dfi",
            "MID,NOM",
            "ALL",
            "DDR PHY MID/NOM",
        ],
        [
            "ddr_dfi_clk",
            "ddr_phy",
            "PIN",
            "dfi_clk_out",
            1.25,
            50.0,
            "dom_ddr_dfi",
            "TURBO",
            "ALL",
            "DDR PHY TURBO",
        ],
        [
            "vclk_ext_jtag",
            "",
            "VIRTUAL",
            "",
            50.0,
            50.0,
            "dom_jtag",
            "ALL",
            "ALL",
            "External JTAG virtual clk",
        ],
    ]:
        wb["3_Macro_Clocks"].append(row)

    # 4_Links (bind top-level resolved_in_crg=false hw_req_inputs)
    for row in [
        [
            "LNK_TOP_AXI_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_clk_req_clk_axi_fab",
            "ddr_dfi_clk",
            "eve",
            "Top AXI fab vector bit_index=0",
        ],
        [
            "LNK_TOP_DMAC_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_clk_req_clk_dmac",
            "ddr_dfi_clk",
            "eve",
            "Top DMAC scalar hw_req",
        ],
        [
            "LNK_TOP_SRAM_HW",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_clk_req_clk_sram_sys",
            "ASYNC",
            "eve",
            "Top SRAM async wakeup",
        ],
    ]:
        wb["4_Links"].append(row)

    # 5_IO_Timing (real Pinmux signals: UART0_RX via in_muxes, QSPI0_CLK derived from real clk_sys_div4)
    for row in [
        [
            "IF_UART0_RX",
            "UART0_RX",
            "IN",
            "ALL",
            "ASYNC",
            "",
            "FALSE",
            None,
            None,
            "",
            "",
            "",
            "Pinmux in_muxes -> PAD_UART0_RX",
        ],
        [
            "IF_QSPI_DATA",
            "PAD_UART0_RX",
            "OUT",
            "ALL",
            "SYS_SYNC",
            "clk_sys_div4",
            "FALSE",
            2.0,
            0.2,
            "QSPI0_CLK",
            "",
            "",
            "Source-sync derived from clk_sys_div4",
        ],
        [
            "IF_SPI_TPL",
            "PAD_UART0_RX",
            "OUT",
            "ALL",
            "TEMPLATE",
            "clk_sys_div4",
            "TRUE",
            None,
            None,
            "",
            "spi_master",
            "clk_sig=QSPI0_CLK",
            "IO template test",
        ],
    ]:
        wb["5_IO_Timing"].append(row)

    # 6_CDC (GLOBAL + BRIDGE + INST + INCLUDE)
    for row in [
        [
            "CDC_GLB_2FF",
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
            "eve",
            "Global 2-FF sync",
        ],
        [
            "CDC_TOP_FIFO",
            "BRIDGE",
            "ALL",
            "INTERFACE",
            "clk_axi_fab",
            "clk_ddr_ctrl",
            "std_async_fifo",
            "u_ddr_ctrl/u_afifo",
            2,
            0.8,
            None,
            "eve",
            "DDR async FIFO",
        ],
        [
            "CDC_TOP_DMUX",
            "INST",
            "ALL",
            "INTERNAL",
            "clk_axi_fab",
            "osc_24m",
            "DMUX_DATA",
            "u_pmu_ctrl/u_dmux_data",
            2,
            0.8,
            None,
            "eve",
            "PMU DMUX bus",
        ],
        [
            "CDC_TOP_QS",
            "INST",
            "ALL",
            "INTERNAL",
            "clk_apb_sys",
            "clk_ddr_ctrl",
            "QUASI_STATIC",
            "u_ddr_ctrl/u_static_cfg",
            2,
            None,
            None,
            "eve",
            "Quasi-static DDR cfg",
        ],
        [
            "CDC_INC_YAML",
            "INCLUDE",
            "ALL",
            "INTERFACE",
            "",
            "",
            "cdc_rules.yaml",
            "",
            None,
            None,
            None,
            "eve",
            "External cdc_rules.yaml",
        ],
    ]:
        wb["6_CDC"].append(row)

    # 7_Exceptions (FP + MCP + CASE + FILE)
    for row in [
        [
            "EX_TOP_BOOT",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_boot_rom/strap_reg*",
            "",
            "",
            "",
            "eve",
            "Static boot straps",
        ],
        [
            "EX_TOP_MCP",
            "MCP",
            "ALL",
            "PRE_CTS",
            "INTERNAL",
            "clk_axi_fab",
            "",
            "cell:u_slow_bus/dst_reg*",
            "4:2",
            "eve",
            "Slow bus MCP",
        ],
        [
            "EX_TOP_CASE",
            "CASE",
            "ALL",
            "ALL",
            "INTERNAL",
            "",
            "",
            "pin:u_test_mux/en",
            "0",
            "eve",
            "Disable test mux",
        ],
        [
            "EX_TOP_FILE",
            "FILE",
            "ALL",
            "ALL",
            "INTERNAL",
            "",
            "",
            "",
            "exceptions/soc_top_waivers.sdc",
            "eve",
            "External waivers",
        ],
    ]:
        wb["7_Exceptions"].append(row)

    # 8_Clock_Groups
    for row in [
        [
            "CG_DDR_MERGE",
            "SYNC_MERGE",
            "ALL",
            "dom_pll_ddr",
            "dom_ddr_dfi",
            "Merge DDR PHY DFI into PLL DDR domain",
        ],
        [
            "CG_JTAG_EXCL",
            "PHYS_EXCL",
            "ALL",
            "clk_axi_fab",
            "vclk_ext_jtag",
            "JTAG exclusive with AXI fab",
        ],
    ]:
        wb["8_Clock_Groups"].append(row)

    wb.save(top_xlsx)

    top_out = top_dir / "out" / "real_soc_sdc"
    res_top = build_project(
        parse_excel(top_xlsx),
        top_out,
        strict=True,
        cli_cut_name="cpu_etm_adhoc",
        cli_cuts={"u_cpu_sub": "etm", "u_npu_sub": "rtl"},
    )
    return {
        "core0": res_c0,
        "cpu_sub": res_cpu,
        "npu_sub": res_npu,
        "peri_sub": res_peri,
        "chip_top": res_top,
    }


def main() -> None:
    sim_dir = Path(__file__).resolve().parent
    results = build_real_soc_simulation(sim_dir / "work", sim_dir / "upstream")
    top = results["chip_top"]
    errs = [i for i in top.lint_issues if i.severity == "ERROR"]
    warns = [i for i in top.lint_issues if i.severity == "WARN"]
    infos = [i for i in top.lint_issues if i.severity == "INFO"]
    for it in top.lint_issues:
        print(it.format_line())
    print(f"\nBuilt Real SoC: {top.manifest_path}")
    print(f"Cuts: {list(top.cuts.keys())}")
    print(f"Lint: {len(errs)} ERROR, {len(warns)} WARN, {len(infos)} INFO")
    if errs:
        sys.exit(1)


if __name__ == "__main__":
    main()
