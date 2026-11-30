from mcp.server.fastmcp import FastMCP
from typing import Any
from tools import get_ticket, list_tickets

server = FastMCP("support-tickets")


@server.tool(name="get_ticket", structured_output=True)
def lookup_ticket(ticket_id: str) -> dict[str, Any]:
    """按编号查询一条虚构工单。"""
    return get_ticket(ticket_id)
@server.tool(name="list_tickets", structured_output=True)
def lookup_tickets_by_status(status: str) -> dict[str, Any]:
    """按状态筛选虚构工单。"""
    return list_tickets(status)
if __name__ == "__main__":
    server.run(transport="stdio")