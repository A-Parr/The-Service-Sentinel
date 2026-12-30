"""Optional integration example for an existing discord.py bot.
Copy into the monitored bot's code and start this loop once when it is ready;
replace readiness check with any app-specific health checks you need.
Do not execute as an independent monitor.
"""
import asyncio
import os
import aiohttp
from discord.ext import tasks

def attach_heartbeat(client):
    base = os.environ["SENTINEL_BASE_URL"].rstrip("/")
    secret = os.environ["HEARTBEAT_SECRET"]

    @tasks.loop(seconds=60)
    async def ping():
        if not client.is_ready() or client.user is None:
            return
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                async with session.post(f"{base}/heartbeat/{client.user.id}",
                                        headers={"Authorization": f"Bearer {secret}"},
                                        allow_redirects=False) as response:
                    if response.status != 204:
                        print(f"Sentinel heartbeat returned HTTP {response.status}")
        except (aiohttp.ClientError, asyncio.TimeoutError):
            print("Sentinel heartbeat failed; retrying next interval.")

    return ping  # In existing bot's ready hook: if not ping.is_running(): ping.start()
