import asyncio
import hmac
import logging
import os
import time
from pathlib import Path

import aiohttp
from aiohttp import web
import discord
from discord import app_commands
from discord.ext import commands, tasks

from monitor import Store, heartbeat_status, percent

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("sentinel")

TOKEN = os.environ.get("DISCORD_TOKEN", "")
GUILD_ID = int(os.environ.get("GUILD_ID", "0"))
STAFF_ROLE_ID = int(os.environ.get("STAFF_ROLE_ID", "0"))
OWNER_USER_ID = int(os.environ.get("OWNER_USER_ID", "0"))
ALERT_CHANNEL_ID = os.environ.get("ALERT_CHANNEL_ID", "")
INTERVAL = max(15, int(os.environ.get("CHECK_INTERVAL_SECONDS", "60")))
TIMEOUT = max(INTERVAL * 2, int(os.environ.get("HEARTBEAT_TIMEOUT_SECONDS", "180")))
CONFIRMATIONS = max(2, int(os.environ.get("OFFLINE_CONFIRMATIONS", "2")))
SECRET = os.environ.get("HEARTBEAT_SECRET", "")
WATCHDOG = os.environ.get("WATCHDOG_URL", "")
PORT = int(os.environ.get("PORT", "8080"))
PATH = os.environ.get("DATABASE_PATH", "/data/sentinel.sqlite3")
GUILD = discord.Object(id=GUILD_ID)
PURPLE = 0x9270CA
ICONS = {"online": "🟢", "offline": "🔴", "unknown": "⚪"}
NO_MENTIONS = discord.AllowedMentions.none()

def stamp(value):
    return f"<t:{int(value)}:R>" if value is not None else "Never"

def name(row):
    return discord.utils.escape_markdown(row["name"])

def status(row):
    text = f'{ICONS[row["state"]]} {row["state"].title()}'
    if row["maintenance"]:
        text += " · 🔧 Maintenance"
    return text

def embed(title, description="", color=PURPLE):
    e = discord.Embed(title=title, description=description, color=color)
    e.set_footer(text="The Service Sentinel • Mama Bear's Server")
    return e

class Sentinel(commands.Bot):
    async def setup_hook(self):
        Path(PATH).parent.mkdir(parents=True, exist_ok=True)
        self.store = Store(PATH)
        self.store.reset_samples()
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        self.tree.add_command(group, guild=GUILD)
        await self.tree.sync(guild=GUILD)
        app = web.Application(client_max_size=1024)
        app.router.add_get("/health", self.health)
        app.router.add_post("/heartbeat/{bot_id}", self.receive_heartbeat)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", PORT).start()
        self.last_poll = None
        self.poll_lock = asyncio.Lock()
        self.monitor.start()

    async def on_ready(self):
        log.info("Connected as %s; monitoring guild %s", self.user, GUILD_ID)

    async def health(self, request):
        healthy = self.is_ready() and self.last_poll is not None and time.time()-self.last_poll < INTERVAL*3
        return web.json_response({"ok": healthy}, status=200 if healthy else 503)

    async def receive_heartbeat(self, request):
        supplied = request.headers.get("Authorization", "")
        if not SECRET or len(SECRET) < 24 or not hmac.compare_digest(supplied, "Bearer " + SECRET):
            return web.Response(status=401)
        if not self.store.heartbeat(request.match_info["bot_id"], time.time()):
            return web.Response(status=404)
        return web.Response(status=204)

    async def alert(self, e):
        cid = self.store.setting("alert_channel") or ALERT_CHANNEL_ID
        if not cid:
            log.warning("No alert channel configured")
            return False
        try:
            channel = self.get_channel(int(cid)) or await self.fetch_channel(int(cid))
            if (not isinstance(channel, discord.TextChannel) or channel.guild.id != GUILD_ID
                    or channel.permissions_for(channel.guild.default_role).view_channel):
                raise ValueError("Alert channel must be a private text channel in the configured server.")
            await channel.send(embed=e, allowed_mentions=NO_MENTIONS)
            return True
        except (discord.HTTPException, ValueError):
            log.exception("Could not send notification")
            return False

    async def sample(self):
        async with self.poll_lock:
            if self.last_poll and time.time()-self.last_poll < INTERVAL/2:
                return True
            guild = self.get_guild(GUILD_ID)
            if not self.is_ready() or not guild or guild.unavailable:
                return False
            now = time.time()
            for row in self.store.all():
                if row["mode"] == "heartbeat":
                    obs = heartbeat_status(row, now, TIMEOUT)
                else:
                    member = guild.get_member(int(row["id"]))
                    obs = ("unknown" if not member else
                           "offline" if member.status == discord.Status.offline else "online")
                transition = self.store.observe(row["id"], obs, now, INTERVAL, CONFIRMATIONS)
                if transition and not row["maintenance"]:
                    old, new = transition
                    label = name(row)
                    if new == "offline":
                        await self.alert(embed("🔴 Service interruption", f"**{label}** is reporting offline.\nDetection: {row['mode']}\nDetected: {stamp(now)}", 0xCC4B62))
                    elif new == "online" and old == "offline":
                        await self.alert(embed("🟢 Service restored", f"**{label}** has returned online.\nDetected: {stamp(now)}", 0x46A879))
                    elif new == "unknown" and old != "unknown":
                        await self.alert(embed("⚪ Monitoring unavailable", f"**{label}** cannot currently be observed. Check membership, presence intents and connectivity."))
            self.last_poll = time.time()
            if WATCHDOG:
                try:
                    async with self.session.get(WATCHDOG, allow_redirects=False) as res:
                        if not 200 <= res.status < 300:
                            log.warning("Independent watchdog returned HTTP %s", res.status)
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    log.warning("Independent watchdog ping failed")
            return True

    @tasks.loop(seconds=INTERVAL)
    async def monitor(self):
        try:
            await self.sample()
        except Exception:
            log.exception("Monitoring cycle failed; retrying next cycle")

    @monitor.before_loop
    async def before_monitor(self):
        await self.wait_until_ready()
        guild = self.get_guild(GUILD_ID)
        if guild and not guild.chunked:
            try:
                await guild.chunk(cache=True)
            except (discord.HTTPException, asyncio.TimeoutError):
                log.warning("Member cache not fully populated")

    async def close(self):
        self.monitor.cancel()
        if hasattr(self, "runner"):
            await self.runner.cleanup()
        if hasattr(self, "session"):
            await self.session.close()
        if hasattr(self, "store"):
            self.store.db.close()
        await super().close()

intents = discord.Intents.default()
intents.members = True
intents.presences = True
bot = Sentinel(command_prefix=commands.when_mentioned, intents=intents, allowed_mentions=NO_MENTIONS)

class StaffGroup(app_commands.Group):
    async def interaction_check(self, interaction):
        member = interaction.user
        if interaction.guild_id != GUILD_ID:
            await interaction.response.send_message("This command is restricted to the configured server.", ephemeral=True)
            return False
        is_member = isinstance(member, discord.Member)
        is_owner = interaction.guild is not None and interaction.guild.owner_id == member.id
        is_admin = interaction.permissions.administrator or (is_member and member.guild_permissions.administrator)
        has_staff_role = is_member and STAFF_ROLE_ID != 0 and any(r.id == STAFF_ROLE_ID for r in member.roles)
        is_authorized_user = OWNER_USER_ID != 0 and member.id == OWNER_USER_ID
        allowed = is_owner or is_admin or has_staff_role or is_authorized_user
        if not allowed:
            log.info("Sentinel authorization denied: member=%s owner=%s admin=%s staff_role=%s authorized_user=%s",
                     is_member, is_owner, is_admin, has_staff_role, is_authorized_user)
            await interaction.response.send_message("This command is restricted to authorized staff.", ephemeral=True)
        return bool(allowed)

    async def on_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure) and interaction.response.is_done():
            return
        log.error("Slash command error: %s", type(error).__name__)
        message = "The command couldn't be completed. Check the bot's Railway logs."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

group = StaffGroup(name="sentinel", description="Monitor Mama Bear's custom services.")

async def respond(interaction, message=None, e=None):
    kwargs = {"ephemeral": True, "allowed_mentions": NO_MENTIONS}
    if message is not None:
        kwargs["content"] = message
    if e is not None:
        kwargs["embed"] = e
    if interaction.response.is_done():
        await interaction.followup.send(**kwargs)
    else:
        await interaction.response.send_message(**kwargs)

@group.command(name="add", description="Register a bot in this server.")
@app_commands.choices(mode=[app_commands.Choice(name="Discord presence (no code changes)",value="presence"),
                           app_commands.Choice(name="Application heartbeat (code changes)",value="heartbeat")])
async def add(interaction: discord.Interaction, member: discord.Member, mode: app_commands.Choice[str] = None, label: str = None):
    bid = str(member.id)
    method = mode.value if mode else "presence"
    if not member.bot or member.id == bot.user.id:
        return await respond(interaction,"Select another Discord bot, not a human or Sentinel itself.")
    if bot.store.get(bid):
        return await respond(interaction,"This bot is already registered. Remove and re-add to change its monitoring method.")
    if method == "heartbeat" and len(SECRET) < 24:
        return await respond(interaction,"Configure HEARTBEAT_SECRET in Railway before registering heartbeat services.")
    bot.store.add(bid, (label or member.display_name)[:80], method)
    await respond(interaction, f"✅ Registered **{discord.utils.escape_markdown((label or member.display_name)[:80])}** using {method}. First checks will run automatically.")

@group.command(name="remove", description="Stop monitoring a bot; historical events are retained.")
async def remove(interaction: discord.Interaction, bot_id: str):
    if not bot.store.get(bot_id):
        return await respond(interaction,"That bot ID is not registered.")
    bot.store.remove(bot_id)
    await respond(interaction,"Removed from monitoring. Previous outage records remain in history.")

@group.command(name="status", description="Display the dashboard (ten services per page).")
async def dashboard(interaction: discord.Interaction, page: app_commands.Range[int,1,1000] = 1):
    rows = bot.store.all()
    pages = max(1,(len(rows)+9)//10)
    if page > pages:
        return await respond(interaction,f"Choose a page from 1 to {pages}.")
    counts = {s:sum(r["state"]==s for r in rows) for s in ICONS}
    e = embed("🛡️ Service Sentinel Dashboard",
              f"**{len(rows)} monitored** · 🟢 {counts['online']} · 🔴 {counts['offline']} · ⚪ {counts['unknown']}\nLast successful check: {stamp(bot.last_poll)}\nPage {page}/{pages}")
    for r in rows[(page-1)*10:page*10]:
        e.add_field(name=name(r), value=f"{status(r)} · {r['mode']}\nID: `{r['id']}`", inline=False)
    if not rows:
        e.add_field(name="Get started",value="Use /sentinel add to register your first bot.")
    await respond(interaction,e=e)

@group.command(name="inspect", description="Inspect a monitored bot.")
async def inspect(interaction: discord.Interaction, bot_id: str):
    r = bot.store.get(bot_id)
    if not r:
        return await respond(interaction,"Bot ID not found.")
    e = embed(f"🔎 {name(r)}", f"{status(r)}\nMethod: {r['mode']}\nID: `{r['id']}`")
    e.add_field(name="Last checked",value=stamp(r["checked"]))
    e.add_field(name="Status changed",value=stamp(r["changed"]))
    e.add_field(name="Recorded uptime",value=percent(r))
    if r["mode"] == "heartbeat":
        e.add_field(name="Last heartbeat",value=stamp(r["heartbeat"]))
    await respond(interaction,e=e)

@group.command(name="uptime",description="Show sampled uptime, excluding monitoring gaps and maintenance.")
async def uptime(interaction: discord.Interaction, bot_id: str = None, page: app_commands.Range[int,1,1000]=1):
    rows = [bot.store.get(bot_id)] if bot_id else bot.store.all()
    if bot_id and rows[0] is None:
        return await respond(interaction,"Bot ID not found.")
    pages = max(1,(len(rows)+9)//10)
    if page > pages:
        return await respond(interaction,f"Choose a page from 1 to {pages}.")
    e = embed("📈 Recorded uptime",f"Observed stable intervals only; not a guaranteed SLA. Page {page}/{pages}")
    for r in rows[(page-1)*10:page*10]:
        e.add_field(name=name(r), value=f"**{percent(r)}** · online {r['online_seconds']/3600:.2f}h · offline {r['offline_seconds']/3600:.2f}h",inline=False)
    await respond(interaction,e=e)

@group.command(name="history", description="View the most recent status changes.")
async def history(interaction: discord.Interaction, bot_id: str = None):
    records = bot.store.history(bot_id)
    lines = [f"{ICONS[r['state']]} **{name(r)}**: {r['previous']} → {r['state']} · {stamp(r['at'])}" + (" (maintenance)" if r["maintenance"] else "") for r in records]
    await respond(interaction,e=embed("📜 Recent service history","\n".join(lines) or "No status changes recorded."))

@group.command(name="maintenance",description="Suppress outage and recovery alerts during planned work.")
async def maintenance(interaction: discord.Interaction, bot_id: str, enabled: bool):
    r = bot.store.get(bot_id)
    if not r:
        return await respond(interaction,"Bot ID not found.")
    bot.store.maintenance(bot_id,enabled)
    sent = await bot.alert(embed("🔧 Maintenance " + ("started" if enabled else "ended"), f"**{name(r)}**\nCurrent status: {status(bot.store.get(bot_id))}"))
    await respond(interaction,f"Maintenance {'enabled' if enabled else 'disabled'}." + ("" if sent else " Alert channel notification could not be sent."))

@group.command(name="refresh",description="Trigger a monitoring check.")
async def refresh(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    if bot.last_poll and time.time()-bot.last_poll < INTERVAL/2:
        return await respond(interaction,"A check ran recently. Please wait before refreshing to avoid duplicate confirmation.")
    ok = await bot.sample()
    await respond(interaction,"✅ Check completed." if ok else "Discord connection or guild unavailable.")

@group.command(name="test",description="Send a test notification to the alert channel.")
async def test(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    sent = await bot.alert(embed("🔔 Sentinel test","The notification channel is configured and working."))
    await respond(interaction,"✅ Test delivered." if sent else "Delivery failed. Check the alert channel and permissions.")

@group.command(name="settings",description="Display settings or select a new staff-only alert channel.")
async def settings(interaction: discord.Interaction, channel: discord.TextChannel = None):
    if channel:
        if not interaction.user.guild_permissions.administrator:
            return await respond(interaction,"Only administrators can change the alert channel.")
        if channel.permissions_for(interaction.guild.default_role).view_channel:
            return await respond(interaction,"Choose a channel hidden from @everyone.")
        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return await respond(interaction,"Sentinel needs View Channel, Send Messages, and Embed Links in that channel.")
        bot.store.set("alert_channel",str(channel.id))
    cid=bot.store.setting("alert_channel") or ALERT_CHANNEL_ID
    await respond(interaction,e=embed("⚙️ Sentinel Settings",
        f"Alert channel: {f'<#{cid}>' if cid else 'Not configured'}\nStaff role: {f'<@&{STAFF_ROLE_ID}>' if STAFF_ROLE_ID else 'Administrators only'}\nCheck interval: {INTERVAL}s\nConsecutive confirmations: {CONFIRMATIONS}\nHeartbeat timeout: {TIMEOUT}s\nExternal watchdog: {'configured' if WATCHDOG else 'not configured'}"))

if __name__ == "__main__":
    if not TOKEN or not GUILD_ID:
        raise SystemExit("Set DISCORD_TOKEN and GUILD_ID in Railway variables.")
    bot.run(TOKEN, log_handler=None)
