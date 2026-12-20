# 报名立项表文案草稿（可直接复制粘贴至官网报名表单）

官网入口：[嘉立创EDA「AI驱动硬件开发—工具生态热身赛」](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)

> 参赛提示：个人参赛，每人限报 1 个项目、限选 1 个赛道；提交前请核对 GitHub 公开仓库地址与个人真实信息。

---

## 1. 项目名称
**lceda-native-flow：100% 嘉立创原生闭环 AI 画板工作流（零 KiCad 依赖）**

## 2. 参赛赛道
**AI Agent 赛道**（双层架构：跨宿主 Agent Skill + OpenAI 兼容大模型自修复闭环 + 确定性 `lceda-pro` CLI 执行引擎）

## 3. 场景与痛点
当前用大模型辅助画板普遍存在三大工程痛点：
1. **依赖外部 EDA 中转**：不少方案先用 KiCad/第三方脚本生成图元，再尝试粗暴导入嘉立创，导致跨库封装偏移、丢失立创真实 C 编号与 3D 模型、难以直通一键打样与 SMT。
2. **盲写参数与缺货翻车**：大模型凭记忆输出 C 编号与阻容参数，常出现 `22kΩ` 误标 `22Ω`、选中 `stockNumber = 0` 的缺货料、漏接 USB-C `CC1/CC2` 5.1kΩ 下拉电阻等低级硬伤。
3. **写完即止，缺少确定性闭环与增量改板**：忽视无头启动假死、`ATTRMATCHCODE` / `NETOBJECTONGRID` / `ONENETNAME` / `CHECKFLOATPIN` 警告堆积、小改料触发全盘推倒重布、FPC 折弯禁孔区误打孔，以及缺少冷启动严格 DRC 清零和投板前制造文件四联检。

## 4. 核心功能设计
- **唯一中性源 IR（`board_spec.json`）**：声明板框、器件（C 编号、预期阻容值、关键词、最低库存）、引脚网络映射、PCB 坐标、网络类、禁布/禁孔区与 ERC 规则，**零 KiCad 依赖**。
- **前置双门禁（`preflight`）**：并发调用立创商城实时库存接口核验 `stockNumber` 与 `MOQ`，交叉比对阻容值与型号关键词，并内置确定性电气检查（如 USB-C `CC1/CC2` 5.1kΩ 下拉校验、器件落入禁放区拦截）。
- **无账号免登录 `.eprj3` 引导 + 无头会话管理**：纯 Python 直接生成合规空白 `.eprj3` 目录结构，`lceda-pro open --headless true --path` 自动进入半离线模式并稳定拉取立创系统库真实器件（同时规避 `--owner` 管道阻塞与残留 `.sock`）。
- **零警告原生原理图合成**：保留原生 `name` 属性、自动 10 栅格引脚对齐、相邻同网总线合并、动态读取 `NetFlag/NetPort` 引脚坐标并继承网络名、空脚显式 `noConnected: true`。
- **真实 `.efoo` 焊盘驱动的协商布线与微创增量改板**：落位保存后直接读取 `lceda-pro` 返回的真实焊盘绝对坐标与尺寸；内置纯 Python 零依赖多层 A*/PathFinder 协商布线器，支持禁孔/禁布区绕行、网络类线宽/间距与**冻结未受影响网络的增量重布（`patch`）**。
- **冷启动严格 DRC 清零 + 制造包四联检（`audit`）**：原生导出 `Gerber_LCEDA_*.zip`、`BOM_LCEDA_*.xlsx`、`CPL_LCEDA_*.xlsx` 与 `.epro2` 后，自动 `stop` 再冷启动重开 `.eprj3` 执行严格 `sch_Drc` 与 `pcb_Drc` 复检，并用纯 stdlib 解析 Excellon `.DRL`（断言禁孔区钻孔数 `== 0`）与 `.xlsx` BOM（剔除 `TP*` 测试点且全量有货）。
- **双模式大模型接入**：同时提供可挂接 Claude Code / Antigravity / Codex / QwenCode 的标准 `SKILL.md` 与内置 `agent_loop.py`（OpenAI 兼容 API，支持 DeepSeek / Qwen / Gemini / 本地 Ollama 自修复闭环）。

## 5. EDA 接入方案
- 客户端：`lceda-pro` CLI（v4.1.100，兼容 v4.1.70+）
- 工程格式：100% 原生文件夹化 **`.eprj3`** + 官方 `.epro2` 导出
- 关键调用：`open --headless true --path <.eprj3>`、`invoke --ext-uuid eda --code-file`、`eda.lib_Device.getByLcscIds(..., true)`、`eda.sch_Primitive*`、`eda.sch_Drc.check`、`eda.pcb_Document.importChanges(undefined, true)`、`eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId`、`eda.pcb_PrimitiveRegion`、`eda.pcb_PrimitivePour`（含 `rebuildCopperRegion`）、`eda.pcb_Drc.check`、`eda.pcb_ManufactureData.getGerberFile / getBomFile / getPickAndPlaceFile`。

## 6. 预期交付与验证计划
- 开源协议：MIT，Python 3.10+ **零第三方 pip 依赖**（评委无需配置 API Key 亦可离线/在线一键复现）。
- **3 个可运行测试案例**：
  1. `case1_usbc_ldo_power`：USB-C 5V→3.3V LDO 电源小板（附反面 `bad_spec.json` 演示实时缺货、阻容错配、漏接 CC 5.1kΩ 三重拦截，及修复后全流程 0 DRC + 剔除 `TP1` BOM）。
  2. `case2_led_driver_patch`：双路 LED 与分压采样板（演示首版构建 → 换料 `10kΩ → 4.7kΩ` 局部 `patch` 增量改板，验证未受影响网络走线 100% 冻结）。
  3. `case3_fpc_keepout_bridge`：双翼 FPC 禁孔折弯桥示意板（验证弯折桥禁放器件、禁打过孔，导出后解析原生 `.DRL` 断言桥区钻孔数 `== 0`）。
- 配套交付：中文 `README.md`、量化目标验收表 `ACCEPTANCE.md`、`unittest` 单元测试、连续 Git Commit 开发记录，以及带 `#嘉立创EDA AI生态热身赛` 话题的演示视频。

## 7. GitHub 公开仓库地址
*(确认推送后填写：`https://github.com/CreasarVictory0626/lceda-native-flow`)*
