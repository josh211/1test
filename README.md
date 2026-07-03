# 💌 Evite Local

A private, self-hosted clone of [Evite](https://www.evite.com/) that runs **entirely on your
machine**. No accounts, no cloud, no third-party dependencies, no network calls — one Python
file, one SQLite database, one folder of static files.

```sh
python3 server.py
# → Evite Local running at http://127.0.0.1:8637
```

That's it. Python 3.8+ is the only requirement.

## What it does

The core Evite product loop, reproduced locally:

| Evite feature | Evite Local equivalent |
| --- | --- |
| Design gallery (free + premium cards) | 14 CSS-designed templates across 9 categories, live preview while you type |
| Create & edit invitations | 3-step wizard (design → details → guest list), editable any time |
| Send by email / text / link | Each guest gets a **private tokened link** (`/i/<token>`) you share however you like, plus a one-click `mailto:` compose helper and "copy all guest links" |
| Shareable event link | Public link (`/e/<token>`) where anyone can add themselves to the guest list (toggleable) |
| RSVP tracking (yes / no / maybe, +1s) | Full RSVP flow with party size, per-event "allow maybe" and "allow +1s" toggles, editable responses |
| RSVP-by deadline & guest-list capacity | Deadline blocks late responses; capacity rejects RSVPs that would overflow the room |
| Guest messaging / comments | Shared message wall for host and guests |
| "What to bring" signup list | Items with quantities, claim/un-claim, progress bars |
| Email notifications to the host | Local **activity feed** (views, RSVPs, comments, claims, joins, photos) |
| Invitation-opened tracking | "Viewed" status per guest |
| Shared photo album | Host and guests upload photos (stored in SQLite, 8 MB/photo); guests can remove their own, the host can remove any |
| Automatic RSVP reminders | One-click **"Copy reminder for non-responders"** — pre-written nudges with each guest's private link |
| Calendar integration | **Add to calendar** button on every invitation downloads a standard `.ics` file |
| Guest-list export | One-click CSV download of names, emails, RSVPs, and timestamps |

## Architecture

Evite itself runs as a service-oriented backend (users, events, RSVPs, notifications) behind a
JavaScript single-page app, with email/SMS delivery providers and a CDN-hosted design gallery.
This project mirrors that decomposition, collapsed into one process so it can be fully private:

```
┌────────────────────────────────────────────────────────┐
│ server.py — stdlib ThreadingHTTPServer on 127.0.0.1    │
│                                                        │
│  /api/templates      design-gallery service            │
│  /api/events…        event + guest-list service        │
│  /api/invite/<tok>…  guest-scoped RSVP/comments/claims │
│  /api/open/<tok>…    shareable-link join service       │
│  activity table      replaces email notifications      │
│  everything else     static SPA + fallback routing     │
└──────────────┬─────────────────────────────────────────┘
               │ SQLite (data/evite-local.db)
               ▼
   events · guests · rsvps · comments · items · item_claims · photos · activity
```

- **Delivery becomes links.** Evite sends invitations through email/SMS providers; a private
  local app can't (and shouldn't). Instead every guest row carries an unguessable
  `secrets.token_urlsafe` token, and "sending" means sharing `http://127.0.0.1:8637/i/<token>`
  over whatever channel you already use. A `mailto:` helper pre-fills a nice email in your own
  mail client, so nothing ever leaves your machine unless you hit send yourself.
- **Guest privacy still applies locally.** Guest-facing endpoints are scoped by token and never
  expose other guests' tokens or emails — a guest sees names and RSVP statuses (like Evite's
  "who's coming"), nothing more.
- **The design gallery is data, not assets.** Templates are CSS gradient + emoji metadata, so
  there are no images to download and no fonts to fetch.
- **Frontend** is a dependency-free vanilla-JS SPA (`static/`) using History-API routing; the
  server falls back to `index.html` for clean URLs.

## Routes

- `/` — host dashboard (all events with RSVP tallies)
- `/create` — 3-step invitation wizard
- `/event/<id>` — host view: guest list, share links, message wall, what-to-bring, activity, settings
- `/i/<token>` — a guest's private invitation (RSVP, comments, claims)
- `/e/<token>` — shareable open-invite page

## Configuration

| Env var | Default | Meaning |
| --- | --- | --- |
| `EVITE_LOCAL_HOST` | `127.0.0.1` | Bind address. Set to `0.0.0.0` to invite people on your LAN (guest links then need your LAN IP). |
| `EVITE_LOCAL_PORT` | `8637` | Port. |
| `EVITE_LOCAL_DATA` | `./data` | Where the SQLite database lives. Back it up by copying the folder. |

## Privacy model

- Binds to loopback by default — nothing on the network can reach it.
- Zero third-party packages, CDNs, fonts, analytics, or telemetry.
- All state is one SQLite file you own; delete `data/` and every trace is gone.
- No login: whoever can reach the port is "the host". If you open it to your LAN for guests,
  the host pages are reachable too — keep it loopback and share links via chat/email instead
  if that matters to you.
