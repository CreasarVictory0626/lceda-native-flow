# 目标验收表（Acceptance Matrix）

验证环境：`JLCEDA Pro 4.1.100.53085c8e` · `Python 3.10.12` · 零第三方 pip 依赖 · 零 KiCad 依赖 · 验收日期 `2026-12-20`

| 编号 | 验收目标 | 判定标准 | 实测结果 | 复现命令 |
| --- | --- | --- | --- | --- |
| **A1** | 零 KiCad 原生闭环 | 核心代码与交付物无 `kicad-cli` 调用、无 KiCad Gerber 压缩包 | ✅ **PASS**（全流程直连 `lceda-pro` + `.eprj3`；`foreign_gerber_zips = []`） | `python3 scripts/run_cases.py` |
| **A2** | 零第三方 pip 依赖 | 仅用 Python 3.10+ 标准库跑通校验、布线、`.xlsx` 解析与测试 | ✅ **PASS**（`pyproject.toml` `dependencies = []`；`12/12` 单测 `0.016s` 全过） | `python3 -m unittest discover -s tests -v` |
| **A3** | 免登录无头 `.eprj3` 引导 | 未登录云账号环境下无阻塞启动并加载立创系统库器件 | ✅ **PASS**（自动进入 `HALF_OFFLINE` 模式，成功拉取 12 个立创现货器件） | `python3 -m lceda_flow.cli doctor` |
| **A4** | 缺货/错参/ERC 三重前置拦截 | 检出实时缺货 `C1525`、`C25744` 参数错配（`10kΩ ≠ 100Ω`）、USB-C 漏接 `CC1/CC2` 5.1kΩ 下拉 | ✅ **PASS**（返回码 `2`，命中 `LCSC_OUT_OF_STOCK`、`LCSC_VALUE_MISMATCH`、`USBC_CC_PULLDOWN_MISSING`） | `python3 -m lceda_flow.cli preflight cases/case1_usbc_ldo_power/bad_spec.json --cache cases/lcsc_snapshot_cache.json` |
| **A5** | 案例 1：USB-C 5V→3.3V LDO 原生闭环 | 原理图 0 错误/0 警告；冷启动 PCB 0 错误/0 警告/0 飞线；BOM 剔除 `TP1` 且全量有货 | ✅ **PASS**（`sch=0, pcb=0, rat=0, drills=16, bom=7, 3轮收敛, 87段/5过孔`） | `python3 -m lceda_flow.cli build cases/case1_usbc_ldo_power/spec.json --out out/cases/case1_usbc_ldo_power` |
| **A6** | 案例 2：微创增量改板走线冻结 | `R2` 换料（`10kΩ→4.7kΩ`）+ `TP1` 上移 2mm，仅重布 `VSENSE`，未受影响网络保持冻结且 0 DRC | ✅ **PASS**（`V1: sch=0/pcb=0/rat=0/bom=4` → `V2: sch=0/pcb=0/rat=0/bom=5`，**冻结 `28/36 = 77.8%` 走线、保留 `3/3 = 100%` 过孔，1 轮收敛**） | `python3 -m lceda_flow.cli patch cases/case2_led_driver_patch/spec_v2_patch.json --snapshot out/cases/case2_led_driver_patch/route_snapshot.json --reroute-nets VSENSE --out out/cases/case2_led_driver_patch_v2` |
| **A7** | 案例 3：双翼 FPC 禁孔折弯桥 `.DRL` 审计 | 桥区禁放器件、禁打过孔；解析原生导出 Excellon `.DRL` 断言桥区钻孔数 `== 0` | ✅ **PASS**（`sch=0, pcb=0, rat=0, drills=4, keepout_hits=[], 1轮收敛`） | `python3 -m lceda_flow.cli build cases/case3_fpc_keepout_bridge/spec.json --out out/cases/case3_fpc_keepout_bridge` |
| **A8** | 单元回归测试（含强制交叉过孔 & 多脚连通） | 覆盖阻容解析、ERC、库存门禁、MST 多脚全连通、X 交叉分层过孔、禁孔区、Excellon/BOM 解析 | ✅ **PASS**（`12/12` 通过） | `python3 -m unittest discover -s tests -v` |
| **A9** | 后台进程清理与冷启动终审 | 全流程结束后无残留 `lceda-pro` 守护进程 | ✅ **PASS**（`session.py` `finally: sess.stop()` 自动释放） | `pgrep -af lceda-pro` |
| **A10** | 演示视频与开源文档 | 中文 `README.md`、验收表、架构图、报名文案草稿、分镜脚本与带 `#嘉立创EDA AI生态热身赛` 话题的演示视频 | ⏳ 文档与渲染图已就绪，待用户审核推送 GitHub 并录制上传演示视频 | 见 `docs/DEMO_VIDEO_SCRIPT.md` |

## 实测注记

- **案例 1 定位柱孔细节**：`C2765186` USB-C 母座本体自带 2 个非金属化定位柱孔（`e3e40`/`e3e41`）。案例 1 通过 `USBC_PEG_TOP / USBC_PEG_BOT`（`no_wires: true, no_vias: true, audit_drills: false`）保护走线完全绕开定位柱孔，同时在 `.DRL` 审计中仅跳过工厂自带定位孔本身，避免误报。
- **纯无头 `lceda-pro` 耗时**：单个案例全流程（含冷启动二次重开终审与 Gerber/BOM/CPL/`.epro2`/PNG 导出）约 **165～171 秒**，其中纯 Python 协商布线核心耗时 **< 0.2 秒**。
- **大模型闭环说明**：`lceda_flow/agent_loop.py` 已实现 OpenAI 兼容 API（DeepSeek / Qwen / Gemini / Ollama）的 `自然语言 -> board_spec.json -> 门禁报错回喂自修复` 闭环；因本地未配置公开 API Key，评审复现核心流程时无需任何 Key 即可完整跑通 A1～A9。
