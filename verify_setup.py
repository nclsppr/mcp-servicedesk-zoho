import asyncio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from sdp_client import ServiceDeskPlusClient
from config import Config

print("mcp ok", Server)
print("url", Config.SDP_BASE_URL, "type", Config.SDP_API_TYPE)

async def main():
    client = ServiceDeskPlusClient(api_type=Config.SDP_API_TYPE)
    ok = await client.authenticate()
    print("auth", ok)
    if not ok:
        raise SystemExit(1)
    result = await client.get_requests(limit=1)
    ticket = result["requests"][0]
    print("ticket", ticket["id"], ticket["subject"][:80])
    await client.close()

asyncio.run(main())
