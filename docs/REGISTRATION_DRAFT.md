# 报名立项表文案草稿（可直接复制粘贴至官网报名表单）

官网入口：[嘉立创EDA「AI驱动硬件开发—工具生态热身赛」](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)

> 参赛提示：个人参赛，每人限报 1 个项目、限选 1 个赛道；提交前请核对 GitHub 公开仓库地址与个人真实信息。

---

## 1. 项目名称
**lceda-native-flow：100% 嘉立创原生 `.eprj3` 闭环 AI 画板工作流（MCP + Skill + 交互工作台）**

## 2. 参赛赛道
**AI Agent 赛道**（纯标准库 MCP Server + 跨宿主 Agent Skill + OpenAI 兼容大模型自修复闭环 + 确定性 `lceda-pro` CLI 执行引擎）

## 3. 场景与痛点
当前用大模型辅助画板普遍存在三大工程痛点：
1. **依赖外部 EDA 中转**：不少方案先用 KiCad/第三方脚本生成图元，再粗暴导入嘉立创，导致跨库封装偏移、丢失立创真实 C 编号与 3D 模型、难以直通一键打样与 SMT。
2. **盲写参数与缺货翻车**：大模型凭记忆输出 C 编号与阻容参数，常出现 `10kΩ` 误标 `100Ω`、选中 `stockNumber = 0` 的缺货料、漏接 USB-C `CC1/CC2` 5.1kΩ 下拉电阻等低级硬伤。
3. **写完即止，缺少确定性闭环与增量改板**：忽视无头启动阻塞、原理图警告堆积、小改料触发全盘推倒重布、FPC 折弯禁孔区误打孔，以及缺少冷启动严格 DRC 清零和投板前制造文件四联检。

## 4. 核心功能与差异化亮点
- **零 KiCad 原生闭环（`board_spec.json` 唯一中性源）**：声明板框、器件（C 编号、预期阻容值、关键词、最低库存）、引脚映射、PCB 坐标、网络类、禁布/禁孔区与 ERC 规则，直连 `lceda-pro` CLI 与文件夹型 `.eprj3`，`foreign_gerber_zips = []`。
- **前置三重门禁（`preflight`）**：并发调用立创商城 `wmsc.lcsc.com` 核验实时 `stockNumber` 与 `MOQ`，交叉比对阻容值与型号关键词，并内置确定性 ERC 检查（如 USB-C `CC1/CC2` 5.1kΩ 下拉、器件禁放区拦截）。
- **无账号免登录 `.eprj3` 引导 + 无阻塞会话管理**：纯 Python 生成合规空白 `.eprj3` 目录，`lceda-pro open --headless true --path` 自动进入 `HALF_OFFLINE` 模式并拉取立创系统库器件；构建结束强制 `stop()` 再二次冷启动重开终审，杜绝“内存态假绿”。
- **零警告原生原理图 + 真实 `.efoo` 焊盘协商布线与微创增量改板**：保留原生 `name` 属性、10 栅格对齐、空脚显式 `noConnected: true`；保存后重读真实旋转后 `.efoo` 焊盘包络，由纯 Python 多层 A*/PathFinder（多源 Steiner + 正交直出逃逸校验）完成布线与**冻结快照增量重布（`patch`）**。
- **冷启动严格 DRC 清零 + 制造包四联检（`audit`）**：原生导出 `Gerber_LCEDA_*.zip`、`BOM_LCEDA_*.xlsx`、`CPL_LCEDA_*.xlsx`、`.epro2` 及**真实原理图/PCB 画布直出渲染图**，并用纯 stdlib 解析 Excellon `.DRL`（断言禁孔区钻孔数 `== 0`）与 `.xlsx` BOM（剔除 `TP*` 测试点且全量有货）。
- **MCP Server + Skill + 独立 Agent 三件套**：内置**纯标准库 MCP `stdio` 服务**（暴露 `lceda_doctor` / `lceda_list_cases` / `lceda_preflight` / `lceda_audit` / `lceda_build` / `lceda_patch` 六个工具，一键接入 Claude Code / Cursor / Codex / Antigravity / OpenCode），同时提供标准 `SKILL.md` 与 OpenAI 兼容自修复闭环 `agent_loop.py`。
- **交互式离线 HTML 工作台 & 验收报告**：提供零外部 CDN 的单文件 `docs/showcase.html`（含 `bad_spec.json` 三重拦截模拟器、V1/V2 走线冻结滑块对比、Case 3 `.DRL` X-Ray 透视图及全套原理图/PCB 真机画廊）与 `lceda-flow report` 验收报告生成器。

## 5. EDA 接入方案
- 客户端：`lceda-pro` CLI（实测 **`JLCEDA Pro 4.1.100.53085c8e`**，兼容 v4.1.70+）
- 工程格式：100% 原生文件夹化 **`.eprj3`** + 官方 `.epro2` 导出
- 关键调用：`open --headless true --path <.eprj3>`、`invoke --ext-uuid eda --code-file`、`eda.lib_Device.getByLcscIds(..., true)`、`eda.sch_Primitive*`、`eda.sch_Drc.check`、`eda.pcb_Document.importChanges(undefined, true)`、`eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId`、`eda.pcb_PrimitiveRegion`、`eda.pcb_PrimitivePour`（含 `rebuildCopperRegion`）、`eda.pcb_Drc.check`、`eda.pcb_ManufactureData.getGerberFile / getBomFile / getPickAndPlaceFile`。

## 6. 实测验证结果（5/5 PASS，零 API Key 可复现）
- 开源协议：MIT，Python 3.10+ **零第三方 pip 依赖**（`pyproject.toml`: `dependencies = []`）。
- **3 个可运行真机案例（含反面拦截与增量改板）**：
  1. `case1_bad_intercept` & `case1_usbc_ldo_power`：反面 `bad_spec.json` 退出码 `2` 拦截 `C1525` 缺货、`C25744` `10kΩ≠100Ω` 与漏接 CC 下拉；修复版全流程冷启动 `sch=0 / pcb=0 / rat=0`，10 器件 / 36 焊盘 / Router 87 新段（EDA 实写 86 段） / 5 过孔 / 唯一钻孔 `11`（9 PTH + 2 NPTH） / 1 覆铜，BOM `7/7`（剔除 `TP1`）。
  2. `case2_v1_base` & `case2_v2_patch`：首版构建后将 `R2` 从 `10kΩ (C25744)` 换为 `4.7kΩ (C25900)` 并上移 `TP1` 2mm，仅重布 `VSENSE`，实测**未受影响网络走线 100% 冻结（占总走线 `28/36 = 77.8%`）与过孔 `3/3 = 100%` 保留，1 轮收敛**，唯一钻孔 `3`，冷启动 `sch=0 / pcb=0 / rat=0`，BOM `5/5` 全量有货。
  3. `case3_fpc_keepout_bridge`：双翼 FPC 折弯桥 `13..19mm` 禁器件禁过孔，导出后纯 stdlib 解析官方 `.DRL` 确认 **2 颗唯一物理过孔**全在安全翼区、**桥区钻孔数 `== 0`**，冷启动 `sch=0 / pcb=0 / rat=0`。
- 配套交付：中文 `README.md`、量化验收表 `ACCEPTANCE.md`、10 页答辩稿 `docs/PITCH_DECK.md`、5 宿主配置 `docs/MCP_SETUP.md`、终端演练脚本 `scripts/demo_tour.py`、GitHub Actions CI（`.github/workflows/ci.yml`）、离线交互工作台 `docs/showcase.html`、真机原理图+PCB 渲染图与数据驱动矢量剖析图、以及带 `#嘉立创EDA AI生态热身赛` 话题的 3:00 演示视频。

## 7. GitHub 公开仓库地址
https://github.com/CreasarVictory0626/lceda-native-flow（Public，已含 14+ 条连续 Commit 与绿色 GitHub Actions CI）
