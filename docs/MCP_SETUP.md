# MCP Server 接入指南（`lceda-native-flow`）

`lceda-native-flow` 内置一个**纯 Python 标准库**实现的 Model Context Protocol（MCP）`stdio` 服务（JSON-RPC 2.0），无需 `pip install` 任何第三方 SDK（零 `fastmcp` / `mcp` / `pydantic` 依赖），可直接挂接到主流 AI 编程宿主中，让大模型以受控工具调用方式驱动嘉立创原生 `.eprj3` 闭环画板。

---

## 1. 启动入口（二选一）

```bash
# 方式 A：安装可编辑包后使用 console script
pip install -e . --no-build-isolation --no-deps   # 零第三方依赖，仅注册 CLI 入口
lceda-flow-mcp

# 方式 B：零安装直接用模块路径运行（推荐评委/离线演示）
python3 -m lceda_flow.mcp_server
```

> 提示：若在宿主配置中使用方式 B，请通过 `cwd` 指定本仓库目录，或将 `PYTHONPATH` 设为 `<REPO_ROOT>`。

---

## 2. 暴露工具一览（6 个）

| 工具名 | 作用 | 是否需要 `lceda-pro` | 典型应用场景 |
| --- | --- | :---: | --- |
| `lceda_doctor` | 探测本机 `lceda-pro` 版本与连通状态 | 是 | 首次建板前确认无头环境 |
| `lceda_list_cases` | 列出 `cases/` 内置可复现测试案例与路径 | 否 | 快速浏览模板或跑基准验证 |
| `lceda_preflight` | 执行 `board_spec.json` 校验、确定性 ERC 与立创实时库存/阻容参数核验（支持离线缓存） | 否 | 拦截缺货 C 编号、错参、漏接 CC 下拉 |
| `lceda_audit` | 执行四联检：Gerber 完整性、`.DRL` 禁孔区钻孔数、BOM（`.xlsx`）测试点剔除与库存、冷启动 DRC | 否 | 投板前离线审计已有制造包 |
| `lceda_build` | 全流程原生构建 `.eprj3` → 协商布线 → 覆铜 → 冷启动 DRC 清零 → 导出 Gerber/BOM/CPL/`.epro2`/PNG | 是 | 新板一键从零生成 |
| `lceda_patch` | 冻结未受影响网络走线与过孔，仅重布指定网络并重跑冷启动 DRC 与导出 | 是 | 局部换料/移测试点微创改板 |

---

## 3. 各客户端配置（复制即用）

请将以下示例中的 `<REPO_ROOT>` 替换为你本地克隆的 `lceda-native-flow` 绝对路径。

### 3.1 Claude Code

命令行一键注册（或写入项目根目录 `.mcp.json`）：

```bash
claude mcp add lceda-native-flow --env PYTHONPATH=<REPO_ROOT> -- python3 -m lceda_flow.mcp_server
```

`.mcp.json`（推荐提交到个人工作区）：

```json
{
  "mcpServers": {
    "lceda-native-flow": {
      "command": "python3",
      "args": ["-m", "lceda_flow.mcp_server"],
      "env": {
        "PYTHONPATH": "<REPO_ROOT>"
      }
    }
  }
}
```

### 3.2 Cursor

编辑 `.cursor/mcp.json`（项目级）或 `~/.cursor/mcp.json`（全局）：

```json
{
  "mcpServers": {
    "lceda-native-flow": {
      "command": "lceda-flow-mcp",
      "args": []
    }
  }
}
```

若未安装 console script，可改为 `"command": "python3"`、`"args": ["-m", "lceda_flow.mcp_server"]` 并配置 `"env": { "PYTHONPATH": "<REPO_ROOT>" }`。

### 3.3 OpenAI Codex CLI

编辑 `~/.codex/config.toml`：

```toml
[mcp_servers.lceda-native-flow]
command = "python3"
args = ["-m", "lceda_flow.mcp_server"]
cwd = "<REPO_ROOT>"
```

若已注册 `lceda-flow-mcp`，也可直接写 `command = "lceda-flow-mcp"`、`args = []`。

### 3.4 Antigravity

在 Antigravity 的 MCP 配置文件（`mcp_config.json`）中添加：

```json
{
  "mcpServers": {
    "lceda-native-flow": {
      "command": "python3",
      "args": ["-m", "lceda_flow.mcp_server"],
      "env": {
        "PYTHONPATH": "<REPO_ROOT>"
      }
    }
  }
}
```

### 3.5 OpenCode

编辑项目根目录 `opencode.json`（或全局 `~/.config/opencode/opencode.json`）：

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "lceda-native-flow": {
      "type": "local",
      "command": ["python3", "-m", "lceda_flow.mcp_server"],
      "enabled": true,
      "environment": {
        "PYTHONPATH": "<REPO_ROOT>"
      }
    }
  }
}
```

---

## 4. 一键冒烟自检（无需桌面客户端）

通过标准 `stdio` 发送 `initialize` + `tools/list`，验证 JSON-RPC 2.0 握手与 6 个工具注册：

```bash
python3 - <<'EOF'
import json, subprocess, sys

msgs = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2024-11-05", "capabilities": {},
        "clientInfo": {"name": "smoke", "version": "0.1.0"},
    }},
    {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
]
proc = subprocess.run(
    [sys.executable, "-m", "lceda_flow.mcp_server"],
    input="\n".join(json.dumps(m) for m in msgs) + "\n",
    capture_output=True, text=True, check=True,
)
for line in proc.stdout.splitlines():
    obj = json.loads(line)
    if obj.get("id") == 2:
        print("Registered MCP tools:", [t["name"] for t in obj["result"]["tools"]])
EOF
```

也可以直接运行 `python3 scripts/demo_tour.py --fast` 一并校验 `doctor`、单元测试、三重拦截、`SUMMARY.json`、Case 3 `.DRL` 实时审计与 MCP `tools/list`。

---

## 5. 与 Skill + `agent_loop.py` 的协同关系

- **MCP Server**（本页）：为任意 MCP 宿主提供结构化、可审计的确定性工具边界，防止大模型自由拼接 Shell 命令或绕过前置门禁。
- **Agent Skill**（[`skills/lceda-native-flow/SKILL.md`](../skills/lceda-native-flow/SKILL.md)）：注入五步 SOP 与领域规则（禁走 KiCad 中转、必跑 `preflight`、小改必走 `patch`）。
- **内置 Agent 闭环**（`lceda_flow/agent_loop.py`）：在无外部宿主环境下直接通过 OpenAI 兼容 API 完成 `自然语言 → board_spec.json → 门禁报错回喂自修复`。

三者共享同一套纯标准库门禁与 `lceda-pro` 原生执行内核，做到 **“换宿主不换质量，无 API Key 也能完整复现”**。
