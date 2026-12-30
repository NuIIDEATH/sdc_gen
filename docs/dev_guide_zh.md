# `soc_sdc` v2.0 开发文档

<p>
  <a href="dev_guide_en.md">English</a> · <strong>简体中文</strong> ·
  <a href="../README_zh.md">README</a> · <a href="user_guide_zh.md">用户手册</a>
</p>

本文档面向工具开发者与 EDA 流程维护者，系统阐述 `soc_sdc` v2.0 的内部架构、核心不变量、关键算法、扩展方式与测试体系。

---

## 目录

1. [设计原则与硬不变量](#1-设计原则与硬不变量)
2. [仓库结构与模块依赖](#2-仓库结构与模块依赖)
3. [数据模型与双轨解析管线](#3-数据模型与双轨解析管线)
4. [上游契约适配层（`upstream.py`）](#4-上游契约适配层upstreampy)
5. [任意深度切面引擎与 4 锚点状态机（`cut_engine.py`）](#5-任意深度切面引擎与-4-锚点状态机cut_enginepy)
6. [纯 Python 3-Bucket `ClockRelations` 求解器（`domain_solver.py`）](#6-纯-python-3-bucket-clockrelations-求解器domain_solverpy)
7. [三方言语法工厂（`dialects.py`）](#7-三方言语法工厂dialectspy)
8. [9 段静态编译器与 DFT 编排（`compiler.py`）](#8-9-段静态编译器与-dft-编排compilerpy)
9. [第三方裸 SDC 离线导入器（`raw_importer.py`）](#9-第三方裸-sdc-离线导入器raw_importerpy)
10. [语义评审 Diff 引擎（`diff_tool.py`）](#10-语义评审-diff-引擎diff_toolpy)
11. [静态 Linter、审计包与 `tclsh` 安全沙箱校验器](#11-静态-linter审计包与-tclsh-安全沙箱校验器)
12. [二次开发与扩展指南](#12-二次开发与扩展指南)
13. [开发流程与 14 组测试矩阵](#13-开发流程与-14-组测试矩阵)

---

## 1. 设计原则与硬不变量

1. **零运行时 Tcl**：产出的 `.sdc` 严禁出现 `proc `、`::SOC_`、`::CRG_`、`$_view`、`switch `、`foreach `、`current_instance`（由 `SOC-L15` 在输出后静态门禁强制校验）。
2. **字节级确定性**：所有影响输出顺序的遍历均保持确定插入序或显式排序，相同输入重复 `build` 产物字节级完全一致。
3. **上游时钟集合守恒不变量**：加载 `soc_crg` v1.2 清单时强制验证每个视图满足：
   $$\left(\bigcup_{c} \text{inst\_clocks}[c]\right) \cup \text{external\_boundary\_clocks} \cup \{s.\text{clock} \mid s \in \text{shared\_root\_clocks}\} = \bigcup_{d} \text{domains}[d]$$
   不等立即报错中止，防止切面裁剪遗漏死钟。
4. **严格的 Layer 1 → Layer 2 顺序**：全局 `set_clock_groups` 与 Layer 1 `set_max_delay` 固定在 **Section 6**；所有 Layer 2 CDC（存活 CRG 内部同步器、存活跨 CRG `hw_req`、`EXT_HW_REQ`、`GLOBAL`/`BRIDGE`/`INST` 及 `CLKEN`）严格排在 **Section 7**。
5. **商业 EDA 实机兼容铁律**：
   - Synopsys 同步器引脚过滤必须为 `pin_direction == in && is_clock_pin == false`。
   - Cadence 同步器引脚过滤必须为 `direction == in && is_clock == false`（否则 Tempus 报 `TIM-234`）。
   - 层次化子树检索必须用 `get_cells -quiet -hier -filter "full_name =~ ..."`（Vivado 为 `NAME =~ ...`），严禁 `get_cells -hier "a/b/*"`（Tempus 静默返回 0）。
   - `create_generated_clock` 带 `-master_clock` 时必须带 `-add`（避免 Genus `SDC-204` / Tempus `TCLCMD-394`）。
   - Section 8 所有含网表对象的例外必须包裹非空集合判断（避免 Tempus `TCLNL-305`）。

---

## 2. 仓库结构与模块依赖

![soc_sdc v2.0 编译流水线架构图](assets/architecture_pipeline.png)

```text
tools/soc_sdc/
├── __init__.py          # 版本号（__version__ = "2.0.0"）
├── cli.py               # 命令行入口（7 个子命令）
├── model.py             # 强类型 IR dataclass、层次路径归一化与转义工具
├── text_rules.py        # cuts.yaml / cdc_rules.yaml / exceptions/*.sdc 解析与脚手架
├── excel_io.py          # 8-Sheet openpyxl 模板生成、解析与从 IR 回写 Excel
├── yaml_io.py           # Schema v2.0 YAML 解析/序列化、load_spec()、yaml2xlsx/xlsx2yaml
├── upstream.py          # soc_crg v1.2、pinmux_gen v1.3、SubsysHandoff v2.0 读取与展平
├── cut_engine.py        # 物理层次树 DFS、4 锚点 CRG 状态机、双桶分流、SOC-L13
├── domain_solver.py     # 纯 Python 3-Bucket ClockRelations 求解器
├── dialects.py          # Synopsys / Cadence / Vivado DialectSpec 语法工厂
├── compiler.py          # 9 段功能模式编译器、5 模式 DFT 编译器、物理骨架、manifest
├── raw_importer.py      # 括号配平 Tcl 分词器 + RAW_IP 前缀注入与 FIXME 扫描
├── diff_tool.py         # 主键对齐 Spec Diff 与 Build Diff（text / md / json）
├── linter.py            # SOC-L01..SOC-L15 静态门禁引擎
├── audit.py             # signoff_audit_report.md 与 PT/Tempus 自检脚本生成
├── verifier.py          # tclsh 安全解释器沙箱校验器（含实机语法规则断言）
└── templates/
    ├── cdc/             # 5 个内置 CDC 模板（.tcl）
    └── io/              # 4 个内置 I/O 模板（.sdc）
```

### 模块无环依赖拓扑

```text
cli.py
 ├── yaml_io.py ──► excel_io.py ──► text_rules.py ──► model.py
 ├── diff_tool.py ─► yaml_io.py
 ├── raw_importer.py ───────────────────────────────► model.py
 └── compiler.py
      ├── upstream.py ──────────────────────────────► model.py
      ├── cut_engine.py ──► upstream.py
      ├── domain_solver.py
      ├── dialects.py
      ├── linter.py
      └── audit.py
```

---

## 3. 数据模型与双轨解析管线

- **`model.py`**：集中定义全部 IR dataclass（`OverviewConfig`、`ModeRow`、`InstanceSpec`、`MacroClockSpec`、`LinkSpec`、`BoundaryBudgetSpec`、`PadInterfaceSpec`、`CdcRuleSpec`、`ExceptionSpec`、`ClockGroupRuleSpec`、`SocSdcSpec` 等）与路径/转义工具（`norm_hier`、`join_hier`、`hier_prefix`、`is_within`、`escape_tcl_brackets`）。
- **Excel 与 YAML 无损同构**：
  - `excel_io.parse_excel(path, *, expand_includes=True)` 与 `yaml_io.parse_yaml_spec(path, *, expand_includes=True)` 输出完全一致的 `SocSdcSpec`。
  - `expand_includes=False`（`yaml2xlsx` / `xlsx2yaml` 默认值）完整保留 `6_CDC` 的 `INCLUDE` 行与 `7_Exceptions` 的 `FILE` 行，不擅自内联外部文件。
  - 所有数值解析严格使用 `is None` 判断，确保合法的 `0` / `0.0` 不被默认值吞掉。
- **`yaml_io.load_spec()`**：`cli.py` 与 `diff_tool.py` 统一入口，按后缀自动分派 `.yaml`/`.yml` 或 `.xlsx`/`.xlsm`。

---

## 4. 上游契约适配层（`upstream.py`）

- **`soc_crg` v1.2+**：读取 `artifacts.sdc.dialects.<dialect>.modes.<mode>.core` 与 `dft_modes.<m>`（集成态严格忽略 `standalone`）；入口执行 `_verify_crg_conservation()`；`load_and_strip_crg_sdc()` 剥离 preamble/epilogue、字面替换 `${_crg_hp}` 与 `${_crg_blk_hp}` 并断言零 `${_crg_` 残留。
- **`pinmux_gen` v1.3+**：读取 `scenario_selections`、`in_muxes`、`padring.inst_name` 与 `artifacts.sdc`；`expand_pinmux_sdc()` 剥离 preamble/epilogue 并断言零 `${_pmx_` 残留；`resolve_pinmux_signal()` 支持直填 Pad、单/广播输出与多源输入 `in_muxes` 消歧。
- **`SubsysHandoff` v2.0**：严格 Self-Only 导出；`RAW_IP` 与子 `SUBSYS` 的相对路径在生成时自动以 `handoff.yaml` 所在目录重新计算相对路径。

---

## 5. 任意深度切面引擎与 4 锚点状态机（`cut_engine.py`）

![切面裁剪流程示意图](assets/cut_pruning_flow.png)

1. **物理树 DFS（`collect_active_scope`）**：校验 `Parent_Inst`、前缀包含关系与无环（`SOC-L08`）；按 `abs_hier` > `inst_id` > `Default_Cut` > `default_view` 判定视图，收集存活规则与 `etm_partitions`。
2. **CRG 裁剪判定（`identify_pruned_crgs`）**：`join_hier(crg_container_hier, info.rel_hier)` 命中任意 `etm_partitions` 即归入 `pruned_crgs`。
3. **4 锚点状态机（`prune_and_split_crg_core_sdc`）**：
   - 维护 `inst_cid`、`in_ext_depth`（允许单块 `@crg_ext_root` 合法嵌套在 `@crg_inst` 内部）、`in_shared_clk`、`cross_hdr`、`in_l2_section` 与 `l2_brace_depth`。
   - 存活 `@crg_inst` 自动双桶分流：**Bucket A（`crg_body_lines` → Section 3）** 与 **Bucket B（`crg_l2_cdc_lines` → Section 7）**。
   - `@crg_shared_root` 严格对齐 `soc_crg` commit `2107aa8`：全部消费 CRG 被裁 → 丢弃并计入 `pruned_shared_clks`；`target_kind` 为 `port`/`macro_pin` 且有存活消费方 → 原样保留；`target_kind == "crg_pins"` 且有存活消费方 → 直接读取 `period_ns`/`duty_cycle` 重发干净字面 `create_clock`。
   - `@crg_hw_req_cross`：`dst` 被裁则丢弃；仅 `src` 被裁则丢弃并记入 `dynamically_downgraded_hw_reqs`；双活则归入 `crg_l2_cdc_lines`。
4. **ETM 反向出钟检查（`check_etm_reverse_clockout`）**：扫描 `pruned_crgs` 的非共享根出钟，若驱动存活 CRG 且 `3_Macro_Clocks` 未补齐则报 `SOC-L13 ERROR`。

---

## 6. 纯 Python 3-Bucket `ClockRelations` 求解器（`domain_solver.py`）

1. 从 CRG 当期视图剔除 `pruned_clks`（清理空域、清理少于 2 分支的互斥组、清理涉及死钟的显式异步对）。
2. 并入存活 `3_Macro_Clocks`、Section 4 虚拟时钟与 Section 5 衍生 I/O 时钟。
3. 应用 `8_Clock_Groups`（先传递合并 `SYNC_MERGE`，再注入 `ASYNC`/`PHYS_EXCL`/`LOG_EXCL`）。
4. 3-Bucket 求解确保所有非互斥异步时钟对被覆盖**且仅被覆盖一次**，绝不误切互斥分支（由 `test_13` 20 组随机图属性测试严格验证）。

---

## 7. 三方言语法工厂（`dialects.py`）

所有方言差异收口于不可变 `DialectSpec`：

| 属性 / 方法 | `synopsys` | `cadence` | `vivado` |
| :--- | :--- | :--- | :--- |
| `emit_async_clock_group` | `True` | `True` | `False` |
| `opt_max_delay` | `-ignore_clock_latency` | `-ignore_clock_latency` | `-datapath_only` |
| `emit_async_hold_fp` | `True` | `True` | `False` |
| `filter_sync_in` | `pin_direction == in && is_clock_pin == false` | `direction == in && is_clock == false` | `DIRECTION == IN && !IS_CLOCK` |
| `filter_seq` | `is_sequential == true` | `is_sequential == true` | `IS_SEQUENTIAL` |
| `full_name_attr` | `full_name` | `full_name` | `NAME` |
| `ref_attr` | `ref_name` | `ref_name` | `REF_NAME` |
| `sizeof` | `sizeof_collection` | `sizeof_collection` | `llength` |
| `cell_subtree_expr()` | `full_name =~ ...` | `full_name =~ ...` | `NAME =~ ...` |

---

## 8. 9 段静态编译器与 DFT 编排（`compiler.py`）

- **`_compile_func_mode()`**：按 Section 1–9 严格装配。
  - **单 bit `EXT_HW_REQ`（`_emit_ext_hw_req`）**：读取 `is_vector`、`bit_index`、`data_pin_suffixes`、`sync_inst_variants` 精确展开 `gen_sync_bit[<bit>]`（严禁通配 `d_async[*]`），同域/互斥自动跳过。
  - **`CLKEN`（`_emit_clken_mcp`）**：走 `dialect.cell_subtree_expr(..., seq_only=True)` 输出 4 行 MCP。
  - **Section 8 空集合保护**：对结构化 `FP`/`MCP`/`CASE` 以及单行 `RAW_SDC`/`FILE`（经 `_guard_raw_sdc_exception` 括号配平提取对象查询）统一加非空 `if` 守护。
- **`_compile_dft_mode()`**：展平 Pinmux + 裁剪后 CRG DFT Case，支持 `dft_no_scan_en` 剥离 `# @dft_scan_en`，硬断言 `case_<m>.sdc` 零时钟，独立输出 `basic_clks_<m>.sdc`。
- **`_write_physical_skeletons()`**：通过 `_wrap_innovus_mmmc_guard()` 同时兼容 Innovus Legacy（`get_interactive_constraint_modes`）与 Stylus Common UI（`get_db interactive_constraint_modes`）。

---

## 9. 第三方裸 SDC 离线导入器（`raw_importer.py`）

- `_rewrite_get_calls_balanced()` 结合引号、花括号、转义与括号深度精确匹配 `[get_pins|get_cells|get_nets ...]`。
- `_tokenize_tcl_args()` 完整支持嵌套 `[list ...]` 及 `-of_objects [get_cells ...]`，仅对相对路径加 `<hier>/` 前缀并转义总线下标。
- 扫描 13 类跨作用域危险语句并插入 `# FIXME_REVIEW`。

---

## 10. 语义评审 Diff 引擎（`diff_tool.py`）

- **`diff_specs()`**：经 `spec_to_yaml_dict()` 归一化后按主键对齐比对，输出 `FieldDelta`、`HIGH`/`MEDIUM`/`LOW` 影响分级及 `SOC-L07`/`SOC-L05` 评审提示。
- **`diff_builds()`**：解析 `manifest.yaml`，比对 Cut 元数据、DFT `load_order`、`clock_lists/` 集合差异以及各功能/DFT `.sdc` 命令级增删。
- 提供 `format_diff_text()`、`format_diff_markdown()`、`format_diff_json()` 三种格式化输出。

---

## 11. 静态 Linter、审计包与 `tclsh` 安全沙箱校验器

- **`linter.py`**：执行 `SOC-L01`–`SOC-L15`，涵盖路径段边界重叠检测（`SOC-L05`）、跨电压检测（`SOC-L09`）、`5_IO_Timing` Tcl 元字符拦截（`SOC-L03`）及产出扫描（`SOC-L15`）。
- **`audit.py`**：生成 `signoff_audit_report.md` 与兼容 PrimeTime / Tempus Stylus（`report_path_exceptions`） / Tempus Legacy（`report_exceptions -redundant`）的自检脚本（动态切换 `_soc_sync_pin_filter`）。
- **`verifier.py`**：在 `tclsh` `interp create -safe` 中执行全静态 `.sdc`、`physical/stage_*.tcl` 与自检脚本，内置未定义时钟、三方言 `get_pins -filter`、无 `-add` 的 `-master_clock` 以及带 `/` 的 `get_cells -hier` 硬拦截。

---

## 12. 二次开发与扩展指南

### 新增内置 CDC / I/O 模板
1. 将模板放入 `tools/soc_sdc/templates/cdc/`（`.tcl`）或 `tools/soc_sdc/templates/io/`（`.sdc`）。
2. 仅使用标准编译期占位符（`${INST_HIER}`、`${FULL_NAME_ATTR}`、`${FILTER_SYNC_IN}`、`${FILTER_SEQ}`、`${OPT_MAX_DELAY}`、`${SIZEOF}`、`${T_MIN}`、`${T_BUS}` 等），严禁运行时 `proc` 或全局数组。
3. 在 `tests/test_11_templates_solver_cli_roundtrip.py` 中补充覆盖三方言零占位符残留与 `tclsh` 校验。

### 新增静态 Linter 规则
1. 在 `tools/soc_sdc/linter.py` 实现 `_check_lXX_...()` 并在 `run_static_lint()` 中调用。
2. 如需 `--strict` 升级为 `ERROR`，加入 `run_static_lint()` 的 `strict` 分支。
3. 在 `tests/` 补充正反例单测。

### 新增目标方言
1. 在 `tools/soc_sdc/model.py` 的 `DIALECTS` 注册新方言名。
2. 在 `tools/soc_sdc/dialects.py` 的 `_SPECS` 添加 `DialectSpec` 配置。
3. 在 `tools/soc_sdc/verifier.py` 增加对应 `get_pins -filter` 校验逻辑。

---

## 13. 开发流程与 14 组测试矩阵

### 提交前必跑门禁

```bash
# 1. 代码风格与静态检查（零警告 / 零格式差异）
ruff check tools tests examples/build_examples.py examples/real_soc_sim/run_real_soc_sim.py
ruff format --check tools tests examples/build_examples.py examples/real_soc_sim/run_real_soc_sim.py

# 2. 全量 14 组 pytest 回归（43 项测试）
pytest -v

# 3. 真实 5-CRG + 29-Pad Pinmux 端到端仿真
python examples/real_soc_sim/run_real_soc_sim.py
```

### 自动化测试矩阵（`tests/test_01` – `test_14`）

| 测试文件 | 覆盖重点 |
| :--- | :--- |
| `test_01_e2e_crg_pinmux.py` | 5-CRG × 4-Mode + Pinmux `in_muxes` + 衍生 I/O 时钟三方言端到端 |
| `test_02_cut_engine_anchors.py` | `tapeout_mix` 嵌套裁剪、L2 严排 Section 6 之后、嵌套 `@crg_ext_root` |
| `test_03_shared_root_and_etm_clockout.py` | `shared_root_clocks` 重发与全裁丢弃、`SOC-L13` 正反例 |
| `test_04_hw_req_and_clken.py` | `HW_REQ` 同块重复、跨块动态降级、向量 `bit_index` 单 bit 展开、同域跳过 |
| `test_05_static_and_dialects.py` | 零运行时残留扫描与 Synopsys/Cadence/Vivado 三方言矩阵 |
| `test_06_dft_raw_and_linter.py` | DFT `dft_no_scan_en`、`basic_clks` 隔离、`import-raw-sdc`、`SOC-L05`/`L10`/`L14` |
| `test_07_tcl_verifier_and_audit.py` | 三方言 `tclsh` 沙箱、`stage_post_cts` 虚拟时钟隔离与网表自检脚本 |
| `test_08_subsys_text_rules_and_linter_full.py` | `SUBSYS` 构建交付、外挂文本规则、CLI `--cut` 与其余 Linter 规则 |
| `test_09_edge_cases_and_stress.py` | 集合守恒、Pinmux 边角、三层嵌套、`CLKEN`/`EXT_HW_REQ` 极端用例 |
| `test_10_dialects_verifier_and_crg_compat.py` | 真实 `soc_crg` L2 语法、`port`/`macro_pin` 共享根、商业 EDA 实机审计（P0/P1/P2 & R2）全回归 |
| `test_11_templates_solver_cli_roundtrip.py` | 9 个内置模板三方言校验、异常锚点报错、3-Bucket 求解器、真实 handoff 往返 |
| `test_12_real_soc_integration.py` | 真实 5-CRG + 29-Pad Pinmux 168 份静态 SDC 全功能集成与 `tclsh` 验证 |
| `test_13_strict_stress_and_property_tests.py` | 20 组随机图属性测试、168 份 SDC 严格时钟存在性、12-CRG/96-Clock 压测 |
| `test_14_yaml_ir_and_review_diff.py` | `xlsx ⇄ yaml` 无损往返、`--inline`、LLM 别名与 Spec/Build 评审 Diff（`text`/`md`/`json`） |
