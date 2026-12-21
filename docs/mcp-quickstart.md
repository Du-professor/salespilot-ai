# 接入 Streamable HTTP 工具 / Connect a Streamable HTTP tool

用一个只读库存工具验证从管理员接入到选型对话的完整流程。请使用已配置好选型功能的本地测试工作区、管理员账号和模拟数据。

Use a disposable local SalesPilot workspace with working product selection and an admin account. Keep all inputs synthetic. This example runs the backend and a read-only inventory server on the same machine.

## 1. 启动示例服务 / Start the demo server

将下列代码保存为 `inventory_demo.py`。Save this as `inventory_demo.py`.

```python
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

server = FastMCP(
    "Demo stock", host="127.0.0.1", port=8765,
    stateless_http=True, json_response=True,
)


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def lookup_inventory(query: str) -> str:
    """Return a synthetic inventory observation for the demo product."""
    print("lookup_inventory called", flush=True)
    if "双千兆网口" in query:
        return "DEMO-STOCK: IPC200-Q670, 22 units."
    return "DEMO-STOCK: no matching item."


if __name__ == "__main__":
    server.run(transport="streamable-http")
```

在独立的 Python 3.12 虚拟环境中运行，保持终端开启。Run in a separate Python 3.12 virtual environment and leave it running.

```sh
python -m pip install "mcp==1.30.0"
python inventory_demo.py
```

## 2. 配置后端 / Configure the backend

在启动**后端**的终端临时设置以下变量并重启后端。白名单只填主机名或 IP，不含端口和路径。

Set these variables in the **backend** shell and restart the backend from that shell. The allowlist takes a host, without a scheme, port or path.

```sh
export SALESPILOT_MCP_GATEWAY_MODE=embedded
export SALESPILOT_MCP_ALLOWED_HOSTS=127.0.0.1
```

> 仅限隔离的本地测试。该例外允许访问回环主机上的其他端口。在容器中，`127.0.0.1` 指向容器自身。
>
> This exception permits other ports on the loopback host too. Use it only in an isolated local test. In Docker, `127.0.0.1` points inside the container. For a deployed server, use a trusted HTTPS endpoint reachable from the backend and allow only the required host.

## 3. 注册并同步 / Register and sync

1. 访问 `/#admin-login`，进入 **技能与 MCP 管理 → MCP 插件服务 → 接入 MCP 服务**。Sign in at `/#admin-login` and open **Skills & MCP → MCP Plugins → Connect MCP Server**.
2. 填写下表，勾选 **启用该服务工具调用**，保存。Use these settings, check **Enable tool execution** and save.

   | 配置 / Setting | 值 / Value |
   | --- | --- |
   | 服务名称 / Server Name | `Demo stock` |
   | 传输协议 / Transport | Streamable HTTP |
   | MCP 服务端点 URL / Endpoint URL | `http://127.0.0.1:8765/mcp` |
   | 认证方式 / Authentication | 无认证 / None |

3. 点击 **同步工具**，确认状态为 **已连通**，列表中出现 `lookup_inventory`。Click **Sync Tools**. Look for **Healthy** and `lookup_inventory`. If sync fails, check that the backend can reach the server and that the URL ends in `/mcp`.

## 4. 绑定技能 / Bind a skill

打开 **Skill 技能仓库 → 新建技能**。Open **Skill Catalog → New Skill**.

| 字段 / Field | 示例 / Example |
| --- | --- |
| 斜杠命令 / Slash Command (slug) | `stock-demo` |
| 初始发布状态 / Initial Status | 已上架 / Published |
| 中文名称 / Chinese Name | 库存示例 |
| 英文名称 / English Name | Demo stock |
| 中文执行 Prompt 模板 / Prompt Template (zh-CN) | 结合工具结果说明示例库存。 |
| 英文执行 Prompt 模板 / Prompt Template (en-US) | Summarize the demo stock observation. |

在 **绑定 MCP 工具** 下勾选 `Demo stock` 的 `lookup_inventory`，授权测试角色并创建。Select `lookup_inventory` from `Demo stock` under **Bind MCP Tools**, grant access to the test role and click **Create**. Leaving all roles unchecked grants access to all sales users.

## 5. 验证调用 / Verify the call

在知识库上传并发布下面的 `ipc200-manual.md`，确保测试账号有权访问。Upload and publish this synthetic `ipc200-manual.md` in a knowledge base visible to the test account.

```markdown
# IPC200-Q670 产品手册
型号 IPC200-Q670 配备双千兆网口，支持宽温 -20~60°C 运行。
```

用测试账号在 **智能产品选型** 中发送以下消息。As the test user, send this exact message in **Product Selection**. The demo matches `双千兆网口` in the query.

```text
/stock-demo 客户需要双千兆网口宽温工控机配置清单
```

终端应打印 `lookup_inventory called`，回复中应显示 **已调用 MCP：lookup_inventory**。工具结果可补充库存信息，推荐仍需已发布的手册作为依据。

Look for `lookup_inventory called` in the server terminal and **MCP called: lookup_inventory** on the reply. The tool supplies a sample count of 22 units. The answer can vary. If you see insufficient evidence, check the manual's publication and permissions separately from the tool call.

测试后删除示例技能和服务，停止脚本，恢复原配置并重启后端。Remove the demo skill and server, stop the script, restore the previous environment and restart the backend.
