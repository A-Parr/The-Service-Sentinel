# 🛡️ The Service Sentinel v1.0

A staff-only Discord service monitor for Mama Bear's Server. No bot-specific token sharing is required for Discord-presence monitoring.

## 1. Create the Discord application

1. Open https://discord.com/developers/applications and create **The Service Sentinel**.
2. Under Bot, create/reset the token and copy it directly into Railway's private variables. Never share it.
3. Enable both **Server Members Intent** and **Presence Intent**. Message Content Intent is not needed.
4. Use the installation/invite setup to add the bot to Mama Bear's Server. Include `bot` and `applications.commands`. Grant View Channels, Send Messages, Embed Links, and Read Message History. Administrator permission is not needed.
5. Create a text channel named `#sentinel-alerts`. Deny @everyone View Channel; explicitly grant the Amethyst Guardians and Sentinel access. Confirm no unrelated roles can view it.
6. Enable Discord Developer Mode to copy the server ID, Amethyst Guardians role ID, and channel ID.

## 2. Deploy to Railway

Extract the ZIP. Upload the extracted files to a new GitHub repository (include the Dockerfile and railway.json at its root). Connect the repository to a new Railway service. Add a persistent volume mounted at `/data` to preserve the SQLite database and keep one replica. Do not add a Railway health check unless using the optional /health endpoint below; the standard Discord bot requires no public domain.

Add these Railway service variables:

| Variable | Value |
|---|---|
| DISCORD_TOKEN | Token of The Service Sentinel only |
| GUILD_ID | Mama Bear's Server ID |
| STAFF_ROLE_ID | Amethyst Guardians role ID |
| ALERT_CHANNEL_ID | ID of your private #sentinel-alerts channel |
| DATABASE_PATH | /data/sentinel.sqlite3 |
| CHECK_INTERVAL_SECONDS | 60 |
| OFFLINE_CONFIRMATIONS | 2 |
| HEARTBEAT_TIMEOUT_SECONDS | 180 |

The last four have defaults. Administrators are always authorized. If STAFF_ROLE_ID is absent, only administrators can use commands. The Dockerfile starts the bot automatically. No start command override needed. Check the logs for "Connected as".

## 3. Register your bots

Run /sentinel test in Discord. It should send a notification to your private alert channel. Then run /sentinel add, choose the bot in the member picker and leave mode at Discord presence (the default). An optional label overrides its display name.

Repeat for each bot you actually have installed, e.g. Bear's Breather, Mama Bear's Heartbeat, Mama Bear's Coping Toolbox, Familiar Sanctuary, Starlight Post Office, Chat Reviver, Amethyst Guardians, Partnership Pavilion, Amethyst Shield, Amethyst Treasure Chest, Word Garden, Guardian's Bell, Amethyst Watchtower, Help Desk, Birthday Burrow and Role Boutique. No hardcoded bot IDs. The Sentinel cannot monitor itself as a registered service.

Use /sentinel status to verify registration. IDs shown there can be copied into other commands. The first stable result normally arrives after two checks. An offline alert is sent after two consecutive offline observations; a direct recovery after two consecutive online observations.

## Commands

All commands are staff-only; responses are private (ephemeral).

| Command | Options | Purpose |
|---|---|---|
| /sentinel add | member, mode (optional), label (optional) | Register a bot |
| /sentinel remove | bot_id | Stop monitoring; retain historical events |
| /sentinel status | page (optional) | View live dashboard, 10 bots/page |
| /sentinel inspect | bot_id | View status, last check, uptime, heartbeat |
| /sentinel uptime | bot_id (optional), page (optional) | Recorded uptime and downtime |
| /sentinel history | bot_id (optional) | Latest 15 status transitions |
| /sentinel maintenance | bot_id, enabled | Turn planned-maintenance alert suppression on/off |
| /sentinel refresh | none | Request a fresh sample (rate limited) |
| /sentinel test | none | Send a sample staff alert |
| /sentinel settings | channel (optional) | Show configuration or select a new private channel (admin only) |

## Optional application heartbeat

Presence tells you if a bot appears connected to Discord. It cannot confirm individual commands, databases, or background tasks are working. Invisible bots appear offline. Missing/unavailable member data is marked unknown. Use heartbeat mode for more meaningful application checks.

1. Create a long random secret (at least 24 characters, ideally 32+); set HEARTBEAT_SECRET in Sentinel and the monitored application's private variables.
2. Enable a public HTTPS Railway domain on Sentinel (or a secure private network endpoint accessible to the other application). Do not include the secret in any URL.
3. Register the monitored bot with /sentinel add and select Application heartbeat. If already registered in presence mode, remove it first (uptime counters reset when re-registered; history remains).
4. Set SENTINEL_BASE_URL in that application to the Sentinel HTTPS domain. Integrate the supplied example heartbeat loop into the application's actual health/ready lifecycle. Do not run it as an independent always-on process.
5. POST /heartbeat/BOT_ID with Authorization: Bearer SECRET every 60 seconds; a successful request returns 204. Expired heartbeats mark the service offline after the configured timeout and confirmation count.

The secret is shared across heartbeat services; use this only for your own trusted bots. A compromised secret could spoof heartbeat status for any registered heartbeat bot; rotate it across participating services if exposed. Heartbeat mode does not separately check Discord presence. Integrate meaningful app-level readiness checks rather than merely sending a timer ping.

## Optional monitoring of Sentinel itself

An offline Sentinel cannot send its own notifications. Use an independent dead-man's-switch uptime service and configure WATCHDOG_URL to the trusted HTTPS check-in URL it gives you. Sentinel pings it after a successful monitoring cycle. Configure the external service to notify you when pings stop (allow several minutes of grace). Public HTTP GET /health returns 200 only when Discord is ready and monitoring is recent; otherwise 503. You can set a Railway or independent HTTP probe to /health, but an external service is necessary to notify you if Railway or Sentinel is completely down. Railway deployment state is not queried directly in v1.0.

## Important operational notes

- Presence monitoring relies on Discord's privileged presence and member intents; use normal online/idle/DND presence on monitored bots.
- The uptime figure is based on stable observed samples, not exact outage timestamps or SLA-grade accounting. Unknown intervals, uncertain transitions, monitoring gaps, maintenance and restart gaps are excluded.
- Maintenance mode records changes without notifications; ending it sends a current-status summary.
- Alerts use the configured private channel. The bot logs delivery failures; there is no persistent alert retry queue in v1.0. Use the history command to recover missed transitions.
- No member message content, personal health data, or bot tokens other than Sentinel's own token are collected.
- Back up the persistent volume periodically; deleting the volume destroys monitoring data.
- This package has been checked using unit tests and local command-registration import, not deployed or tested with your Discord server's real credentials.

## Local tests

Install dependencies and execute:
`python -m unittest discover -s tests -v`

To run locally, set the required environment variables, optionally choose DATABASE_PATH=./sentinel.sqlite3, and run `python bot.py`.
