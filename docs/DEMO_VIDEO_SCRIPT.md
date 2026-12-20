# 演示视频分镜脚本（精确 3:00 · OBS 实录版）

发布话题标签：**`#嘉立创EDA AI生态热身赛`**  
配套工具：`python3 scripts/demo_tour.py`（自动按节奏停顿高亮）+ 浏览器打开 `docs/showcase.html`（离线零 CDN）  
录屏建议：1920×1080 / 30fps，左半屏深色终端（字号 16pt），右半屏浏览器 `docs/showcase.html` 与 `lceda-pro` 实图。

| 时间 | 画面内容 | 操作 / 命令 | 解说要点（口播稿） |
| --- | --- | --- | --- |
| `0:00 - 0:25` | 浏览器打开 `docs/showcase.html` Hero 顶栏 + `docs/assets/architecture.svg` | 静止展示标题与 6 枚实测徽章 | “AI 画板最常翻车在三件事：用 KiCad 中转丢库、大模型盲猜缺货料和错误阻值、写完不跑冷启动 DRC。`lceda-native-flow` 带来 **100% 嘉立创原生 `.eprj3` 闭环、零 KiCad、零第三方 pip 依赖**。” |
| `0:25 - 0:38` | 终端运行 `scripts/demo_tour.py` Step 1 | `python3 scripts/demo_tour.py`（自动执行 `doctor`） | “先探测本机无头客户端：`JLCEDA Pro 4.1.100`，纯标准库驱动，无需登录云账号即可自动进入半离线模式。” |
| `0:38 - 0:55` | 终端 Step 2：纯标准库回归单测 | 自动执行 `python3 -m unittest discover -s tests -v` | “12 项核心回归单测不到 0.02 秒全绿，覆盖阻容解析、ERC、多层 X 交叉过孔、多脚全连通、禁孔区与 Excellon `.DRL`/`.xlsx` 解析。” |
| `0:55 - 1:25` | 终端 Step 3 + 右屏切换 `showcase.html` 三门禁模拟器 | 自动执行 `preflight bad_spec.json`（退出码 `2`） | “还没打开 EDA，反面示例 `bad_spec.json` 就被拦下：实时抓到 `C1525` `stock=0` 缺货、`C25744` 把 `10kΩ` 误写 `100Ω`、以及 USB-C 漏接 `CC1/CC2` 5.1kΩ 下拉！右屏点一下即可对比修复版 `spec.json`。” |
| `1:25 - 1:45` | 终端 Step 4：修复版通过 + 展示 Case 1 原理图 & PCB | 自动执行 `preflight spec.json`；右屏滚动到 Case 1 双图 | “修复后 8 个唯一立创料全部校验通过。真机无头构建出的 `Case1_USBC_LDO_3V3` 原理图和 PCB 均为冷启动 0 错误 0 警告 0 飞线，BOM 自动剔除 `TP1` 测试点。” |
| `1:45 - 2:25` | 终端 Step 5 + 右屏 Case 2 滑块对比 & Case 3 `.DRL` X-Ray | 自动展示 `SUMMARY.json` 与 Case 3 `audit`；右屏拖动滑块 | “看两个最硬核的工程特性：**Case 2 微创增量改板**把 `R2` 从 `10kΩ` 换成 `4.7kΩ`，未受影响网络 **100% 冻结**（占总走线 **28/36 = 77.8%**、过孔 **3/3 = 100%**），1 轮收敛；**Case 3 双翼 FPC 折弯桥**直接解析原生 `.DRL`，证明 **2 颗唯一过孔全在安全翼区、`13..19mm` 折弯桥 0 钻孔**！” |
| `2:25 - 2:50` | 终端 Step 6：MCP `tools/list` 握手 + 切到 `docs/MCP_SETUP.md` | 自动发送 `initialize` + `tools/list` | “它不只是 CLI，还自带零依赖 MCP `stdio` 服务，暴露 `lceda_doctor`、`lceda_preflight`、`lceda_audit`、`lceda_build`、`lceda_patch`、`lceda_list_cases` 六个工具，可一键接入 Claude Code、Cursor、Codex、Antigravity 和 OpenCode。” |
| `2:50 - 3:00` | 终端收尾卡片 + `docs/assets/scoreboard.svg` + 仓库地址 | 停留 `ALL CHECKS PASSED` 汇总页 | “全程 0 API Key、0 pip 依赖即可复现全部结果。MIT 协议开源，欢迎体验 `#嘉立创EDA AI生态热身赛`！” |

## 录屏前 30 秒检查清单

1. 先跑一遍 `python3 scripts/demo_tour.py --fast` 确认全部步骤退出码为 `0`（若 `lceda_flow/mcp_server.py` 已合入，Step 6 会自动实时输出 6 个工具）。
2. 提前在浏览器标签打开 `docs/showcase.html` 与 `docs/MCP_SETUP.md`，关闭无关通知弹窗。
3. 正式录制时使用无参数 `python3 scripts/demo_tour.py`，终端字体调至清晰可读大小。
4. 上传后在视频简介粘贴仓库地址、复现命令 `python3 scripts/demo_tour.py --fast` 与话题标签 `#嘉立创EDA AI生态热身赛`。
