"""Twiggy Remote MCP Server package (Phase 2).

Exposes the existing Phase 1 commerce services over Streamable HTTP at /mcp
with JWT bearer authentication.
"""

from app.mcp.server import create_mcp_app, mcp_server, mcp_session_manager

__all__ = ["mcp_server", "mcp_session_manager", "create_mcp_app"]

