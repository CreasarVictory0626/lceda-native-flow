<p align="center">
  <img src="docs/assets/hero_banner.svg" alt="lceda-native-flow — 100% Native JLCEDA Pro AI Closed-Loop Workflow" width="100%" />
</p>

<p align="center">
  <img alt="Native .eprj3" src="https://img.shields.io/badge/JLCEDA_Pro-100%25_Native_.eprj3-059669?style=flat-square" />
  <img alt="Zero KiCad" src="https://img.shields.io/badge/KiCad_Dependency-0_(Zero)-0f172a?style=flat-square" />
  <img alt="Zero pip deps" src="https://img.shields.io/badge/pip_Dependencies-0_(Pure_Stdlib)-0284c7?style=flat-square" />
  <img alt="Cold-start DRC" src="https://img.shields.io/badge/Cold--Start_DRC-5%2F5_PASS_(0_Err)-059669?style=flat-square" />
  <img alt="Patch Freeze" src="https://img.shields.io/badge/Patch_Freeze-77.8%25_Tracks_%7C_100%25_Vias-d97706?style=flat-square" />
  <img alt="MCP Ready" src="https://img.shields.io/badge/MCP_Server-6_Stdio_Tools-6366f1?style=flat-square" />
  <img alt="License MIT" src="https://img.shields.io/badge/License-MIT-475569?style=flat-square" />
</p>

<p align="center">
  <b>面向嘉立创EDA「AI驱动硬件开发—工具生态热身赛」（AI Agent 赛道）· <code>#嘉立创EDA AI生态热身赛</code></b><br />
  <a href="docs/showcase.html"><b>交互式工作台（离线单文件）</b></a> ·
  <a href="docs/case4_eco_3d_guide.html"><b>Case4 Eco 3D 装配图解</b></a> ·
  <a href="docs/case4_eco_bom_split.html"><b>双栏库存 BOM 页</b></a> ·
  <a href="docs/case5_planar_chidori_3d.html"><b>Case5 平面盘香 3D 演示</b></a> ·
  <a href="docs/case5_planar_chidori_bom_split.html"><b>Case5 双栏 BOM</b></a> ·
  <a href="docs/images/case5_planar_spiral_4l.svg"><b>4L 盘香 SVG</b></a> ·
  <a href="docs/PITCH_DECK.md"><b>10 页评委答辩稿</b></a> ·
  <a href="docs/MCP_SETUP.md"><b>MCP 接入指南</b></a> ·
  <a href="ACCEPTANCE.md"><b>量化验收表</b></a> ·
  <a href="docs/DEMO_VIDEO_SCRIPT.md"><b>3:00 演示分镜</b></a>
</p>

> 把自然语言需求或声明式 `board_spec.json` 直接编译为可打样、可 SMT 的原生 **`.eprj3`** 工程：**实时库存与阻容参数门禁 → 免登录半离线引导 → 零警告原生原理图 → 真实 `.efoo` 焊盘协商布线 / 微创增量改板 → 冷启动严格 DRC 清零 → 官方 Gerber / BOM / CPL 四联检**。

> [!TIP]
> **评委零配置 15 秒速览**：直接用浏览器打开单文件离线交互页面 [**`docs/showcase.html`**](docs/showcase.html)（零外部 CDN），可现场体验 `bad_spec.json` 三重拦截模拟器、Case 2 V1/V2 走线冻结滑块对比、Case 3 FPC `.DRL` 折弯区 X-Ray 透视以及全套原理图/PCB 真机渲染画廊。

---

## 一眼对比：为什么不是 KiCad 桥接或纯 Prompt？

| 维度 | 纯 Prompt / 代码片段方案 | KiCad 桥接转换方案 | **`lceda-native-flow`（本项目）** |
| --- | --- | --- | --- |
| **原生工程闭环** | 仅输出伪代码 / 网表，无法直接投板 | 外部生成后粗暴导入，易偏移封装、丢 C 编号 | **100% 原生 `.eprj3` 直出**，`foreign_gerber_zips = []`，零 KiCad |
| **选型防翻车** | 凭记忆猜 C 编号，常见缺货与阻值错写 | 依赖第三方映射表与手动维护 | **并发查 `wmsc.lcsc.com` 实时 `stockNumber`（含 MOQ 提示）+ 阻容交叉校验 + ERC** |
| **微创增量改板** | 全文重新生成，破坏已调通部分 | 往往全盘推倒重布 | **冻结未受影响网络（实测 `28/36 = 77.8%` 走线与 `3/3 = 100%` 过孔原样保留）** |
| **制造前签核** | 无 DRC 闭环，靠人眼查错 | KiCad DRC ≠ 嘉立创规则 | **冷启动二次重开严格 `sch=0 / pcb=0 / rat=0` + `.DRL`/`.xlsx` 四联检** |
| **AI 生态与复现** | 强绑单一聊天界面与 API Key | 强绑 `kicad-cli` 与复杂环境 | **纯 stdlib（`0 pip deps`）· MCP (6 工具) + Skill + OpenAI 兼容 Agent · 0 Key 可复现** |

---

## 零 KiCad 原生闭环架构

<p align="center">
  <img src="docs/assets/architecture.svg" alt="lceda-native-flow Zero-KiCad Native Architecture" width="100%" />
</p>

详见文本架构说明与模块防坑清单：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

- **唯一中性源 IR（`board_spec.json`）**：声明板框、器件（C 编号、预期阻容值、关键词、最低库存）、引脚映射、网络类、禁布/禁孔区与 ERC 规则。
- **免登录 `.eprj3` 引导**：纯 Python 在磁盘构造合规空白文件夹型 `.eprj3`（零私有项目几何），调用 `lceda-pro open --headless true --path` 自动进入 `HALF_OFFLINE` 模式并拉取立创系统库器件。
- **亚秒级协商布线器（`lceda_flow/router.py`）**：纯 Python 多层 A* / PathFinder 协商布线（Prim MST + 多源 Steiner 树 + `+X/-X/+Y/-Y` 直出逃逸校验 + 冻结快照增量重布），**毫秒级收敛（1~3 轮）**。合成焊盘基准实测：Case 3 `20ms` / Case 2 `34ms` / Case 1 单轮 `121ms`（`SUMMARY.json` 原生未单列布线毫秒字段，新版 `router.py` 已补埋点 `route_elapsed_ms`）。
- **产品化三件套**：标准 MCP `stdio` 服务（[`docs/MCP_SETUP.md`](docs/MCP_SETUP.md)）+ 跨宿主 Agent Skill（[`skills/lceda-native-flow/SKILL.md`](skills/lceda-native-flow/SKILL.md)）+ OpenAI 兼容自修复闭环（`lceda_flow/agent_loop.py`）。

---

## 真机实测成绩单（5/5 PASS）

<p align="center">
  <img src="docs/assets/scoreboard.svg" alt="lceda-native-flow Verified 5/5 Cold-Start Scoreboard" width="100%" />
</p>

验证环境：`JLCEDA Pro 4.1.100.53085c8e` · `Python 3.10.12` · 零 KiCad · 零第三方 pip 依赖（数据全部取自 `out/cases/SUMMARY.json`，完整明细见 [ACCEPTANCE.md](ACCEPTANCE.md)）：

| 案例 | 测试目标 | 原理图 DRC | PCB 冷启动 DRC | 飞线 | 唯一钻孔 / 禁孔区 | BOM（已剔除 `TP*`） | 耗时（含冷启动+导出） | 判定 |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `case1_bad_intercept` | `bad_spec.json` 三重前置拦截 | — | — | — | — | 拦截 `C1525` 缺货 + `C25744` `10kΩ≠100Ω` + 漏接 CC 下拉（另含 `SINGLE_PIN_NET` 警告） | `< 0.1s`（缓存） | ✅ PASS |
| `case1_usbc_ldo_power` | USB-C 5V→3.3V LDO 原生全流程（`J1` 定位孔避让） | **0** | **0** | **0** | **11**（9 PTH [5 过孔 + 4 屏蔽脚] + 2 NPTH 定位孔，避让通过） | `7 / 7` 有货（剔除 `TP1`） | `171.4s` | ✅ PASS |
| `case2_v1_base` | 双路 LED 与分压采样首版构建（`R2=10kΩ`） | **0** | **0** | **0** | **3**（3 颗过孔） | `4 / 4` 有货（剔除 `TP1`） | `169.31s` | ✅ PASS |
| `case2_v2_patch` | 微创增量改板（`R2→4.7kΩ`、`TP1` 上移 2mm） | **0** | **0** | **0** | **3**（未受影响网络 **100% 冻结**，占总走线 **`28/36 = 77.8%`** / 过孔 **`3/3 = 100%`**，1 轮收敛） | `5 / 5` 有货（新增 `C25900`） | `167.47s` | ✅ PASS |
| `case3_fpc_keepout_bridge` | 双翼 FPC 禁孔折弯桥（`x ∈ [13, 19]mm`） | **0** | **0** | **0** | **2**（2 颗过孔，**桥区 `0` 钻孔**） | `4 / 4` 有货 | `165.31s` | ✅ PASS |

> 口径说明：① 嘉立创原生 Gerber 同时导出 `Drill_PTH_Through.DRL` 与其子集 `Drill_PTH_Through_Via.DRL`，早期 `out/cases/SUMMARY.json` 直接累加两文件记录为 `16 / 6 / 6 / 4`；上表已按实际唯一物理钻孔数更正为 **`11 / 3 / 3 / 2`**（`audit.py` 正同步加入坐标去重）。② Router 输出段数比 EDA 写入 `trackCount` 多 1 段，是因为 `pcb.py` 自动过滤 `<0.05 mil` 的 `TP1` 微短段（`87→86` / `36→35` / `34→33`）。

---

## 真机导出图库：原理图 + PCB + 数据驱动矢量剖析

### 案例 1：USB-C 5V→3.3V LDO（`sch=0 / pcb=0 / rat=0`）

| 原生原理图（`lceda-pro` 画布直出） | 原生 PCB（`lceda-pro` 画布直出） |
| :---: | :---: |
| ![Case 1 USB-C LDO Schematic](docs/images/case1_usbc_ldo_sch.png) | ![Case 1 USB-C LDO PCB](docs/images/case1_usbc_ldo_pcb.png) |

### 案例 2：微创增量改板（`R2: 10kΩ → 4.7kΩ`，冻结 77.8% 走线 / 100% 过孔）

| V1 原生原理图 | V1 原生 PCB | V2 改板原生原理图 | V2 改板原生 PCB |
| :---: | :---: | :---: | :---: |
| ![Case 2 V1 Schematic](docs/images/case2_v1_sch.png) | ![Case 2 V1 PCB](docs/images/case2_v1_pcb.png) | ![Case 2 V2 Patch Schematic](docs/images/case2_v2_patch_sch.png) | ![Case 2 V2 Patch PCB](docs/images/case2_v2_patch_pcb.png) |

<p align="center">
  <img src="docs/images/case2_patch_diff.svg" alt="Case 2 V1 vs V2 Surgical Patch Diff (28/36 = 77.8% Frozen)" width="96%" />
</p>

### 案例 3：双翼 FPC 禁孔折弯桥（`.DRL` 桥区 `13..19mm` 零钻孔）

| 原生原理图（`lceda-pro` 画布直出） | 原生 PCB（`lceda-pro` 画布直出） |
| :---: | :---: |
| ![Case 3 FPC Bridge Schematic](docs/images/case3_fpc_bridge_sch.png) | ![Case 3 FPC Bridge PCB](docs/images/case3_fpc_bridge_pcb.png) |

<p align="center">
  <img src="docs/images/case3_drl_xray.svg" alt="Case 3 FPC Bend Bridge Excellon DRL X-Ray (0 Drills in Keepout)" width="96%" />
</p>

### 案例 5（扩展实战）：`Case5_Planar_Chidori_12V` — `65 × 65 mm` 平面盘香千鸟手办款

- **下层 2 层原生驱动板（`lceda-pro` 冷启动严格清零）**：`NE555DR` 双旋钮（`PWR` / `FREQ`）PWM 断续器 + `IRF540NPBF` + `1N4742A` + 2 颗蓝色氛围灯，**`sch=0 / pcb=0 / ratline=0`** · 去重物理钻孔 **`42`** · 禁孔区 **`0`** · `Gerber_LCEDA_*.zip`（14 文件）/ BOM（13 行）/ CPL（33 行）齐备。
- **极致复利双栏 BOM（`2026-12-21` 实时核验）**：桌面盒复用 **10 种 / 25 颗（¥0）**，**仅外购 3 颗（≈¥3.89/板）**：`Q1` `IRF540NPBF` (`C2566`)、`D4` `1N4742A` (`C140853`)、`U1` `NE555DR` (`C7593`)；已提示复用料 `C602037` 实时库存降至 `560`。
- **上层 4 层平面盘香线圈（免手工绕线）**：`scripts/gen_planar_coil.py` 生成 `L1–L3` 同向 CCW 叠加 **276 匝**（`0.127/0.127 mm`，`L≈2.27 mH`，`Rdc≈173.6 Ω`，`f0(7–9pF)≈1.11–1.26 MHz`）+ `L4` 外圈 3 匝初级（高压中心间距 `≥19.5 mm`），适配 4 层板免费券。
- **离线零 CDN 交互入口**：[3D 千鸟堆叠演示](docs/case5_planar_chidori_3d.html) · [双栏 BOM + 淘宝搜索页](docs/case5_planar_chidori_bom_split.html) · [4L 盘香矢量图](docs/images/case5_planar_spiral_4l.svg) · [早期立管方案对比](docs/case5_figurine_arc_3d_guide.html)

| 原生驱动板原理图 | 原生驱动板 PCB | 4 层平面盘香矢量图 |
| :---: | :---: | :---: |
| ![Case 5 Planar Chidori Schematic](docs/images/case5_planar_chidori_sch.png) | ![Case 5 Planar Chidori PCB](docs/images/case5_planar_chidori_pcb.png) | ![Case 5 4L Planar Spiral Coil](docs/images/case5_planar_spiral_4l.svg) |

---

## 评委零 Key 快速复现指南

### 1. 无需 API Key、无需安装任何 pip 依赖（10 秒验完核心闭环）

```bash
# 一键观赏终端导览（自动执行 doctor / unittest / bad_spec 拦截 / spec 校验 / SUMMARY / Case 3 .DRL 审计 / MCP tools/list）
python3 scripts/demo_tour.py --fast

# 也可手动分步执行：
python3 -m unittest discover -s tests -v
python3 -m lceda_flow.cli preflight cases/case1_usbc_ldo_power/bad_spec.json --cache cases/lcsc_snapshot_cache.json --offline
python3 -m lceda_flow.cli audit cases/case3_fpc_keepout_bridge/spec.json --project-dir out/cases/case3_fpc_keepout_bridge --cache cases/lcsc_snapshot_cache.json --offline
```

- **OBS 3 分钟录屏模式**：运行 `python3 scripts/demo_tour.py`（自动按演示节奏分步停顿高亮）。
- **交互式离线展厅**：直接用浏览器打开 [`docs/showcase.html`](docs/showcase.html)。
- **生成单文件验收报告**：`python3 -m lceda_flow.cli report --summary-json out/cases/SUMMARY.json --out out/report.html`。

### 2. 在本机无头真机完整重建 3 个案例（需 `lceda-pro` v4.1.70+）

```bash
python3 -m lceda_flow.cli doctor   # 已在 JLCEDA Pro 4.1.100.53085c8e 实测通过
python3 scripts/run_cases.py       # 生成 .eprj3 / .epro2 / Gerber / BOM / CPL / PNG / 验收报告
```

### 3. MCP 快速接入（Claude Code / Cursor / Codex / Antigravity / OpenCode）

```json
{
  "mcpServers": {
    "lceda-native-flow": {
      "command": "python3",
      "args": ["-m", "lceda_flow.mcp_server"],
      "env": { "PYTHONPATH": "<REPO_ROOT>" }
    }
  }
}
```

暴露 6 个纯标准库 `stdio` 工具：`lceda_doctor`、`lceda_list_cases`、`lceda_preflight`、`lceda_audit`、`lceda_build`、`lceda_patch`。完整客户端配置与冒烟测试见 [**docs/MCP_SETUP.md**](docs/MCP_SETUP.md)。

### 4. 可选：内置大模型自修复闭环（OpenAI 兼容接口）

```bash
export LCEDA_FLOW_API_BASE="https://api.deepseek.com/v1"
export LCEDA_FLOW_API_KEY="your_api_key"
export LCEDA_FLOW_MODEL="deepseek-chat"
python3 -m lceda_flow.cli agent \
  --prompt "设计一块 USB-C 5V 转 3.3V LDO 电源小板，带 CC1/CC2 5.1k 下拉、蓝色 LED 指示灯与排除 BOM 的 3V3 测试点" \
  --out-spec out/agent_spec.json \
  --build-out out/agent_build
```

---

## CLI 命令一览

| 命令 | 说明 |
| --- | --- |
| `lceda-flow doctor` | 检查本机 `lceda-pro` 版本与连接状态 |
| `lceda-flow preflight <spec>` | 前置门禁：校验规格、ERC 规则、立创实时库存/MOQ 与阻容参数 |
| `lceda-flow build <spec> --out <dir>` | 全流程原生构建 `.eprj3` → 协商布线 → 覆铜 → 冷启动 DRC → 导出与四联检 |
| `lceda-flow patch <spec> --snapshot <snap> --reroute-nets <N1,N2> --out <dir>` | 冻结未受影响走线与过孔，仅局部重布指定网络 |
| `lceda-flow audit <spec> --project-dir <dir>` | 独立执行 Gerber / `.DRL` 禁孔区 / BOM / DRC 四联检 |
| `lceda-flow report --summary-json <SUMMARY.json> --out <report.html>` | 生成单文件 HTML 验收报告 |
| `lceda-flow bom-split <spec> [--inventory <inv.json>] [--buy-links] --out <bom.html>` | 生成 **已有库存复用（盒位 ¥0） vs 需采购（实时现货/MOQ）** 双栏 BOM 对照 HTML（加 `--buy-links` 附官方淘宝搜索页与 DIY 辅料提示） |
| `lceda-flow agent --prompt "..." --out-spec <spec> [--build-out <dir>]` | 大模型生成并自修复 `board_spec.json`，可选一键真机构建 |
| `lceda-flow-mcp` | 启动纯标准库 MCP `stdio` 服务（等效 `python3 -m lceda_flow.mcp_server`） |

---

## 目录结构

```text
lceda-native-flow/
├── lceda_flow/
│   ├── spec.py              # 中性 board_spec.json 校验与确定性 ERC 规则
│   ├── lcsc_gate.py         # 立创实时库存/MOQ 与阻容参数防错门禁
│   ├── session.py           # 免登录空白 .eprj3 引导与无阻塞无头会话管理
│   ├── schematic.py         # 原生原理图合成（10 栅格 / 保留 name / noConnected）
│   ├── router.py            # 纯 Python 多层 A*/PathFinder 协商布线与微创冻结
│   ├── pcb.py               # 真实 .efoo 焊盘提取、覆铜重建、冷启动 DRC 与导出
│   ├── audit.py             # 纯 stdlib Gerber / .DRL / BOM(.xlsx) 四联检
│   ├── agent_loop.py        # OpenAI 兼容大模型自修复闭环
│   ├── mcp_server.py        # 纯 stdlib MCP stdio 服务器（6 个工具）
│   ├── ui_report.py         # 单文件交互式验收报告生成器
│   ├── bom_view.py          # 库存复用 vs 需采购双栏 BOM 对照 HTML 生成器
│   ├── cli.py               # 统一命令行入口
│   └── templates/           # 通用空白 2 层 PCB 初始化元数据（不含任何私有几何）
├── skills/lceda-native-flow/SKILL.md  # 跨宿主 AI Agent Skill
├── cases/                   # 3 个通用开源可复现测试案例 + 离线库存快照
├── .github/workflows/ci.yml # CI：纯 stdlib 单测 + 离线三重拦截门禁
├── tests/                   # 纯标准库 unittest 回归测试（含 agent 自修复与 .DRL 去重）
├── scripts/
│   ├── run_cases.py         # 无头真机一键复现全部案例
│   ├── gen_planar_coil.py   # Case 5 4 层平面盘香线圈参数化生成（SVG + EDA 脚本）
│   └── demo_tour.py         # ANSI 彩色终端演示导览（--fast CI / 3:00 OBS 录屏）
└── docs/
    ├── showcase.html        # 单文件离线交互式评委工作台（零外部 CDN）
    ├── case5_planar_chidori_3d.html        # Case 5 平面盘香千鸟 3D 堆叠演示
    ├── case5_planar_chidori_bom_split.html # Case 5 双栏 BOM（盒内复用 vs 外购）
    ├── PITCH_DECK.md        # 10 页评委答辩路演稿
    ├── MCP_SETUP.md         # 5 大 AI 宿主 MCP 接入指南
    ├── ARCHITECTURE.md      # 架构设计与模块防坑说明
    ├── DEMO_VIDEO_SCRIPT.md # 精确 3:00 演示视频分镜脚本
    ├── REGISTRATION_DRAFT.md # 官网报名表文案草稿
    ├── assets/              # Hero Banner / 架构图 / 成绩单 SVG
    └── images/              # 真机导出原理图 PNG、PCB PNG、diff & DRL X-Ray SVG
```

---

## 开源许可与诚实路线图

- **持续迭代路线图**：Case 1 示例板 USB-C 接口贴边齐平、`LED1` 低压降选型与 `LED Vf` 电源余量 ERC、45° 倒角走线、GND 缝合过孔、丝印避过孔校验、真 4 层 `.eprj3` 模板、以及无头构建耗时从 `165~171s` 优化至 `<30s`。
- **开源许可与致谢**：本项目采用 [MIT License](LICENSE) 开源。感谢嘉立创EDA专业版开放 `lceda-pro` CLI 与文件夹化 `.eprj3` 工程格式。
