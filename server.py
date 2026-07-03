#!/usr/bin/env python3
"""Evite Local — a private, self-hosted invitations app.

Zero third-party dependencies: Python stdlib HTTP server + SQLite.
Run `python3 server.py` and open http://127.0.0.1:8637

Architecture mirrors Evite's service decomposition as modules of one process:
  - events    (invitation lifecycle)
  - guests    (guest list + per-guest invite tokens)
  - rsvps     (responses, party size, messages)
  - comments  (guest/host message wall)
  - items     ("what to bring" signup list)
  - activity  (host-facing notification feed, replaces email notifications)
"""

import csv
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR = os.environ.get("EVITE_LOCAL_DATA", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "evite-local.db")
HOST = os.environ.get("EVITE_LOCAL_HOST", "127.0.0.1")
PORT = int(os.environ.get("EVITE_LOCAL_PORT", "8637"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    host_name TEXT NOT NULL DEFAULT '',
    template_id TEXT NOT NULL DEFAULT 'confetti',
    starts_at TEXT NOT NULL DEFAULT '',
    ends_at TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    capacity INTEGER NOT NULL DEFAULT 0,
    rsvp_deadline TEXT NOT NULL DEFAULT '',
    allow_plus_ones INTEGER NOT NULL DEFAULT 1,
    allow_maybe INTEGER NOT NULL DEFAULT 1,
    open_invite INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    token TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    invited_at TEXT NOT NULL,
    viewed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS rsvps (
    guest_id INTEGER PRIMARY KEY REFERENCES guests(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('yes','no','maybe')),
    party_size INTEGER NOT NULL DEFAULT 1,
    message TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    guest_id INTEGER REFERENCES guests(id) ON DELETE CASCADE,
    author_name TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS item_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    guest_id INTEGER NOT NULL REFERENCES guests(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL DEFAULT 1,
    UNIQUE (item_id, guest_id)
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    guest_id INTEGER REFERENCES guests(id) ON DELETE CASCADE,
    token TEXT UNIQUE NOT NULL,
    author_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    data BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

# Card designs are pure CSS metadata — no image assets, nothing fetched.
TEMPLATES = [
    {"id": "confetti", "name": "Confetti Pop", "category": "Birthday",
     "bg": "linear-gradient(135deg,#7f5af0 0%,#e45858 100%)", "accent": "#fff8e7", "emoji": "🎉"},
    {"id": "balloons", "name": "Up & Away", "category": "Birthday",
     "bg": "linear-gradient(160deg,#2cb1bc 0%,#14919b 60%,#0b525b 100%)", "accent": "#e0fbfc", "emoji": "🎈"},
    {"id": "candles", "name": "Make a Wish", "category": "Birthday",
     "bg": "linear-gradient(135deg,#f6d365 0%,#fda085 100%)", "accent": "#5b2333", "emoji": "🎂"},
    {"id": "dinner", "name": "Candlelight", "category": "Dinner",
     "bg": "linear-gradient(150deg,#232526 0%,#414345 100%)", "accent": "#f5d491", "emoji": "🍷"},
    {"id": "brunch", "name": "Sunday Brunch", "category": "Dinner",
     "bg": "linear-gradient(135deg,#fddb92 0%,#d1fdff 100%)", "accent": "#7a4419", "emoji": "🥞"},
    {"id": "bbq", "name": "Backyard BBQ", "category": "BBQ",
     "bg": "linear-gradient(140deg,#c94b4b 0%,#4b134f 100%)", "accent": "#ffe8d6", "emoji": "🍔"},
    {"id": "gamenight", "name": "Game Night", "category": "Game Night",
     "bg": "linear-gradient(135deg,#0f2027 0%,#203a43 50%,#2c5364 100%)", "accent": "#9ef01a", "emoji": "🎲"},
    {"id": "movienight", "name": "Movie Night", "category": "Game Night",
     "bg": "linear-gradient(135deg,#1a1a2e 0%,#16213e 60%,#0f3460 100%)", "accent": "#e94560", "emoji": "🍿"},
    {"id": "babyshower", "name": "Little One", "category": "Baby Shower",
     "bg": "linear-gradient(135deg,#a1c4fd 0%,#c2e9fb 100%)", "accent": "#274060", "emoji": "🍼"},
    {"id": "wedding", "name": "Ever After", "category": "Wedding",
     "bg": "linear-gradient(135deg,#fdfcfb 0%,#e2d1c3 100%)", "accent": "#6b4f3a", "emoji": "💍"},
    {"id": "holiday", "name": "Fireside", "category": "Holiday",
     "bg": "linear-gradient(140deg,#134e5e 0%,#71b280 100%)", "accent": "#fff3d6", "emoji": "🎄"},
    {"id": "fiesta", "name": "Fiesta", "category": "Party",
     "bg": "linear-gradient(120deg,#f83600 0%,#f9d423 100%)", "accent": "#3d0814", "emoji": "🪅"},
    {"id": "picnic", "name": "Park Picnic", "category": "Party",
     "bg": "linear-gradient(135deg,#56ab2f 0%,#a8e063 100%)", "accent": "#1e3f0f", "emoji": "🧺"},
    {"id": "classic", "name": "Classic Ivory", "category": "Formal",
     "bg": "linear-gradient(135deg,#f8f6f0 0%,#e8e2d4 100%)", "accent": "#2f2a24", "emoji": "✉️"},
]
TEMPLATE_IDS = {t["id"] for t in TEMPLATES}

_local = threading.local()


def db():
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        _local.conn = conn
    return conn


def rollback_if_dirty():
    """A handler that raises mid-write leaves an open transaction on this
    thread's connection, which would lock out every other request thread."""
    conn = getattr(_local, "conn", None)
    if conn is not None and conn.in_transaction:
        conn.rollback()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_token(nbytes=9):
    return secrets.token_urlsafe(nbytes)


def record_activity(event_id, kind, detail):
    db().execute(
        "INSERT INTO activity (event_id, kind, detail, created_at) VALUES (?,?,?,?)",
        (event_id, kind, detail, now()),
    )


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class Binary:
    """Non-JSON API response (image bytes, CSV download, .ics file)."""

    def __init__(self, body, content_type, filename=None):
        self.body = body
        self.content_type = content_type
        self.filename = filename


def clean_str(payload, key, default="", max_len=2000):
    val = payload.get(key, default)
    if val is None:
        val = default
    if not isinstance(val, str):
        raise ApiError(400, f"'{key}' must be a string")
    return val.strip()[:max_len]


def clean_int(payload, key, default=0, lo=0, hi=100000):
    val = payload.get(key, default)
    if isinstance(val, bool) or not isinstance(val, int):
        raise ApiError(400, f"'{key}' must be an integer")
    return max(lo, min(hi, val))


def clean_bool(payload, key, default=True):
    val = payload.get(key, default)
    if not isinstance(val, bool):
        raise ApiError(400, f"'{key}' must be a boolean")
    return val


# ---------------------------------------------------------------- serializers

def event_dict(row):
    return {
        "id": row["id"], "token": row["token"], "title": row["title"],
        "host_name": row["host_name"], "template_id": row["template_id"],
        "starts_at": row["starts_at"], "ends_at": row["ends_at"],
        "location": row["location"], "description": row["description"],
        "capacity": row["capacity"], "rsvp_deadline": row["rsvp_deadline"],
        "allow_plus_ones": bool(row["allow_plus_ones"]),
        "allow_maybe": bool(row["allow_maybe"]),
        "open_invite": bool(row["open_invite"]),
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def guest_dict(row, include_token=True):
    d = {
        "id": row["id"], "name": row["name"], "email": row["email"],
        "invited_at": row["invited_at"], "viewed_at": row["viewed_at"],
        "rsvp": None,
    }
    if include_token:
        d["token"] = row["token"]
    if row["status"] is not None:
        d["rsvp"] = {
            "status": row["status"], "party_size": row["party_size"],
            "message": row["message"], "updated_at": row["rsvp_updated_at"],
        }
    return d


GUEST_QUERY = """
SELECT g.*, r.status, r.party_size, r.message, r.updated_at AS rsvp_updated_at
FROM guests g LEFT JOIN rsvps r ON r.guest_id = g.id
"""


def photos_for(event_id):
    rows = db().execute(
        "SELECT id, token, guest_id, author_name, created_at FROM photos WHERE event_id=? ORDER BY id",
        (event_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def event_counts(event_id):
    row = db().execute(
        """SELECT
             COUNT(g.id) AS invited,
             COALESCE(SUM(CASE WHEN r.status='yes' THEN 1 ELSE 0 END),0) AS yes,
             COALESCE(SUM(CASE WHEN r.status='no' THEN 1 ELSE 0 END),0) AS no,
             COALESCE(SUM(CASE WHEN r.status='maybe' THEN 1 ELSE 0 END),0) AS maybe,
             COALESCE(SUM(CASE WHEN r.status='yes' THEN r.party_size ELSE 0 END),0) AS attending
           FROM guests g LEFT JOIN rsvps r ON r.guest_id = g.id
           WHERE g.event_id = ?""",
        (event_id,),
    ).fetchone()
    counts = dict(row)
    counts["no_reply"] = counts["invited"] - counts["yes"] - counts["no"] - counts["maybe"]
    return counts


def comments_for(event_id):
    rows = db().execute(
        "SELECT author_name, body, created_at, guest_id FROM comments WHERE event_id=? ORDER BY id",
        (event_id,),
    ).fetchall()
    return [{"author_name": r["author_name"], "body": r["body"],
             "created_at": r["created_at"], "is_host": r["guest_id"] is None}
            for r in rows]


def items_for(event_id):
    rows = db().execute(
        """SELECT i.id, i.name, i.quantity,
                  COALESCE(SUM(c.quantity),0) AS claimed
           FROM items i LEFT JOIN item_claims c ON c.item_id = i.id
           WHERE i.event_id=? GROUP BY i.id ORDER BY i.id""",
        (event_id,),
    ).fetchall()
    items = []
    for r in rows:
        claims = db().execute(
            """SELECT g.name, c.quantity FROM item_claims c
               JOIN guests g ON g.id = c.guest_id WHERE c.item_id=? ORDER BY c.id""",
            (r["id"],),
        ).fetchall()
        items.append({"id": r["id"], "name": r["name"], "quantity": r["quantity"],
                      "claimed": r["claimed"],
                      "claims": [{"guest_name": c["name"], "quantity": c["quantity"]} for c in claims]})
    return items


# -------------------------------------------------------------- api handlers

def get_event_or_404(event_id):
    row = db().execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if row is None:
        raise ApiError(404, "event not found")
    return row


def get_guest_by_token(token):
    row = db().execute(GUEST_QUERY + " WHERE g.token=?", (token,)).fetchone()
    if row is None:
        raise ApiError(404, "invitation not found")
    return row


def api_templates(h, payload):
    return {"templates": TEMPLATES}


def api_list_events(h, payload):
    rows = db().execute("SELECT * FROM events ORDER BY starts_at DESC, id DESC").fetchall()
    out = []
    for row in rows:
        d = event_dict(row)
        d["counts"] = event_counts(row["id"])
        out.append(d)
    return {"events": out}


def apply_event_fields(payload, existing=None):
    def cur(key, default):
        return existing[key] if existing is not None else default

    title = clean_str(payload, "title", cur("title", ""), 200) if "title" in payload or existing is None else existing["title"]
    if not title:
        raise ApiError(400, "title is required")
    template_id = clean_str(payload, "template_id", cur("template_id", "confetti"), 40)
    if template_id not in TEMPLATE_IDS:
        raise ApiError(400, "unknown template_id")
    fields = {
        "title": title,
        "host_name": clean_str(payload, "host_name", cur("host_name", ""), 120),
        "template_id": template_id,
        "starts_at": clean_str(payload, "starts_at", cur("starts_at", ""), 40),
        "ends_at": clean_str(payload, "ends_at", cur("ends_at", ""), 40),
        "location": clean_str(payload, "location", cur("location", ""), 300),
        "description": clean_str(payload, "description", cur("description", ""), 4000),
        "capacity": clean_int(payload, "capacity", cur("capacity", 0)) if "capacity" in payload else cur("capacity", 0),
        "rsvp_deadline": clean_str(payload, "rsvp_deadline", cur("rsvp_deadline", ""), 40),
        "allow_plus_ones": clean_bool(payload, "allow_plus_ones", bool(cur("allow_plus_ones", 1))),
        "allow_maybe": clean_bool(payload, "allow_maybe", bool(cur("allow_maybe", 1))),
        "open_invite": clean_bool(payload, "open_invite", bool(cur("open_invite", 1))),
    }
    return fields


def api_create_event(h, payload):
    f = apply_event_fields(payload)
    ts = now()
    cur = db().execute(
        """INSERT INTO events (token, title, host_name, template_id, starts_at, ends_at,
             location, description, capacity, rsvp_deadline, allow_plus_ones, allow_maybe,
             open_invite, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (new_token(), f["title"], f["host_name"], f["template_id"], f["starts_at"],
         f["ends_at"], f["location"], f["description"], f["capacity"], f["rsvp_deadline"],
         int(f["allow_plus_ones"]), int(f["allow_maybe"]), int(f["open_invite"]), ts, ts),
    )
    event_id = cur.lastrowid
    record_activity(event_id, "created", "Invitation created")
    db().commit()
    return api_get_event(h, payload, event_id)


def api_get_event(h, payload, event_id):
    row = get_event_or_404(event_id)
    d = event_dict(row)
    d["counts"] = event_counts(event_id)
    rows = db().execute(GUEST_QUERY + " WHERE g.event_id=? ORDER BY g.id", (event_id,)).fetchall()
    d["guests"] = [guest_dict(r) for r in rows]
    d["comments"] = comments_for(event_id)
    d["items"] = items_for(event_id)
    d["photos"] = photos_for(event_id)
    d["activity"] = [dict(r) for r in db().execute(
        "SELECT kind, detail, created_at FROM activity WHERE event_id=? ORDER BY id DESC LIMIT 50",
        (event_id,)).fetchall()]
    return d


def api_update_event(h, payload, event_id):
    row = get_event_or_404(event_id)
    f = apply_event_fields(payload, existing=row)
    db().execute(
        """UPDATE events SET title=?, host_name=?, template_id=?, starts_at=?, ends_at=?,
             location=?, description=?, capacity=?, rsvp_deadline=?, allow_plus_ones=?,
             allow_maybe=?, open_invite=?, updated_at=? WHERE id=?""",
        (f["title"], f["host_name"], f["template_id"], f["starts_at"], f["ends_at"],
         f["location"], f["description"], f["capacity"], f["rsvp_deadline"],
         int(f["allow_plus_ones"]), int(f["allow_maybe"]), int(f["open_invite"]),
         now(), event_id),
    )
    record_activity(event_id, "updated", "Event details updated")
    db().commit()
    return api_get_event(h, payload, event_id)


def api_delete_event(h, payload, event_id):
    get_event_or_404(event_id)
    db().execute("DELETE FROM events WHERE id=?", (event_id,))
    db().commit()
    return {"ok": True}


def api_add_guests(h, payload, event_id):
    get_event_or_404(event_id)
    guests = payload.get("guests")
    if not isinstance(guests, list) or not guests:
        raise ApiError(400, "'guests' must be a non-empty list")
    if len(guests) > 750:
        raise ApiError(400, "at most 750 guests per request")
    added = []
    for g in guests:
        if not isinstance(g, dict):
            raise ApiError(400, "each guest must be an object")
        name = clean_str(g, "name", "", 120)
        if not name:
            raise ApiError(400, "guest name is required")
        email = clean_str(g, "email", "", 200)
        cur = db().execute(
            "INSERT INTO guests (event_id, token, name, email, invited_at) VALUES (?,?,?,?,?)",
            (event_id, new_token(), name, email, now()),
        )
        added.append(cur.lastrowid)
    record_activity(event_id, "guests_added", f"{len(added)} guest(s) added to the list")
    db().commit()
    rows = db().execute(
        GUEST_QUERY + f" WHERE g.id IN ({','.join('?' * len(added))})", added).fetchall()
    return {"guests": [guest_dict(r) for r in rows]}


def api_delete_guest(h, payload, event_id, guest_id):
    cur = db().execute("DELETE FROM guests WHERE id=? AND event_id=?", (guest_id, event_id))
    if cur.rowcount == 0:
        raise ApiError(404, "guest not found")
    db().commit()
    return {"ok": True}


def api_host_comment(h, payload, event_id):
    row = get_event_or_404(event_id)
    body = clean_str(payload, "body", "", 2000)
    if not body:
        raise ApiError(400, "comment body is required")
    author = row["host_name"] or "Host"
    db().execute(
        "INSERT INTO comments (event_id, guest_id, author_name, body, created_at) VALUES (?,NULL,?,?,?)",
        (event_id, author, body, now()),
    )
    db().commit()
    return {"comments": comments_for(event_id)}


def api_add_item(h, payload, event_id):
    get_event_or_404(event_id)
    name = clean_str(payload, "name", "", 200)
    if not name:
        raise ApiError(400, "item name is required")
    quantity = clean_int(payload, "quantity", 1, lo=1, hi=1000)
    db().execute("INSERT INTO items (event_id, name, quantity) VALUES (?,?,?)",
                 (event_id, name, quantity))
    db().commit()
    return {"items": items_for(event_id)}


def api_delete_item(h, payload, event_id, item_id):
    cur = db().execute("DELETE FROM items WHERE id=? AND event_id=?", (item_id, event_id))
    if cur.rowcount == 0:
        raise ApiError(404, "item not found")
    db().commit()
    return {"items": items_for(event_id)}


# ----- guest-facing endpoints (token-scoped; never expose other guests' tokens)

def invite_payload(guest_row):
    event = db().execute("SELECT * FROM events WHERE id=?", (guest_row["event_id"],)).fetchone()
    d = event_dict(event)
    del d["id"], d["created_at"], d["updated_at"]
    counts = event_counts(event["id"])
    going = db().execute(
        GUEST_QUERY + " WHERE g.event_id=? AND r.status IS NOT NULL ORDER BY r.updated_at",
        (event["id"],),
    ).fetchall()
    return {
        "event": d,
        "guest": guest_dict(guest_row, include_token=False),
        "counts": counts,
        "responses": [{"name": r["name"], "status": r["status"], "party_size": r["party_size"]}
                      for r in going],
        "comments": comments_for(event["id"]),
        "items": items_for(event["id"]),
        "photos": photos_for(event["id"]),
    }


def api_get_invite(h, payload, token):
    guest = get_guest_by_token(token)
    if not guest["viewed_at"]:
        db().execute("UPDATE guests SET viewed_at=? WHERE id=?", (now(), guest["id"]))
        record_activity(guest["event_id"], "viewed", f"{guest['name']} viewed the invitation")
        db().commit()
        guest = get_guest_by_token(token)
    return invite_payload(guest)


def api_rsvp(h, payload, token):
    guest = get_guest_by_token(token)
    event = db().execute("SELECT * FROM events WHERE id=?", (guest["event_id"],)).fetchone()
    status = clean_str(payload, "status", "", 10)
    if status not in ("yes", "no", "maybe"):
        raise ApiError(400, "status must be yes, no, or maybe")
    if status == "maybe" and not event["allow_maybe"]:
        raise ApiError(400, "maybe responses are disabled for this event")
    party_size = clean_int(payload, "party_size", 1, lo=1, hi=50)
    if not event["allow_plus_ones"]:
        party_size = 1
    if status != "yes":
        party_size = 1
    message = clean_str(payload, "message", "", 1000)
    if status == "yes" and event["capacity"]:
        row = db().execute(
            """SELECT COALESCE(SUM(r.party_size),0) AS attending FROM rsvps r
               JOIN guests g ON g.id = r.guest_id
               WHERE g.event_id=? AND r.status='yes' AND g.id != ?""",
            (event["id"], guest["id"]),
        ).fetchone()
        if row["attending"] + party_size > event["capacity"]:
            raise ApiError(409, "this event is at capacity")
    db().execute(
        """INSERT INTO rsvps (guest_id, status, party_size, message, updated_at)
           VALUES (?,?,?,?,?)
           ON CONFLICT(guest_id) DO UPDATE SET
             status=excluded.status, party_size=excluded.party_size,
             message=excluded.message, updated_at=excluded.updated_at""",
        (guest["id"], status, party_size, message, now()),
    )
    label = {"yes": "is going", "no": "can't make it", "maybe": "responded maybe"}[status]
    extra = f" (party of {party_size})" if party_size > 1 else ""
    record_activity(event["id"], "rsvp", f"{guest['name']} {label}{extra}")
    if message:
        db().execute(
            "INSERT INTO comments (event_id, guest_id, author_name, body, created_at) VALUES (?,?,?,?,?)",
            (event["id"], guest["id"], guest["name"], message, now()),
        )
    db().commit()
    return invite_payload(get_guest_by_token(token))


def api_guest_comment(h, payload, token):
    guest = get_guest_by_token(token)
    body = clean_str(payload, "body", "", 2000)
    if not body:
        raise ApiError(400, "comment body is required")
    db().execute(
        "INSERT INTO comments (event_id, guest_id, author_name, body, created_at) VALUES (?,?,?,?,?)",
        (guest["event_id"], guest["id"], guest["name"], body, now()),
    )
    record_activity(guest["event_id"], "comment", f"{guest['name']} posted a comment")
    db().commit()
    return invite_payload(get_guest_by_token(token))


def api_claim_item(h, payload, token, item_id):
    guest = get_guest_by_token(token)
    item = db().execute("SELECT * FROM items WHERE id=? AND event_id=?",
                        (item_id, guest["event_id"])).fetchone()
    if item is None:
        raise ApiError(404, "item not found")
    quantity = clean_int(payload, "quantity", 1, lo=0, hi=1000)
    if quantity == 0:
        db().execute("DELETE FROM item_claims WHERE item_id=? AND guest_id=?",
                     (item_id, guest["id"]))
    else:
        claimed = db().execute(
            "SELECT COALESCE(SUM(quantity),0) AS n FROM item_claims WHERE item_id=? AND guest_id!=?",
            (item_id, guest["id"])).fetchone()["n"]
        if claimed + quantity > item["quantity"]:
            raise ApiError(409, "not that many left to bring")
        db().execute(
            """INSERT INTO item_claims (item_id, guest_id, quantity) VALUES (?,?,?)
               ON CONFLICT(item_id, guest_id) DO UPDATE SET quantity=excluded.quantity""",
            (item_id, guest["id"], quantity),
        )
        record_activity(guest["event_id"], "item",
                        f"{guest['name']} signed up to bring {item['name']}")
    db().commit()
    return invite_payload(get_guest_by_token(token))


MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_PHOTOS_PER_EVENT = 300
IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def save_photo(event_id, guest_id, author_name, content_type, data):
    content_type = (content_type or "").split(";")[0].strip().lower()
    if content_type not in IMAGE_TYPES:
        raise ApiError(415, "upload a JPEG, PNG, GIF, or WebP image")
    if not data:
        raise ApiError(400, "empty upload")
    count = db().execute("SELECT COUNT(*) AS n FROM photos WHERE event_id=?",
                         (event_id,)).fetchone()["n"]
    if count >= MAX_PHOTOS_PER_EVENT:
        raise ApiError(409, "the album is full")
    db().execute(
        """INSERT INTO photos (event_id, guest_id, token, author_name, content_type, data, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (event_id, guest_id, new_token(), author_name, content_type, data, now()),
    )
    record_activity(event_id, "photo", f"{author_name} added a photo to the album")
    db().commit()


def api_host_photo_upload(h, raw, event_id):
    row = get_event_or_404(event_id)
    save_photo(event_id, None, row["host_name"] or "Host", h.headers.get("Content-Type"), raw)
    return {"photos": photos_for(event_id)}


def api_guest_photo_upload(h, raw, token):
    guest = get_guest_by_token(token)
    save_photo(guest["event_id"], guest["id"], guest["name"], h.headers.get("Content-Type"), raw)
    return invite_payload(get_guest_by_token(token))


def api_photo_get(h, payload, ptoken):
    row = db().execute("SELECT content_type, data FROM photos WHERE token=?", (ptoken,)).fetchone()
    if row is None:
        raise ApiError(404, "photo not found")
    return Binary(row["data"], row["content_type"])


def api_host_photo_delete(h, payload, event_id, photo_id):
    cur = db().execute("DELETE FROM photos WHERE id=? AND event_id=?", (photo_id, event_id))
    if cur.rowcount == 0:
        raise ApiError(404, "photo not found")
    db().commit()
    return {"photos": photos_for(event_id)}


def api_guest_photo_delete(h, payload, token, photo_id):
    guest = get_guest_by_token(token)
    cur = db().execute("DELETE FROM photos WHERE id=? AND event_id=? AND guest_id=?",
                       (photo_id, guest["event_id"], guest["id"]))
    if cur.rowcount == 0:
        raise ApiError(404, "photo not found (you can only remove your own)")
    db().commit()
    return invite_payload(get_guest_by_token(token))


def api_guests_csv(h, payload, event_id):
    get_event_or_404(event_id)
    rows = db().execute(GUEST_QUERY + " WHERE g.event_id=? ORDER BY g.id", (event_id,)).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "email", "rsvp", "party_size", "message",
                "invited_at", "viewed_at", "responded_at"])
    for g in rows:
        w.writerow([g["name"], g["email"], g["status"] or "no reply",
                    g["party_size"] if g["status"] else "", g["message"] or "",
                    g["invited_at"], g["viewed_at"], g["rsvp_updated_at"] or ""])
    return Binary(buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", "guest-list.csv")


def ics_escape(s):
    return (s.replace("\\", "\\\\").replace(";", "\\;")
             .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n"))


def api_invite_ics(h, payload, token):
    guest = get_guest_by_token(token)
    event = db().execute("SELECT * FROM events WHERE id=?", (guest["event_id"],)).fetchone()
    if not event["starts_at"]:
        raise ApiError(400, "this event has no date yet")
    try:
        start = datetime.fromisoformat(event["starts_at"])
        end = datetime.fromisoformat(event["ends_at"]) if event["ends_at"] else start + timedelta(hours=2)
    except ValueError:
        raise ApiError(400, "this event's date is not calendar-compatible")
    fmt = "%Y%m%dT%H%M%S"  # floating local time — the party is wherever the guest is
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Evite Local//EN", "BEGIN:VEVENT",
        f"UID:{event['token']}@evite-local",
        f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start.strftime(fmt)}", f"DTEND:{end.strftime(fmt)}",
        f"SUMMARY:{ics_escape(event['title'])}",
    ]
    if event["location"]:
        lines.append(f"LOCATION:{ics_escape(event['location'])}")
    desc = event["description"]
    if event["host_name"]:
        desc = f"Hosted by {event['host_name']}." + (f"\n{desc}" if desc else "")
    if desc:
        lines.append(f"DESCRIPTION:{ics_escape(desc)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return Binary("\r\n".join(lines).encode(), "text/calendar; charset=utf-8", "invitation.ics")


def api_get_open_event(h, payload, token):
    """Public shareable-link view: event info without any guest identity."""
    event = db().execute("SELECT * FROM events WHERE token=?", (token,)).fetchone()
    if event is None or not event["open_invite"]:
        raise ApiError(404, "event not found")
    d = event_dict(event)
    del d["id"], d["created_at"], d["updated_at"]
    return {"event": d, "counts": event_counts(event["id"])}


def api_join_open_event(h, payload, token):
    """A visitor with the shareable link adds themselves to the guest list."""
    event = db().execute("SELECT * FROM events WHERE token=?", (token,)).fetchone()
    if event is None or not event["open_invite"]:
        raise ApiError(404, "event not found")
    name = clean_str(payload, "name", "", 120)
    if not name:
        raise ApiError(400, "name is required")
    email = clean_str(payload, "email", "", 200)
    existing = db().execute(
        "SELECT token FROM guests WHERE event_id=? AND lower(name)=lower(?)",
        (event["id"], name),
    ).fetchone()
    if existing:
        return {"guest_token": existing["token"]}
    guest_token = new_token()
    db().execute(
        "INSERT INTO guests (event_id, token, name, email, invited_at) VALUES (?,?,?,?,?)",
        (event["id"], guest_token, name, email, now()),
    )
    record_activity(event["id"], "joined", f"{name} joined via the shareable link")
    db().commit()
    return {"guest_token": guest_token}


ROUTES = [
    ("GET",    re.compile(r"^/api/templates$"), api_templates, "json"),
    ("GET",    re.compile(r"^/api/events$"), api_list_events, "json"),
    ("POST",   re.compile(r"^/api/events$"), api_create_event, "json"),
    ("GET",    re.compile(r"^/api/events/(\d+)$"), api_get_event, "json"),
    ("PUT",    re.compile(r"^/api/events/(\d+)$"), api_update_event, "json"),
    ("DELETE", re.compile(r"^/api/events/(\d+)$"), api_delete_event, "json"),
    ("POST",   re.compile(r"^/api/events/(\d+)/guests$"), api_add_guests, "json"),
    ("GET",    re.compile(r"^/api/events/(\d+)/guests\.csv$"), api_guests_csv, "json"),
    ("DELETE", re.compile(r"^/api/events/(\d+)/guests/(\d+)$"), api_delete_guest, "json"),
    ("POST",   re.compile(r"^/api/events/(\d+)/comments$"), api_host_comment, "json"),
    ("POST",   re.compile(r"^/api/events/(\d+)/items$"), api_add_item, "json"),
    ("DELETE", re.compile(r"^/api/events/(\d+)/items/(\d+)$"), api_delete_item, "json"),
    ("POST",   re.compile(r"^/api/events/(\d+)/photos$"), api_host_photo_upload, "raw"),
    ("DELETE", re.compile(r"^/api/events/(\d+)/photos/(\d+)$"), api_host_photo_delete, "json"),
    ("GET",    re.compile(r"^/api/photos/([A-Za-z0-9_-]+)$"), api_photo_get, "json"),
    ("GET",    re.compile(r"^/api/invite/([A-Za-z0-9_-]+)$"), api_get_invite, "json"),
    ("GET",    re.compile(r"^/api/invite/([A-Za-z0-9_-]+)/calendar\.ics$"), api_invite_ics, "json"),
    ("POST",   re.compile(r"^/api/invite/([A-Za-z0-9_-]+)/rsvp$"), api_rsvp, "json"),
    ("POST",   re.compile(r"^/api/invite/([A-Za-z0-9_-]+)/comments$"), api_guest_comment, "json"),
    ("POST",   re.compile(r"^/api/invite/([A-Za-z0-9_-]+)/items/(\d+)/claim$"), api_claim_item, "json"),
    ("POST",   re.compile(r"^/api/invite/([A-Za-z0-9_-]+)/photos$"), api_guest_photo_upload, "raw"),
    ("DELETE", re.compile(r"^/api/invite/([A-Za-z0-9_-]+)/photos/(\d+)$"), api_guest_photo_delete, "json"),
    ("GET",    re.compile(r"^/api/open/([A-Za-z0-9_-]+)$"), api_get_open_event, "json"),
    ("POST",   re.compile(r"^/api/open/([A-Za-z0-9_-]+)/join$"), api_join_open_event, "json"),
]

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon", ".json": "application/json"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "EviteLocal/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, status, body, content_type, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status, obj):
        self._send(status, json.dumps(obj).encode(), "application/json")

    def read_payload(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise ApiError(413, "request too large")
        if length == 0:
            return {}
        try:
            payload = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "invalid JSON")
        if not isinstance(payload, dict):
            raise ApiError(400, "JSON body must be an object")
        return payload

    def read_raw(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_PHOTO_BYTES:
            raise ApiError(413, "photo too large (8 MB max)")
        return self.rfile.read(length)

    def handle_api(self, method, path):
        for m, pattern, func, kind in ROUTES:
            match = pattern.match(path)
            if match and m == method:
                if kind == "raw":
                    payload = self.read_raw()
                elif method in ("POST", "PUT"):
                    payload = self.read_payload()
                else:
                    payload = {}
                args = [int(a) if a.isdigit() else a for a in match.groups()]
                result = func(self, payload, *args)
                if isinstance(result, Binary):
                    return self._send(200, result.body, result.content_type, result.filename)
                return self.send_json(200, result)
        for m, pattern, _, _ in ROUTES:
            if pattern.match(path):
                raise ApiError(405, "method not allowed")
        raise ApiError(404, "no such endpoint")

    def serve_static(self, path):
        if path == "/" or not os.path.splitext(path)[1]:
            path = "/index.html"  # SPA fallback: client router owns clean URLs
        fpath = os.path.realpath(os.path.join(STATIC_DIR, path.lstrip("/")))
        if not fpath.startswith(os.path.realpath(STATIC_DIR) + os.sep):
            return self._send(403, b"forbidden", "text/plain")
        if not os.path.isfile(fpath):
            return self._send(404, b"not found", "text/plain")
        with open(fpath, "rb") as f:
            body = f.read()
        ext = os.path.splitext(fpath)[1]
        self._send(200, body, MIME.get(ext, "application/octet-stream"))

    def dispatch(self, method):
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/"):
                self.handle_api(method, path)
            elif method in ("GET", "HEAD"):
                self.serve_static(path)
            else:
                raise ApiError(405, "method not allowed")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception:  # noqa: BLE001 — keep the local server alive
            import traceback
            traceback.print_exc()
            self.send_json(500, {"error": "internal error"})
        finally:
            rollback_if_dirty()

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        self.dispatch("HEAD")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def main():
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Evite Local running at http://{HOST}:{PORT}")
    print(f"Data stored in {DB_PATH} — everything stays on this machine.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
