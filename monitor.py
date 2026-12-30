"""Pure monitoring logic, shared by the bot and unit tests."""
import sqlite3
import time

VALID = ("online", "offline", "unknown")


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS bots (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL,
            created REAL NOT NULL, heartbeat REAL, state TEXT NOT NULL DEFAULT 'unknown',
            candidate TEXT, streak INTEGER NOT NULL DEFAULT 0,
            changed REAL, checked REAL, online_seconds REAL NOT NULL DEFAULT 0,
            offline_seconds REAL NOT NULL DEFAULT 0, maintenance INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL, name TEXT NOT NULL,
            state TEXT NOT NULL, previous TEXT NOT NULL, at REAL NOT NULL, maintenance INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        self.db.commit()

    def add(self, bot_id, name, mode, now=None):
        self.db.execute("INSERT INTO bots(id,name,mode,created) VALUES(?,?,?,?)",
                        (bot_id, name, mode, time.time() if now is None else now))
        self.db.commit()

    def get(self, bot_id):
        return self.db.execute("SELECT * FROM bots WHERE id=?", (bot_id,)).fetchone()

    def all(self):
        return self.db.execute("SELECT * FROM bots ORDER BY name COLLATE NOCASE").fetchall()

    def remove(self, bot_id):
        self.db.execute("DELETE FROM bots WHERE id=?", (bot_id,))
        self.db.commit()

    def maintenance(self, bot_id, enabled):
        self.db.execute("UPDATE bots SET maintenance=?,checked=NULL,candidate=NULL,streak=0 WHERE id=?", (int(enabled), bot_id))
        self.db.commit()

    def heartbeat(self, bot_id, now):
        cur = self.db.execute("UPDATE bots SET heartbeat=? WHERE id=? AND mode='heartbeat'", (now, bot_id))
        self.db.commit()
        return cur.rowcount == 1

    def set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, value))
        self.db.commit()

    def setting(self, key):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def history(self, bot_id=None, limit=15):
        if bot_id:
            return self.db.execute("SELECT * FROM events WHERE bot_id=? ORDER BY seq DESC LIMIT ?", (bot_id, limit)).fetchall()
        return self.db.execute("SELECT * FROM events ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()

    def reset_samples(self):
        # Never attribute an unobserved restart gap to either uptime or downtime.
        self.db.execute("UPDATE bots SET checked=NULL,candidate=NULL,streak=0")
        self.db.commit()

    def observe(self, bot_id, observation, now, interval, confirmations=2):
        assert observation in VALID
        r = self.get(bot_id)
        if not r:
            return None
        old = r["state"]
        streak = r["streak"] + 1 if r["candidate"] == observation else 1
        new = observation if observation == "unknown" or streak >= confirmations else old
        elapsed = now - r["checked"] if r["checked"] is not None else 0
        # Count only continuously observed, agreeing samples; pending/unknown/maintenance gaps excluded.
        counted = elapsed if (0 <= elapsed <= interval * 1.5 and old == observation
                              and r["candidate"] == observation and not r["maintenance"]) else 0
        online = counted if old == "online" else 0
        offline = counted if old == "offline" else 0
        self.db.execute("""UPDATE bots SET state=?,candidate=?,streak=?,checked=?,
             changed=?,online_seconds=online_seconds+?,offline_seconds=offline_seconds+? WHERE id=?""",
             (new, observation, streak, now, now if old != new else r["changed"], online, offline, bot_id))
        if old != new:
            self.db.execute("INSERT INTO events(bot_id,name,state,previous,at,maintenance) VALUES(?,?,?,?,?,?)",
                            (bot_id,r["name"],new,old,now,r["maintenance"]))
        self.db.commit()
        return (old, new) if old != new else None


def heartbeat_status(row, now, timeout):
    if row["heartbeat"] is None:
        return "unknown" if now - row["created"] < timeout else "offline"
    return "online" if now - row["heartbeat"] <= timeout else "offline"


def percent(row):
    total = row["online_seconds"] + row["offline_seconds"]
    return f'{100*row["online_seconds"]/total:.2f}%' if total else "Not enough data"
