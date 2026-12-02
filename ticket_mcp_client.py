import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def call_ticket_tool(tool_name: str, arguments: dict):
    server_file = Path(__file__).with_name("ticket_mcp_server.py")
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(server_file)],
    )

    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            listed = await session.list_tools()
            print("工具列表", [tool.name for tool in listed.tools])
            try:
                async with asyncio.timeout(3):
                    result = await session.call_tool(tool_name, arguments)
            except asyncio.TimeoutError:
                return {"ok": False, "data": None, "error": "MCP工单工具执行超时"}
            if result.isError:
                return {"ok": False, "data": None, "error": "MCP工单工具执行失败"}
            return result.structuredContent



def query_ticket_sync(ticket_id: str):
    if not isinstance(ticket_id, str):
        return {"ok": False, "data": None, "error": "工单编号必须是字符串"}

    return asyncio.run(call_ticket_tool("get_ticket", {"ticket_id": ticket_id}))


def list_tickets_sync(status: str):
    if not isinstance(status, str):
        return {"ok": False, "data": None, "error": "工单状态必须是字符串"}

    return asyncio.run(call_ticket_tool("list_tickets", {"status": status}))

if __name__ == "__main__":
    ticket_id = input("请输入工单编号：")
    ticket_result = query_ticket_sync(ticket_id)
    print("调用方收到", ticket_result)
