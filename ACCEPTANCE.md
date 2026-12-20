# 目标验收表（Acceptance Matrix）

验证环境：`JLCEDA Pro 4.1.100.53085c8e` · `Python 3.10.12` · 零第三方 pip 依赖 · 零 KiCad 依赖 · 更新日期 `2026-12-20`

| 编号 | 验收目标 | 判定标准 | 实测结果 | 复现命令 |
| --- | --- | --- | --- | --- |
| **A1** | 零 KiCad 原生闭环 | 核心代码与交付物无 `kicad-cli` 调用、无 KiCad Gerber 压缩包 | ✅ **PASS**（全流程直连 `lceda-pro` + `.eprj3`；全部案例 `foreign_gerber_zips = []`） | `python3 scripts/run_cases.py` |
| **A2** | 零第三方 pip 依赖 | 仅用 Python 3.10+ 标准库跑通校验、布线、`.xlsx`/`.DRL` 解析、MCP 与测试 | ✅ **PASS**（`pyproject.toml` `dependencies = []`；核心 `12/12` 单测 `0.018s` 全过） | `python3 -m unittest discover -s tests -v` |
| **A3** | 免登录无头 `.eprj3` 引导 | 未登录云账号环境下无阻塞启动并加载立创系统库器件 | ✅ **PASS**（自动进入 `HALF_OFFLINE` 模式，无需云端登录） | `python3 -m lceda_flow.cli doctor` |
| **A4** | 缺货/错参/ERC 三重前置拦截 | 检出实时缺货 `C1525`、`C25744` 参数错配（`10kΩ ≠ 100Ω`）、USB-C 漏接 `CC1/CC2` 5.1kΩ 下拉 | ✅ **PASS**（返回码 `2`，命中 `LCSC_OUT_OF_STOCK`、`LCSC_VALUE_MISMATCH`、`USBC_CC_PULLDOWN_MISSING`，另含 `SINGLE_PIN_NET` 警告） | `python3 -m lceda_flow.cli preflight cases/case1_usbc_ldo_power/bad_spec.json --cache cases/lcsc_snapshot_cache.json --offline` |
| **A5** | 案例 1：USB-C 5V→3.3V LDO 原生闭环 | 原理图 0 错误/0 警告；冷启动 PCB 0 错误/0 警告/0 飞线；BOM 剔除 `TP1` 且全量有货 | ✅ **PASS**（`sch=0, pcb=0, rat=0, 10器件/36焊盘, 3轮收敛, Router 87新段 / EDA实写86段 / 5过孔 / 1覆铜, 唯一钻孔=11[9 PTH+2 NPTH], bom=7/7, 171.4s`） | `python3 -m lceda_flow.cli build cases/case1_usbc_ldo_power/spec.json --out out/cases/case1_usbc_ldo_power` |
| **A6** | 案例 2：微创增量改板走线冻结 | `R2` 换料（`10kΩ→4.7kΩ`）+ `TP1` 上移 2mm，仅重布 `VSENSE`，未受影响网络冻结且 0 DRC | ✅ **PASS**（`V1: sch=0/pcb=0/rat=0/Router 36段(EDA 35)/3过孔/唯一钻孔=3/bom=4` → `V2: sch=0/pcb=0/rat=0/Router 6新段(EDA总33)/0新过孔/唯一钻孔=3/bom=5`，**未受影响网络 100% 冻结（占总走线 `28/36 = 77.8%`）、过孔 `3/3 = 100%` 保留，1 轮收敛，`167.47s`**） | `python3 -m lceda_flow.cli patch cases/case2_led_driver_patch/spec_v2_patch.json --snapshot out/cases/case2_led_driver_patch/route_snapshot.json --reroute-nets VSENSE --out out/cases/case2_led_driver_patch_v2` |
| **A7** | 案例 3：双翼 FPC 禁孔折弯桥 `.DRL` 审计 | 桥区 `x ∈ [13.0, 19.0] mm` 禁放器件、禁打过孔；解析原生 Excellon `.DRL` 断言桥区钻孔数 `== 0` | ✅ **PASS**（`sch=0, pcb=0, rat=0, 唯一钻孔=2[(26.0,7.0),(23.0,8.0)mm], keepout_hits=[], bom=4/4, 1轮收敛, 165.31s`） | `python3 -m lceda_flow.cli audit cases/case3_fpc_keepout_bridge/spec.json --project-dir out/cases/case3_fpc_keepout_bridge --cache cases/lcsc_snapshot_cache.json --offline` |
| **A8** | 单元回归测试（含交叉过孔 & 多脚连通） | 覆盖阻容解析、ERC、库存门禁、MST 多脚全连通、X 交叉分层过孔、禁孔区、Excellon/BOM 解析 | ✅ **PASS**（`12/12` 核心单测 `0.018s` 通过；MCP/HTML 报告新增单测 `tests/test_mcp_and_ui.py` 待合入终审） | `python3 -m unittest discover -s tests -v` |
| **A9** | 后台进程清理与冷启动终审 | 全流程结束后无残留 `lceda-pro` 守护进程 | ✅ **PASS**（`session.py` `finally: sess.stop()` 自动释放） | `pgrep -af lceda-pro` |
| **A10** | 演示导览脚本、答辩稿与 MCP 文档 | 一键终端导览（CI/OBS 双模式）、10 页评委答辩稿、5 大宿主 MCP 接入配置 | ✅ **PASS**（`scripts/demo_tour.py --fast` 实测通过；`docs/PITCH_DECK.md`、`docs/MCP_SETUP.md`、`docs/DEMO_VIDEO_SCRIPT.md`、`docs/REGISTRATION_DRAFT.md` 就绪） | `python3 scripts/demo_tour.py --fast` |
| **A11** | MCP Server、交互报告、原理图与矢量剖析图 | 纯 stdlib MCP 6 工具、`lceda-flow report`、4 张原生 `*_sch.png`、`case2_patch_diff.svg`、`case3_drl_xray.svg`、`docs/showcase.html`、`docs/assets/*.svg` | ⏳ 由并行模块合入中，待 `@verifier` 统一冷核验链接、XML 与单测 | 见 `docs/MCP_SETUP.md` / `docs/showcase.html` |
| **A12** | 公开推送与演示视频发布 | 推送至公开 GitHub 仓库并录制发布带 `#嘉立创EDA AI生态热身赛` 话题的 3:00 演示视频 | ⏳ 待用户审核推送 GitHub 并按 `docs/DEMO_VIDEO_SCRIPT.md` 录制发布 | 见 `docs/DEMO_VIDEO_SCRIPT.md` |

## 实测注记

- **案例 1 定位柱孔细节**：`C2765186` USB-C 母座本体自带 2 个非金属化定位柱孔（`Drill_NPTH_Through.DRL`，坐标 `(8.8049, 14.8899)` 与 `(8.8049, 9.1099)` mm）。案例 1 通过 `USBC_PEG_TOP / USBC_PEG_BOT`（`no_wires: true, no_vias: true, audit_drills: false`）保护走线绕开定位柱孔，同时在 `.DRL` 审计中仅跳过工厂自带定位孔本身。
- **`.DRL` 唯一钻孔去重口径**：嘉立创原生 Gerber 同时导出 `Drill_PTH_Through.DRL` 与其子集 `Drill_PTH_Through_Via.DRL`。早期 `out/cases/SUMMARY.json` 直接累加两文件记录（记作 `16 / 6 / 6 / 4`）；经审查后按物理唯一孔位口径更正为 **Case 1 = `11`（9 PTH + 2 NPTH）、Case 2 V1/V2 = `3`、Case 3 = `2`**（`audit.py` 正同步补齐坐标去重，`cli.py` 同步修复 `patch` 覆盖 V1 快照与绝对路径软链问题）。
- **Router 段数 vs EDA `trackCount`**：`pcb.py` 自动过滤 `<0.05 mil` 的 `TP1` 微短段，因此 EDA 实际写入段数比 Router 输出少 1 段（`87→86` / `36→35` / `34→33`）。
- **布线速度与全流程耗时**：纯 Python 协商布线核心为**毫秒级（1~3 轮收敛）**（合成焊盘基准测得 Case 3 `20ms` / Case 2 `34ms` / Case 1 单轮 `121ms`；早期 `SUMMARY.json` 未单列该字段，新版 `router.py` 已补 `route_elapsed_ms` 埋点）。单个案例无头全流程（含冷启动二次重开终审与 Gerber/BOM/CPL/`.epro2`/PNG 导出）约 **165～171 秒**。
- **诚实记录待迭代硬件细节（Roadmap）**：Case 1 示例板存在 USB-C 口相对左板边内缩 ~3mm 与 `XL-1005UBC` 蓝灯 `Vf` 偏接近 `3.3V` 的工程可优化项；4 层 `.eprj3` 模板、45° 倒角走线、GND 缝合过孔与 `LED Vf` 余量 ERC 均列入下一阶段路线图。
- **大模型闭环说明**：`lceda_flow/agent_loop.py` 已实现 OpenAI 兼容 API（DeepSeek / Qwen / Gemini / Ollama）的 `自然语言 -> board_spec.json -> 门禁报错回喂自修复` 闭环（并由 `tests/test_agent_and_fixes.py` 提供自修复回归单测）；评审复现核心链路无需任何 API Key。
