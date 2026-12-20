# 演示视频分镜脚本（建议时长 3～4 分钟）

发布话题标签：**`#嘉立创EDA AI生态热身赛`**

| 时间 | 画面内容 | 解说要点 |
| --- | --- | --- |
| `0:00 - 0:25` | 封面 + 架构图（`docs/ARCHITECTURE.md`） | 痛点引入：为什么 AI 画板常翻车在“先用 KiCad 中转、瞎写缺货料、写完不跑 DRC”。引出 `lceda-native-flow`：**100% 嘉立创原生 `.eprj3` 闭环、零 KiCad 依赖、零第三方 pip 依赖**。 |
| `0:25 - 0:55` | 终端运行 `lceda-flow doctor` 与 `preflight bad_spec.json` | 现场演示三重真实拦截：① 实时抓到 `C1525` `stock=0` 缺货；② 抓到 `C25744` 把 `10kΩ` 误标 `100Ω`；③ 抓到 USB-C 漏接 `CC1/CC2` 5.1kΩ 下拉电阻。 |
| `0:55 - 1:35` | 终端演示 `agent` 自修复或 `preflight spec.json` → `build` 生成 `Case1_USBC_LDO_3V3` | 展示免登录自动引导 `.eprj3` 进入半离线模式、原生拉取立创库器件、10 栅格对齐零警告连线、自动提取真实 `.efoo` 焊盘并布线覆铜。 |
| `1:35 - 2:10` | 在嘉立创EDA GUI 中打开 `Case1_USBC_LDO_3V3.eprj3` 与 `Case1_USBC_LDO_3V3_pcb.png` | 展示原理图清晰整洁、PCB 覆铜完整、DRC 面板 0 错误 0 警告 0 飞线，以及导出的 `Gerber_LCEDA_*.zip` / `BOM_LCEDA_*.xlsx`（已剔除 `TP1`）。 |
| `2:10 - 2:50` | 终端运行 `Case2` V1 → `patch --reroute-nets VSENSE` 增量改板 | 对比改板前后走线统计，重点突出 **未受影响的 `LED_A / 3V3 / GND` 走线 100% 冻结保持**，避免小改料全盘推倒重布。 |
| `2:50 - 3:25` | 展示 `Case3` 双翼 FPC 禁孔折弯桥 + `ACCEPTANCE_REPORT.md` | 打开生成的板图与原生 `.DRL` 解析结果，展示 **折弯桥区 0 器件、0 过孔、`drills_in_bridge == 0`**。 |
| `3:25 - 3:45` | 汇总 `ACCEPTANCE.md` 与 GitHub 仓库地址 | 欢迎大家 Star / 复现 / 提交新规则插件，MIT 协议开源，附仓库链接与 `#嘉立创EDA AI生态热身赛`。 |
