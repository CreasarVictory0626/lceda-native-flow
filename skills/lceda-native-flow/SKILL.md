---
name: lceda-native-flow
description: >-
  100% 嘉立创原生闭环画板 Agent Skill（零 KiCad 依赖）：将自然语言需求编译为中性 board_spec.json，经立创商城实时库存/阻容参数门禁与确定性 ERC 检查后，调用 lceda-pro 无头 CLI 原生构建 .eprj3 原理图与 PCB、提取真实 .efoo 焊盘包络并执行多层协商布线/微创增量改板、冷启动 DRC 清零与 Gerber/BOM/CPL 四联检导出。
---

# lceda-native-flow 闭环工作流

当用户要求“用嘉立创画板 / 改板 / 生成 `.eprj3` / 检查 BOM 与投板风险”时，按以下 5 步执行，**严禁引入 KiCad 中转、严禁盲写 C 编号或绕过门禁**：

1. **环境探测**：执行 `python3 -m lceda_flow.cli doctor`，确认本机 `lceda-pro`（v4.1.70+）可用。
2. **编写/修正 `board_spec.json`**：将用户需求转为声明式规格文件，写清：
   - 器件位号 `ref`、立创编号 `lcsc`、预期阻容值 `expected_value`、关键词 `expected_keywords`、最低库存 `min_stock`；
   - 原理图位置与 `pins` 网络映射（空脚显式标 `"NC"`）；
   - PCB 板框、摆放坐标（mm，左下角为原点，`+X` 右/`+Y` 上）、网络类与 `keepout_zones`（如 FPC 折弯禁孔桥区）。
3. **前置门禁**：执行 `python3 -m lceda_flow.cli preflight <spec.json>`。若出现 `LCSC_OUT_OF_STOCK`、`LCSC_VALUE_MISMATCH`、`USBC_CC_PULLDOWN_MISSING`、`COMP_IN_KEEPOUT`，先修正 `board_spec.json` 再重跑，直至 `ok: true`。
4. **原生构建或微创增量改板**：
   - 首版构建：`python3 -m lceda_flow.cli build <spec.json> --out <out_dir>`
   - 局部换料/小改：`python3 -m lceda_flow.cli patch <spec.json> --snapshot <out_dir>/route_snapshot.json --reroute-nets <N1,N2> --out <out_dir>`
   （自动锁死未受影响网络走线与过孔，避免全盘推倒重布。）
5. **验收与交付**：确认 `ACCEPTANCE_REPORT.md` 显示 **冷启动 `sch_Drc` 与 `pcb_Drc` 均为 0 错误 / 0 警告 / 0 飞线**、Gerber 图层非空、禁孔区 `.DRL` 钻孔数 `== 0`、BOM 剔除 `TP*` 且全量实时有货。
6. **双栏 BOM 盘点与 3D 装配展示网页**（交付给使用者/评委时必做）：
   - 运行 `python3 -m lceda_flow.cli bom-split <spec.json> --inventory <inventory.json> --cache <cache.json> --out <bom_split.html>`（去掉 `--offline` 可实时复核立创 `stockNumber`/MOQ/单价；加 `--buy-links` 可为低用量必买件与板外辅料附官方搜索页直达按钮），明确拆出 **已有库存复用（盒位，¥0）**、**需独立采购 BOM（实时库存与 MOQ）** 与 **免买焊孔/测试点**；
   - **外购线材与板外辅料采购/DIY 规则**：提供 URL 编码的官方搜索页链接（如 `https://s.taobao.com/search?q=...`），**严禁编造单品 `item.taobao.com?id=...` 链接**；明确区分「建议直接买（含实算长度/克重与省心选型，如 `QA-1` 直焊漆包线、`20AWG` 硅胶线）」与「推荐自己整（¥0，附具体 DIY 步骤与安全/禁用材料避坑）」，并为有 `MOQ` 的少量必买芯片附散买搜索备选。
   - 若项目含板外辅料（供电诱骗线、绕线、散热片、PVC 骨架、外壳等），同步产出**零外部 CDN、离线 `file://` 可开的交互式 3D 装配图解 HTML**（含真实 mm 比例、爆炸拆解、点选聚焦、通电演示、焊孔接线对照表及官方手册参考文献），并把双页入口挂入 `docs/showcase.html` 与 `README.md`。
