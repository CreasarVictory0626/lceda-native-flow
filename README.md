# lceda-native-flow

> **100% 嘉立创原生闭环 AI 画板工作流（零 KiCad 依赖 · 零第三方 pip 依赖）**
>
> 面向「嘉立创EDA AI驱动硬件开发—工具生态热身赛」（AI Agent 赛道）：把自然语言需求或声明式 `board_spec.json` 直接编译为可打样、可 SMT 的原生 **`.eprj3`** 工程，贯穿 **实时库存与参数门禁 → 零警告原理图 → 真实 `.efoo` 焊盘协商布线 / 微创增量改板 → 冷启动严格 DRC 清零 → Gerber / BOM / CPL 四联检**。

---

## 为什么选择「零 KiCad 原生闭环」？

很多 AI 画板方案先用第三方脚本或 KiCad 画板再粗暴导入嘉立创，往往带来封装偏移、丢失立创 C 编号与 3D 模型、双套规则难维护等问题。`lceda-native-flow` 以极简声明式 **`board_spec.json`** 为唯一中性源（Neutral IR），**全程直连嘉立创EDA专业版 `lceda-pro` CLI 与 `.eprj3` 原生格式**：

- **零 KiCad 依赖**：不调用 `kicad-cli`，不生成任何 KiCad Gerber。
- **零第三方 pip 依赖**：纯 Python 3.10+ 标准库实现（含 `.xlsx` 解析、多层 A*/PathFinder 协商布线器、OpenAI 兼容大模型闭环与 `unittest`）。
- **免登录 `.eprj3` 引导**：纯 Python 生成合规空白 `.eprj3` 目录后调用 `lceda-pro open --headless true --path` 自动进入半离线模式，评委与 CI 无需云端登录即可一键复现。
- **前置双门禁防翻车**：并发扫描立创商城 `wmsc.lcsc.com` 实时 `stockNumber` / `MOQ`，交叉核对阻容标称值与关键词（防 `22kΩ` 误标 `22Ω`、防 `0` 库存料），并内置确定性 ERC 检查（如 USB-C `CC1/CC2` 5.1kΩ 下拉、器件禁放区检查）。
- **微创增量改板（`patch`）**：冻结未受影响网络的走线与过孔作为静态障碍，仅重布受影响网络，实测小改板 **77.8% 走线与 100% 过孔原样保留、1 轮收敛**。
- **双模式接入大模型**：既提供可挂接 Claude Code / Antigravity / Codex / OpenCode / QwenCode 的标准 [Agent Skill](skills/lceda-native-flow/SKILL.md)，也内置 OpenAI 兼容 API 自修复闭环（`lceda-flow agent`），同时保留无需 API Key 的确定性 CLI 复现入口。

详见：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

---

## 环境要求

- Python **3.10+**（无需 `pip install` 任何第三方包）
- 嘉立创EDA专业版桌面客户端（`lceda-pro` / `easyeda-pro` **v4.1.70+**，已在 **`JLCEDA Pro 4.1.100.53085c8e`** 实测通过）
- Linux / macOS / Windows（Linux 无头运行需要可用 `DISPLAY`，如 `:0` 或 `xvfb-run`）

---

## 快速开始

```bash
# 1. 检测本机 lceda-pro 客户端
python3 -m lceda_flow.cli doctor

# 2. 运行全部 12 项纯标准库单元测试（~0.02s，无需打开 EDA）
python3 -m unittest discover -s tests -v

# 3. 体验反面案例三重拦截（缺货 C1525 + 错参 10kΩ≠100Ω + 漏接 Type-C CC 下拉）
python3 -m lceda_flow.cli preflight cases/case1_usbc_ldo_power/bad_spec.json --cache cases/lcsc_snapshot_cache.json

# 4. 离线/在线一键复现全部 3 个真实案例（生成 .eprj3 / .epro2 / Gerber / BOM / CPL / PNG / 验收报告）
python3 scripts/run_cases.py

# 5. 大模型自然语言闭环（支持 DeepSeek / Qwen / Gemini / Ollama OpenAI 兼容接口）
export LCEDA_FLOW_API_BASE="https://api.deepseek.com/v1"
export LCEDA_FLOW_API_KEY="your_api_key"
export LCEDA_FLOW_MODEL="deepseek-chat"
python3 -m lceda_flow.cli agent \
  --prompt "设计一块 USB-C 5V 转 3.3V LDO 电源小板，带 CC1/CC2 5.1k 下拉、蓝色 LED 指示灯与排除 BOM 的 3V3 测试点" \
  --out-spec out/agent_spec.json \
  --build-out out/agent_build
```

---

## 3 个可复现测试案例实测结果

以下结果全部在 **`JLCEDA Pro 4.1.100.53085c8e`** 上无头真机生成并通过冷启动严格 DRC 终审与四联检审计（详见 [ACCEPTANCE.md](ACCEPTANCE.md)）：

| 案例 | 测试目标 | 原理图 DRC | PCB 冷启动 DRC | 飞线 | 钻孔 / 禁孔区 | BOM 校验 | 判定 |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `case1_bad_intercept` | 反面 `bad_spec.json` 前置拦截 | — | — | — | — | 拦截 `C1525` 缺货 + `C25744` 错参 + 漏接 CC 下拉 | ✅ PASS |
| `case1_usbc_ldo_power` | USB-C 5V→3.3V LDO 原生全流程（含 `TP1` 排除 BOM 与 `J1` 定位孔避让） | **0** | **0** | **0** | 16 / 避让通过 | 7 行 / 7 C 编号（剔除 `TP1`） | ✅ PASS |
| `case2_v1_base` | 双路 LED 与分压采样首版构建 | **0** | **0** | **0** | 6 / 0 | 4 行 / 4 C 编号（剔除 `TP1`） | ✅ PASS |
| `case2_v2_patch` | 微创增量改板（`R2: 10kΩ→4.7kΩ`、`TP1` 上移 2mm，仅重布 `VSENSE`） | **0** | **0** | **0** | 6 / 0（**冻结 77.8% 走线 / 100% 过孔**） | 5 行 / 5 C 编号（新增 `C25900`） | ✅ PASS |
| `case3_fpc_keepout_bridge` | 双翼 FPC 禁孔折弯桥（桥区禁器件禁过孔 + `.DRL` 零钻孔审计） | **0** | **0** | **0** | 4 / **桥区 0 钻孔** | 4 行 / 4 C 编号 | ✅ PASS |

### 真机导出 PCB 渲染效果（原生 `lceda-pro` 画布直出）

| 案例 1：USB-C 5V→3.3V LDO（0 DRC） | 案例 3：双翼 FPC 禁孔折弯桥（`.DRL` 桥区 0 钻孔） |
| :---: | :---: |
| ![Case 1 USB-C LDO PCB](docs/images/case1_usbc_ldo_pcb.png) | ![Case 3 FPC Bridge PCB](docs/images/case3_fpc_bridge_pcb.png) |

| 案例 2 V1：首版构建（`R2=10kΩ`） | 案例 2 V2：微创增量改板（`R2=4.7kΩ`，冻结 77.8% 走线） |
| :---: | :---: |
| ![Case 2 V1 PCB](docs/images/case2_v1_pcb.png) | ![Case 2 V2 Patch PCB](docs/images/case2_v2_patch_pcb.png) |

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
│   ├── cli.py               # 统一命令行：doctor / preflight / build / patch / audit / agent
│   └── templates/           # 通用空白 2 层 PCB 初始化元数据（不含任何私有几何）
├── skills/lceda-native-flow/SKILL.md  # 跨宿主 AI Agent Skill
├── cases/                   # 3 个通用开源可复现测试案例 + 离线库存快照
├── tests/                   # 12 项 stdlib unittest 回归测试
├── scripts/run_cases.py     # 一键复现全部 3 个案例
└── docs/                    # 架构说明、报名文案草稿、演示视频分镜与实测渲染图
```

---

## CLI 命令一览

| 命令 | 说明 |
| --- | --- |
| `lceda-flow doctor` | 检查本机 `lceda-pro` 版本与连接状态 |
| `lceda-flow preflight <spec>` | 校验规格、ERC 规则、立创实时库存/MOQ 与阻容参数 |
| `lceda-flow build <spec> --out <dir>` | 全流程原生构建 `.eprj3` → 协商布线 → 覆铜 → 冷启动 DRC → 导出与四联检 |
| `lceda-flow patch <spec> --snapshot <snap> --reroute-nets <N1,N2> --out <dir>` | 冻结未受影响走线与过孔，仅局部重布指定网络 |
| `lceda-flow audit <spec> --project-dir <dir>` | 独立执行 Gerber / `.DRL` 禁孔区 / BOM / DRC 四联检 |
| `lceda-flow agent --prompt "..." --out-spec <spec> [--build-out <dir>]` | 大模型生成并自修复 `board_spec.json`，可选一键真机构建 |

---

## 开源许可与致谢

本项目采用 [MIT License](LICENSE) 开源。
感谢嘉立创EDA专业版开放 `lceda-pro` CLI 与文件夹化 `.eprj3` 工程格式。
