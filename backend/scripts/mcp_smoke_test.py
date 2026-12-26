"""Standalone Python MCP Streamable HTTP smoke-test client for Twiggy MCP.

Usage (PowerShell):
  $env:TWIGGY_MCP_URL="http://localhost:8000/mcp"
  $env:TWIGGY_BEARER_TOKEN="<token-from-/api/eval/token>"
  python scripts/mcp_smoke_test.py

By default this script is strictly READ-ONLY (lists tools + calls search_restaurants).
Pass --allow-mutate to also run a cart/preview/place/track demo order flow.
"""

import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client


def _print_result(title: str, result) -> dict:
    print(f"\n=== {title} ===")
    text = result.content[0].text if result.content and hasattr(result.content[0], "text") else "{}"
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = {"raw": text}
    print(json.dumps(parsed, indent=2)[:1500])
    return parsed


async def run_smoke_test(url: str, token: str, allow_mutate: bool) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    async with create_mcp_http_client(headers=headers) as http_client:
        async with streamable_http_client(url, http_client=http_client) as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                init = await session.initialize()
                print(f"Connected to: {init.serverInfo.name} v{init.serverInfo.version}")

                tools_result = await session.list_tools()
                names = [t.name for t in tools_result.tools]
                print(f"Discovered {len(names)} tools: {names}")

                search = _print_result(
                    "search_restaurants (read-only)",
                    await session.call_tool("search_restaurants", {"max_price": 350, "limit": 3}),
                )

                if not allow_mutate:
                    print("\nRead-only smoke test complete. Pass --allow-mutate to test cart & order tools.")
                    return

                restaurants = search.get("restaurants") or []
                if not restaurants or not restaurants[0].get("matching_dishes"):
                    print("\nNo safe dishes returned for mutation demo.")
                    return

                dish_id = restaurants[0]["matching_dishes"][0]["dish_id"]
                _print_result("add_to_cart", await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1}))
                _print_result("view_cart", await session.call_tool("view_cart", {}))
                preview = _print_result("preview_order", await session.call_tool("preview_order", {}))
                conf_id = preview.get("confirmation_id")
                if not conf_id:
                    print("\nPreview did not return confirmation_id; stopping.")
                    return

                if preview.get("requires_high_value_confirmation"):
                    print("\nOrder exceeds INR 2,000; skipping automatic placement in smoke test.")
                    return

                placed = _print_result("place_order", await session.call_tool("place_order", {"confirmation_id": conf_id}))
                order_id = placed.get("order_id")
                if order_id:
                    _print_result("track_order", await session.call_tool("track_order", {"order_id": order_id}))


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke-test Twiggy Remote MCP Server over Streamable HTTP.")
    parser.add_argument("--url", default=os.getenv("TWIGGY_MCP_URL", "http://localhost:8000/mcp"))
    parser.add_argument("--token", default=os.getenv("TWIGGY_BEARER_TOKEN", ""))
    parser.add_argument(
        "--allow-mutate",
        action="store_true",
        help="Explicitly allow mutating cart and placing a test order.",
    )
    args = parser.parse_args()

    if not args.token:
        print("Error: Provide --token or set TWIGGY_BEARER_TOKEN environment variable.", file=sys.stderr)
        raise SystemExit(2)

    asyncio.run(run_smoke_test(args.url, args.token, args.allow_mutate))


if __name__ == "__main__":
    main()

