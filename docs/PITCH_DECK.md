# lceda-native-flow · 评委答辩路演稿（10 Slides）

> 赛道：嘉立创EDA「AI驱动硬件开发—工具生态热身赛」· AI Agent 赛道  
> 核心主张：**100% 嘉立创原生闭环 · 零 KiCad · 零第三方 pip 依赖 · 真机 5/5 冷启动 DRC=0**

---

## Slide 1 · 行业痛点：AI 画板为什么“看起来能画，实际不敢打样”？

- **中转失真**：先用脚本/KiCad 生成再粗暴导入嘉立创，丢失真实立创 C 编号、封装中心偏移、双套规则难维护。
- **幻觉BOM**：大模型凭记忆编 C 编号，常见 **0 库存缺货料**、`10kΩ` 误标 `100Ω`、漏接 USB-C `CC1/CC2` 5.1kΩ 下拉。
- **写完即止**：无头启动阻塞、原理图警告堆积、改一颗电阻就全盘推倒重布、折弯禁孔区误打过孔，没有冷启动终审。

**结论**：缺的不是“再调一次 Prompt”，而是**面向嘉立创原生的确定性工程闭环**。

---

## Slide 2 · 破局方案：零 KiCad 原生闭环架构

唯一中性源 **`board_spec.json`（Neutral IR）** 直连嘉立创EDA专业版 `lceda-pro` CLI 与文件夹化 **`.eprj3`**：

```text
自然语言 / 规格
   └─▶ AI Agent (MCP / Skill / agent_loop.py)
          └─▶ board_spec.json (唯一中性源，零 KiCad)
                 └─▶ 前置三门禁 (Spec + 确定性 ERC + 立创实时库存/阻容)
                        └─▶ 免登录 .eprj3 引导 + 原生原理图 (sch_Drc = 0)
                               └─▶ 真实 .efoo 焊盘提取 + 纯 Python 协商布线 / 微创冻结
                                      └─▶ 冷启动二次重开终审 (sch=0, pcb=0, rat=0)
                                             └─▶ 官方 Gerber / BOM / CPL / .epro2 + 四联检
```

- **0 KiCad 调用**（`foreign_gerber_zips = []`）
- **0 第三方 pip 依赖**（`pyproject.toml`: `dependencies = []`）
- **纯 stdlib 解析**：`.xlsx` BOM、Excellon `.DRL`、多层协商布线器、MCP JSON-RPC、LLM API

---

## Slide 3 · 现场三重拦截：`bad_spec.json` 还没打开 EDA 就被拦下

运行 `preflight cases/case1_usbc_ldo_power/bad_spec.json`，返回码 **`2`**：

| 拦截项 | 实测触发码 | 真实证据 |
| --- | --- | --- |
| 缺货电容 `C2` | `LCSC_OUT_OF_STOCK` | `C1525` (`CL05B104KO5NNNC`) 实时库存 `stock = 0` |
| 阻值错配 `R3` | `LCSC_VALUE_MISMATCH` | `C25744` 实为 `10kΩ`（`0402WGF1002TCE`），规格误写 `100Ω` |
| 漏接下拉 `J1` | `USBC_CC_PULLDOWN_MISSING` | `CC1` / `CC2` 缺少接至 `GND` 的 5.1kΩ 下拉（PD 充电头不供电） |

另有 `SINGLE_PIN_NET` 警告提示单脚悬空。**把错误成本从“打样报废 5 天”压缩到“毫秒级拦截”。**

---

## Slide 4 · 工程护城河 #1：免登录 `.eprj3` 引导 + 无阻塞无头会话

- **痛点**：传统无头调用易卡在云账号登录弹窗、`--owner` 管道不释放、残留 `.sock` 假死。
- **解法**：`lceda_flow/session.py` 直接在磁盘构造合规空白文件夹型 `.eprj3`（零私有项目几何），调用 `lceda-pro open --headless true --path` 自动进入 **`HALF_OFFLINE` 模式**，直接拉取立创系统库真实器件。
- **收尾纪律**：`try ... finally: sess.stop()` 强制释放进程，构建结束后 `stop()` 再二次冷启动重开 `.eprj3` 做终审，杜绝“内存态假绿”。

---

## Slide 5 · 工程护城河 #2：纯 Python 毫秒级多源 Steiner 直出逃逸协商布线器

`lceda_flow/router.py`（纯 Python 标准库，零外部依赖）：

- **真实焊盘输入**：`importChanges` 后保存重读真实 `.efoo` 旋转后绝对焊盘包络，避免粗略估算中心点。
- **MST + 多源 Steiner 树**：按 Prim MST 规划引脚连接顺序，后续边以已布树栅格为多源起点，避免冗余折返。
- **正交直出逃逸校验**：从拥挤焊盘向外寻找 `+X/-X/+Y/-Y` 直线逃逸格点，逐段检验逃逸 stub 与异网焊盘/既有走线的精确间距。
- **PathFinder 拥塞协商**：仅 rip-up 精确冲突网络并叠加历史惩罚，**1~3 轮收敛**。
- **耗时透明**：合成焊盘基准实测 `20ms`（Case 3）/ `34ms`（Case 2）/ `121ms`（Case 1 单轮）；新版 `router.py` 已补埋点 `route_elapsed_ms` 供实时观测。无头全流程（含冷启动重开与导出）约 `165~171s`。

---

## Slide 6 · 工程护城河 #3：微创增量改板，冻结 77.8% 走线与 100% 过孔

**Case 2：`R2` 从 `10kΩ (C25744)` 换为 `4.7kΩ (C25900)` + `TP1` 上移 2mm**

| 指标 | V1 首版 | V2 增量 `patch` | 效果 |
| --- | :---: | :---: | --- |
| 冻结未受影响走线 | — | **`28 / 36` 段** | **未受影响网络 100% 冻结（占总走线 77.8%）** |
| 冻结过孔 | — | **`3 / 3` 颗** | **100% 过孔零新增** |
| Router 新增重布段 | 36（EDA 实写 35） | 6（仅 `VSENSE`，EDA 总 33） | **1 轮收敛，0 冲突** |
| 唯一钻孔数 | 3 | 3 | 无新增过孔 |
| 冷启动 DRC / 飞线 | `0 / 0` | `0 / 0` | 改后立即可投板 |
| BOM 行数 | 4（剔除 `TP1`） | 5（新增 `C25900`） | 全部实时有货 |

对比图：`docs/images/case2_patch_diff.svg` · 互动滑块：`docs/showcase.html`

---

## Slide 7 · 工程护城河 #4：FPC 禁孔折弯桥与 Excellon `.DRL` 零钻孔审计

**Case 3：双翼 FPC 折弯桥示意板（`x ∈ [13.0, 19.0] mm`）**

- `keepout_zones` 声明 `no_components: true, no_vias: true, no_pours: true`，允许顶/底层走线跨越折弯区。
- `LED1` 特意放在底层（`layer: 2`），迫使布线器在**右翼安全区**打孔换层。
- 导出官方 `Gerber_LCEDA_Case3_FPC_Keepout_Bridge.zip` 后，纯 stdlib 解析 Excellon `.DRL`（去重后）：
  - 唯一物理通孔过孔：**`2` 颗**（`(26.0, 7.0)`、`(23.0, 8.0)` mm）
  - **折弯桥区 `[13.0, 19.0] mm` 钻孔数 = `0`**（`keepout_hits = []`）
  - 冷启动 `sch=0 / pcb=0 / rat=0`

X-Ray 矢量图：`docs/images/case3_drl_xray.svg`

---

## Slide 8 · 产品化三件套：MCP + Skill + 内置 Agent 闭环

| 层级 | 组件 | 价值 |
| --- | --- | --- |
| **工具协议层** | `lceda_flow/mcp_server.py`（纯 stdlib stdio） | 暴露 6 个工具：`lceda_doctor` / `lceda_list_cases` / `lceda_preflight` / `lceda_audit` / `lceda_build` / `lceda_patch`，一键接入 Claude Code / Cursor / Codex / Antigravity / OpenCode |
| **领域规范层** | `skills/lceda-native-flow/SKILL.md` | 固化五步原生闭环 SOP（禁 KiCad 中转、必跑 `preflight`、小改必走 `patch`） |
| **独立闭环层** | `lceda_flow/agent_loop.py` | OpenAI 兼容 API（DeepSeek / Qwen / Gemini / Ollama），报错自动回喂自修复 `board_spec.json` |
| **交互工作台** | `docs/showcase.html` + `lceda-flow report` | 单文件离线可开，内含三门禁模拟器、V1/V2 滑块对比、`.DRL` 透视图与真实原理图/PCB 画廊 |

---

## Slide 9 · 赛道横向对比矩阵

| 维度 | 纯 Prompt / 代码片段方案 | KiCad 桥接转换方案 | **`lceda-native-flow`** |
| --- | :---: | :---: | :---: |
| **嘉立创原生 `.eprj3` 闭环** | ❌ 仅输出伪代码/网表 | ⚠️ 需导出再导入，易偏库 | ✅ **100% 原生直出，零 KiCad** |
| **前置库存/阻容/ERC 拦截** | ❌ 凭记忆猜 C 编号 | ⚠️ 需自建第三方映射表 | ✅ **实时 `stockNumber` + 阻容交叉核验 + ERC** |
| **免登录复现 & 零依赖** | ⚠️ 常需 API Key | ❌ 强依赖 `kicad-cli` / 脚本栈 | ✅ **0 pip deps · 0 Key 复现 5/5 案例** |
| **微创增量改板** | ❌ 全文重写 | ❌ 往往全盘重布 | ✅ **实测 28/36 (77.8%) 走线 + 100% 过孔冻结** |
| **制造前终审** | ❌ 无 DRC 闭环 | ⚠️ KiCad DRC ≠ 立创规则 | ✅ **冷启动重开严格 DRC=0 + `.DRL`/`.xlsx` 四联检** |
| **AI 生态接入** | ⚠️ 单一对话 | ⚠️ 胶水脚本 | ✅ **MCP (6工具) + Skill + OpenAI 兼容 Agent** |

---

## Slide 10 · 评委 Q&A 预案与后续路线图

- **Q1：为什么不直接调用官方自动布线？**  
  A：纯 Python 协商布线器实现了**自定义折弯禁孔区语义、冻结快照增量改板、确定性回归单测与零 GUI 阻塞**，同时最终仍由原生 `lceda-pro` 做覆铜重建与冷启动 DRC 签核。
- **Q2：大板子（如 4 层 MCU / 100+ 元件）怎么扩展？**  
  A：已预留 `layers` 与 `netclasses` 参数；下一步将加入差分对等长约束、分层电源平面与多模块局部布局优化，并支持云端/本地混合求解。
- **Q3：评委没有 API Key / 没有安装桌面客户端怎么验？**  
  A：`python3 scripts/demo_tour.py --fast`（纯离线跑完单测、三重拦截、`SUMMARY.json`、Case 3 `.DRL` 实时审计与 MCP `tools/list`）+ 直接浏览器打开 `docs/showcase.html`。
- **Q4：内部自查有没有发现可继续打磨的真实工程问题？**  
  A：**有，且公开透明列出**！我们在 Principal-Architect 自审中主动修复了 `.DRL` 子集重复计数（`16/6/4 → 11/3/2`）、`patch` 覆盖 V1 快照、硬编码客户端路径与 `ratline_count` 断言；同时将 **Case 1 USB-C 口贴边齐平、低压降蓝灯 `Vf` 选型、45° 倒角走线、GND 缝合过孔、丝印避过孔校验、真 4 层 `.eprj3` 模板与构建耗时 `<30s` 优化** 列入清晰路线图。
- **Q5：开源与安全性？**  
  A：MIT 开源；仓库零硬编码密钥、零私有项目几何、零个人绝对路径泄露；已内置 `.github/workflows/ci.yml` 自动验证单测与离线三重拦截。

**下一里程碑**：扩展立创商城选型推荐工具（替代缺货料自动搜索）、4 层差分高速模板、社区规则插件库。  
**仓库与话题**：MIT Open Source · `#嘉立创EDA AI生态热身赛`
