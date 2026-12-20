# lceda-native-flow 架构设计

## 为什么是「100% 嘉立创原生闭环，零 KiCad 依赖」？

传统的 AI 画板方案往往存在三类断层：
1. **外部 EDA 依赖**：先用 KiCad/Python 生成原理图或 PCB，再尝试粗暴导入嘉立创，造成跨库封装偏移、缺失真实立创 C 编号与 3D 模型、需要同时维护两套规则。
2. **盲写参数与缺货风险**：大模型直接记忆 C 编号和阻容值，极易把 `22kΩ` 错写成 `22Ω`，或选中 `stockNumber = 0` 的缺货/停产物料。
3. **写完即止，缺少确定性验收**：缺少无头冷启动严格 DRC 清零、禁孔区钻孔校验、BOM/Gerber/CPL 交付一致性门禁。

`lceda-native-flow` 以声明式 **`board_spec.json`** 为唯一中性源（Neutral IR），直接驱动嘉立创EDA专业版客户端（`lceda-pro` CLI + `.eprj3` 原生格式），实现全流程闭环：

```mermaid
flowchart TD
    U["自然语言需求 / 规格说明"] --> AG["AI Agent (Skill 或 agent_loop.py)"]
    AG --> IR["board_spec.json (唯一中性源 IR)"]
    IR --> GATE["前置门禁: spec 校验 + 立创实时库存/MOQ + 电气检查规则"]
    GATE -- "失败(缺货/参数错/漏接CC)" --> AG
    GATE -- "通过" --> SCH["原生原理图合成 (lceda-pro CLI)\n10栅格对齐 / 保留name / 继承网络名 / noConnected"]
    SCH --> SDRC{"sch_Drc.check\n0 错误 / 0 警告"}
    SDRC -- "失败" --> AG
    SDRC -- "通过" --> SYNC["静默同步 PCB + 读取真实 .efoo 焊盘包络"]
    SYNC --> ROUTE["纯 Python 协商布线器\n支持禁孔区 / 网络类 / 冻结增量重布"]
    ROUTE --> PCB["写入走线 / 过孔 / 覆铜 / 禁布区 / 丝印\nrebuildCopperRegion()"]
    PCB --> PDRC{"冷启动重开 .eprj3\nsch_Drc & pcb_Drc == []"}
    PDRC -- "失败" --> AG
    PDRC -- "通过" --> MFG["原生导出 Gerber / BOM(.xlsx) / CPL(.xlsx) / .epro2"]
    MFG --> AUD["四联检审计\n1) Gerber 完整性  2) .DRL 禁孔区==0\n3) BOM 无 TP* 且全量有货  4) 验收报告"]
```

## 核心模块职责

| 模块 | 职责 | 关键工程防坑 |
| --- | --- | --- |
| `lceda_flow/spec.py` | 校验 `board_spec.json`（板框、器件、引脚连接、摆放、网络类、禁布/禁孔区、可选电气规则如 USB-C CC 下拉） | 唯一数据源，零 KiCad 文件依赖 |
| `lceda_flow/lcsc_gate.py` | 并发查询立创商城 `wmsc.lcsc.com` 实时库存与 MOQ；交叉核对阻容值/耐压/封装文本，支持离线缓存 | `getByLcscIds` 能拉到不代表有货，必须查实时 `stockNumber` |
| `lceda_flow/session.py` | 无阻塞启动无头 `lceda-pro`、清理残留 `.sock`、管理 session、清理幽灵图页、冷启动重开 | 规避 `--owner` 守护进程占住 stdout 管道导致的假死 |
| `lceda_flow/schematic.py` | 调用 `lceda-pro` 拉取完整 `ILIB_DeviceItem` 对象并校验 `otherProperty.Value`，自动 10 栅格对齐、动态读端口坐标、正交导线连线、标记 `noConnected` | 消除 `ATTRMATCHCODE` / `NETOBJECTONGRID` / `ONENETNAME` / `CHECKFLOATPIN` |
| `lceda_flow/router.py` | 纯 Python 零依赖多层 A* / PathFinder 协商布线器；支持禁布/禁孔区与网络类间距，支持**冻结未受影响网络做局部增量重布** | 避免改小料触发全盘重布破坏已收敛网络 |
| `lceda_flow/pcb.py` | 原生 `importChanges(undefined, true)`、落位后 `save()`+等待+重取真实 `.efoo` 焊盘坐标、创建板框/禁布区/走线/过孔/覆铜并重建铜皮、导出制造包 | 规避旋转后旧焊盘坐标与外部篡改 `.eprj3` 导致的网表错误 |
| `lceda_flow/audit.py` | 纯 stdlib 解析 Gerber/Excellon `.DRL`、`.xlsx` BOM（`zipfile` + XML）与冷启动 DRC 结果，生成 JSON/Markdown 验收报告 | 防止 FPC 折弯区误打孔、BOM 混入测试点、空 Gerber 包 |
| `lceda_flow/agent_loop.py` | OpenAI 兼容大模型闭环（支持 DeepSeek / Qwen / Gemini / 本地 Ollama），自动生成并依据报错自修复 `board_spec.json` | 满足 AI Agent 赛道实质接入大模型的要求 |
| `lceda_flow/cli.py` | 统一命令行入口：`doctor` / `preflight` / `build` / `patch` / `audit` / `agent` | 评委无需 API Key 即可确定性复现全部案例 |

## 零第三方 Python 依赖

全工程仅依赖 **Python 3.10+ 标准库** 与本机 **嘉立创EDA专业版客户端（`lceda-pro` v4.1.70+，推荐 v4.1.100+）**。
- 测试框架使用标准库 `unittest`。
- BOM `.xlsx` 解析使用标准库 `zipfile` + `xml.etree.ElementTree`。
- 大模型调用使用标准库 `urllib.request`。
- **不依赖 KiCad，不导出 KiCad Gerber。**
