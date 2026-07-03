/* Evite Local — vanilla JS single-page app. No frameworks, no CDNs, no tracking. */
"use strict";

const app = document.getElementById("app");
let TEMPLATES = [];

/* ------------------------------------------------------------ utilities */

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `request failed (${res.status})`);
  return data;
}

function tpl(id) {
  return TEMPLATES.find(t => t.id === id) || TEMPLATES[0] ||
    { bg: "#444", accent: "#fff", emoji: "💌", name: "" };
}

function fmtDate(iso, withTime = true) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  const date = d.toLocaleDateString(undefined, {
    weekday: "short", month: "short", day: "numeric", year: "numeric",
  });
  if (!withTime) return date;
  const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return `${date} · ${time}`;
}

function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

function initials(name) {
  return name.split(/\s+/).slice(0, 2).map(w => w[0] || "").join("").toUpperCase() || "?";
}

let toastTimer = null;
function toast(msg) {
  document.querySelector(".toast")?.remove();
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  document.body.appendChild(el);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.remove(), 2200);
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  toast("Copied to clipboard");
}

function inviteCardHTML(ev, { small = false } = {}) {
  const t = tpl(ev.template_id);
  const when = ev.starts_at ? fmtDate(ev.starts_at) : "Date to be announced";
  const end = ev.ends_at ? ` – ${fmtDate(ev.ends_at)}` : "";
  return `
    <div class="invite-card ${small ? "small" : ""}"
         style="background:${t.bg};color:${t.accent}">
      <div class="emoji">${t.emoji}</div>
      <div class="title">${esc(ev.title)}</div>
      ${ev.host_name ? `<div class="hosted">hosted by ${esc(ev.host_name)}</div>` : ""}
      ${small ? "" : `
        <div class="when">${esc(when)}${esc(end)}</div>
        ${ev.location ? `<div class="where">📍 ${esc(ev.location)}</div>` : ""}
      `}
    </div>`;
}

function photoGridHTML(photos, canDelete) {
  if (!photos.length) return `<p class="mut">No photos yet.</p>`;
  return `<div class="photo-grid">${photos.map(p => `
    <div class="photo">
      <img src="/api/photos/${p.token}" alt="photo by ${esc(p.author_name)}" loading="lazy">
      ${canDelete(p) ? `<button class="del" data-del-photo="${p.id}" title="Remove photo">✕</button>` : ""}
      <div class="by">${esc(p.author_name)}</div>
    </div>`).join("")}</div>`;
}

async function uploadPhoto(url, file) {
  if (file.size > 8 * 1024 * 1024) throw new Error("Photo too large (8 MB max)");
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": file.type }, body: file });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "upload failed");
}

function topbar(extra = "") {
  return `
    <div class="topbar">
      <a class="logo" href="/" data-nav>💌 Evite Local <span class="badge">private</span></a>
      <div class="spacer"></div>
      ${extra}
    </div>`;
}

/* ------------------------------------------------------------ router */

function navigate(path) {
  history.pushState(null, "", path);
  route();
}

document.addEventListener("click", e => {
  const a = e.target.closest("a[data-nav]");
  if (a && !e.metaKey && !e.ctrlKey) {
    e.preventDefault();
    navigate(a.getAttribute("href"));
  }
});
window.addEventListener("popstate", route);

async function route() {
  const path = location.pathname;
  window.scrollTo(0, 0);
  try {
    if (TEMPLATES.length === 0) {
      TEMPLATES = (await api("GET", "/api/templates")).templates;
    }
    let m;
    if (path === "/" || path === "") return await viewDashboard();
    if (path === "/create") return await viewCreate();
    if ((m = path.match(/^\/event\/(\d+)$/))) return await viewHostEvent(+m[1]);
    if ((m = path.match(/^\/i\/([A-Za-z0-9_-]+)$/))) return await viewInvite(m[1]);
    if ((m = path.match(/^\/e\/([A-Za-z0-9_-]+)$/))) return await viewOpenLink(m[1]);
    app.innerHTML = topbar() + `<div class="wrap narrow"><div class="empty">
      <div class="big">🤔</div><p>Page not found.</p>
      <a class="btn" href="/" data-nav>Back home</a></div></div>`;
  } catch (err) {
    app.innerHTML = topbar() + `<div class="wrap narrow">
      <div class="error-box">${esc(err.message)}</div>
      <a class="btn" href="/" data-nav>Back home</a></div>`;
  }
}

/* ------------------------------------------------------------ dashboard */

async function viewDashboard() {
  const { events } = await api("GET", "/api/events");
  const tiles = events.map(ev => `
    <a class="event-tile" href="/event/${ev.id}" data-nav>
      ${inviteCardHTML(ev, { small: true })}
      <div class="meta">
        <div class="name">${esc(ev.title)}</div>
        <div class="date">${esc(ev.starts_at ? fmtDate(ev.starts_at) : "No date yet")}</div>
        <div class="tallies">
          <span class="tally-yes"><b>${ev.counts.attending}</b> going</span>
          <span class="tally-maybe"><b>${ev.counts.maybe}</b> maybe</span>
          <span class="tally-no"><b>${ev.counts.no}</b> declined</span>
          <span><b>${ev.counts.no_reply}</b> no reply</span>
        </div>
      </div>
    </a>`).join("");

  app.innerHTML = topbar(`<a class="btn primary" href="/create" data-nav>＋ New invitation</a>`) + `
    <div class="wrap">
      <h1>Your events</h1>
      <p class="sub">Everything lives in a local database on this machine — no accounts, no emails, no cloud.</p>
      ${events.length ? `<div class="grid cols-3">${tiles}</div>` : `
        <div class="empty">
          <div class="big">🎈</div>
          <p>No events yet. Design your first invitation!</p>
          <a class="btn primary" href="/create" data-nav>Create an invitation</a>
        </div>`}
      <p class="footer-note">Evite Local · runs entirely on your machine</p>
    </div>`;
}

/* ------------------------------------------------------------ create wizard */

async function viewCreate() {
  const state = { step: 1, template_id: TEMPLATES[0].id, fields: {}, guests: [] };

  function render() {
    const stepNames = ["Design", "Details", "Guest list"];
    const steps = stepNames.map((n, i) =>
      `<span class="step ${state.step === i + 1 ? "active" : ""}">${i + 1}. ${n}</span>`).join("");

    let body = "";
    if (state.step === 1) {
      const cards = TEMPLATES.map(t => `
        <button class="tpl ${t.id === state.template_id ? "selected" : ""}" data-tpl="${t.id}">
          <div class="invite-card small" style="background:${t.bg};color:${t.accent}">
            <div class="emoji">${t.emoji}</div>
            <div class="title">${esc(state.fields.title || "Your event")}</div>
          </div>
          <div class="label">${esc(t.name)} <span class="cat">· ${esc(t.category)}</span></div>
        </button>`).join("");
      body = `
        <h2>Pick a design</h2>
        <div class="grid cols-3">${cards}</div>
        <p style="margin-top:1.2rem"><button class="btn primary" id="next">Continue →</button></p>`;
    } else if (state.step === 2) {
      const f = state.fields;
      body = `
        <div class="host-cols">
          <div class="card">
            <h2>Event details</h2>
            <div class="field"><label>Event title *</label>
              <input id="f-title" maxlength="200" value="${esc(f.title || "")}" placeholder="Nina's 30th Birthday Bash"></div>
            <div class="field"><label>Host name</label>
              <input id="f-host" maxlength="120" value="${esc(f.host_name || "")}" placeholder="Nina"></div>
            <div class="row">
              <div class="field"><label>Starts</label><input id="f-starts" type="datetime-local" value="${esc(f.starts_at || "")}"></div>
              <div class="field"><label>Ends (optional)</label><input id="f-ends" type="datetime-local" value="${esc(f.ends_at || "")}"></div>
            </div>
            <div class="field"><label>Location</label>
              <input id="f-location" maxlength="300" value="${esc(f.location || "")}" placeholder="42 Maple St, apartment 3"></div>
            <div class="field"><label>Message to guests</label>
              <textarea id="f-desc" rows="4" placeholder="Snacks provided. Bring your dancing shoes!">${esc(f.description || "")}</textarea></div>
            <div class="row">
              <div class="field"><label>Max attendees (0 = unlimited)</label>
                <input id="f-capacity" type="number" min="0" value="${f.capacity ?? 0}"></div>
              <div class="field"><label>RSVP by (optional)</label>
                <input id="f-deadline" type="date" value="${esc(f.rsvp_deadline || "")}"></div>
            </div>
            <div class="checks">
              <label><input type="checkbox" id="f-plus" ${f.allow_plus_ones !== false ? "checked" : ""}> Allow +1s</label>
              <label><input type="checkbox" id="f-maybe" ${f.allow_maybe !== false ? "checked" : ""}> Allow "maybe"</label>
              <label><input type="checkbox" id="f-open" ${f.open_invite !== false ? "checked" : ""}> Shareable link</label>
            </div>
            <button class="btn" id="back">← Design</button>
            <button class="btn primary" id="next">Continue →</button>
          </div>
          <div id="preview">${inviteCardHTML({ ...f, template_id: state.template_id, title: f.title || "Your event" })}</div>
        </div>`;
    } else {
      const rows = state.guests.map((g, i) => `
        <tr><td>${esc(g.name)}</td><td class="mut">${esc(g.email || "—")}</td>
        <td><button class="btn small" data-rm="${i}">remove</button></td></tr>`).join("");
      body = `
        <div class="card">
          <h2>Guest list</h2>
          <p class="mut">Add guests now or later. Each guest gets a private invite link you can send however you like.</p>
          <div class="row">
            <div class="field"><label>Name</label><input id="g-name" maxlength="120" placeholder="Sam Rivera"></div>
            <div class="field"><label>Email (optional, for the mailto helper)</label><input id="g-email" maxlength="200" placeholder="sam@example.com"></div>
          </div>
          <button class="btn" id="add-guest">＋ Add guest</button>
          ${state.guests.length ? `<table class="guests" style="margin-top:1rem">
            <thead><tr><th>Name</th><th>Email</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : ""}
          <p style="margin-top:1.2rem">
            <button class="btn" id="back">← Details</button>
            <button class="btn primary" id="finish">Create invitation 🎉</button>
          </p>
        </div>`;
    }

    app.innerHTML = topbar() + `<div class="wrap">
      <h1>New invitation</h1><div class="steps">${steps}</div><div id="err"></div>${body}</div>`;
    bind();
  }

  function collectDetails() {
    const f = state.fields;
    f.title = document.getElementById("f-title").value.trim();
    f.host_name = document.getElementById("f-host").value.trim();
    f.starts_at = document.getElementById("f-starts").value;
    f.ends_at = document.getElementById("f-ends").value;
    f.location = document.getElementById("f-location").value.trim();
    f.description = document.getElementById("f-desc").value.trim();
    f.capacity = Math.max(0, parseInt(document.getElementById("f-capacity").value, 10) || 0);
    f.rsvp_deadline = document.getElementById("f-deadline").value;
    f.allow_plus_ones = document.getElementById("f-plus").checked;
    f.allow_maybe = document.getElementById("f-maybe").checked;
    f.open_invite = document.getElementById("f-open").checked;
  }

  function bind() {
    document.querySelectorAll("[data-tpl]").forEach(b => b.onclick = () => {
      state.template_id = b.dataset.tpl;
      render();
    });
    const next = document.getElementById("next");
    if (next) next.onclick = () => {
      if (state.step === 2) {
        collectDetails();
        if (!state.fields.title) {
          document.getElementById("err").innerHTML = `<div class="error-box">Give your event a title first.</div>`;
          return;
        }
      }
      state.step++;
      render();
    };
    const back = document.getElementById("back");
    if (back) back.onclick = () => {
      if (state.step === 2) collectDetails();
      state.step--;
      render();
    };
    const addGuest = document.getElementById("add-guest");
    if (addGuest) addGuest.onclick = () => {
      const name = document.getElementById("g-name").value.trim();
      const email = document.getElementById("g-email").value.trim();
      if (!name) return;
      state.guests.push({ name, email });
      render();
      document.getElementById("g-name").focus();
    };
    document.querySelectorAll("[data-rm]").forEach(b => b.onclick = () => {
      state.guests.splice(+b.dataset.rm, 1);
      render();
    });
    const finish = document.getElementById("finish");
    if (finish) finish.onclick = async () => {
      finish.disabled = true;
      try {
        const ev = await api("POST", "/api/events", { ...state.fields, template_id: state.template_id });
        if (state.guests.length) {
          await api("POST", `/api/events/${ev.id}/guests`, { guests: state.guests });
        }
        toast("Invitation created!");
        navigate(`/event/${ev.id}`);
      } catch (err) {
        finish.disabled = false;
        document.getElementById("err").innerHTML = `<div class="error-box">${esc(err.message)}</div>`;
      }
    };
    // live preview of title on step 2
    const titleInput = document.getElementById("f-title");
    if (titleInput) titleInput.oninput = () => {
      collectDetails();
      document.getElementById("preview").innerHTML =
        inviteCardHTML({ ...state.fields, template_id: state.template_id, title: state.fields.title || "Your event" });
    };
  }

  render();
}

/* ------------------------------------------------------------ host event view */

async function viewHostEvent(id) {
  const ev = await api("GET", `/api/events/${id}`);
  const origin = location.origin;

  const statusPill = g => {
    if (g.rsvp) return `<span class="pill ${g.rsvp.status}">${
      { yes: "Going" + (g.rsvp.party_size > 1 ? ` ·${g.rsvp.party_size}` : ""), no: "Declined", maybe: "Maybe" }[g.rsvp.status]
    }</span>`;
    if (g.viewed_at) return `<span class="pill viewed">Viewed</span>`;
    return `<span class="pill none">No reply</span>`;
  };

  const guestRows = ev.guests.map(g => `
    <tr>
      <td><b>${esc(g.name)}</b>${g.email ? `<div class="mut">${esc(g.email)}</div>` : ""}</td>
      <td>${statusPill(g)}</td>
      <td style="white-space:nowrap">
        <button class="btn small" data-copy="${origin}/i/${g.token}">copy link</button>
        ${g.email ? `<a class="btn small" href="${mailtoFor(ev, g, origin)}">email</a>` : ""}
        <button class="btn small danger" data-del-guest="${g.id}">✕</button>
      </td>
    </tr>`).join("");

  const comments = ev.comments.map(c => `
    <div class="comment">
      <div class="avatar ${c.is_host ? "host" : ""}">${initials(c.author_name)}</div>
      <div><div class="who">${esc(c.author_name)}${c.is_host ? " (host)" : ""}
        <span class="when">${ago(c.created_at)}</span></div>
      <div class="body">${esc(c.body)}</div></div>
    </div>`).join("") || `<p class="mut">No messages yet.</p>`;

  const items = ev.items.map(it => `
    <div class="item-row">
      <div style="flex:1.2"><b>${esc(it.name)}</b>
        <div class="claimers">${it.claims.map(c => `${esc(c.guest_name)} ×${c.quantity}`).join(", ") || "unclaimed"}</div>
      </div>
      <div class="bar"><div style="width:${Math.min(100, it.claimed / it.quantity * 100)}%"></div></div>
      <span class="mut">${it.claimed}/${it.quantity}</span>
      <button class="btn small danger" data-del-item="${it.id}">✕</button>
    </div>`).join("") || `<p class="mut">Nothing on the list yet.</p>`;

  const activity = ev.activity.map(a => `
    <div class="activity-item"><span>${
      { rsvp: "✅", viewed: "👀", comment: "💬", guests_added: "👥", joined: "🔗", item: "🧺", created: "✨", updated: "✏️" }[a.kind] || "•"
    }</span><span style="flex:1">${esc(a.detail)}</span><span class="when">${ago(a.created_at)}</span></div>`).join("")
    || `<p class="mut">Nothing yet.</p>`;

  const c = ev.counts;

  app.innerHTML = topbar(`<a class="btn" href="/create" data-nav>＋ New invitation</a>`) + `
    <div class="wrap">
      <p><a href="/" data-nav>← All events</a></p>
      <div class="host-cols">
        <div>
          ${inviteCardHTML(ev)}
          ${ev.description ? `<div class="card" style="margin-top:1.2rem">${esc(ev.description).replace(/\n/g, "<br>")}</div>` : ""}

          <div class="card" style="margin-top:1.2rem">
            <div class="section-head"><h2>Guest list</h2>
              <span class="mut">${c.attending} going · ${c.maybe} maybe · ${c.no} declined · ${c.no_reply} no reply</span></div>
            ${ev.guests.length ? `<table class="guests">
              <thead><tr><th>Guest</th><th>RSVP</th><th>Invite</th></tr></thead>
              <tbody>${guestRows}</tbody></table>` : `<p class="mut">No guests yet — add some below.</p>`}
            <div class="row" style="margin-top:1rem">
              <div class="field"><label>Name</label><input id="ng-name" maxlength="120"></div>
              <div class="field"><label>Email (optional)</label><input id="ng-email" maxlength="200"></div>
            </div>
            <button class="btn" id="add-guest">＋ Add guest</button>
          </div>

          <div class="card">
            <h2>Message wall</h2>
            <div id="comments">${comments}</div>
            <div class="field" style="margin-top:.8rem"><textarea id="host-comment" rows="2" placeholder="Post an update for your guests…"></textarea></div>
            <button class="btn" id="post-comment">Post as host</button>
          </div>

          <div class="card">
            <h2>Photo album</h2>
            ${photoGridHTML(ev.photos, () => true)}
            <input type="file" id="photo-file" accept="image/jpeg,image/png,image/gif,image/webp" hidden>
            <button class="btn" id="upload-photo">＋ Add photo</button>
          </div>
        </div>

        <div>
          <div class="card">
            <h2>Send invitations</h2>
            <p class="mut">No email servers here — share each guest's private link by text, chat, or the mailto helper. Anyone with the shareable link below can add themselves to the guest list.</p>
            ${ev.open_invite ? `
              <label class="mut">Shareable event link</label>
              <div class="share-line"><code>${origin}/e/${ev.token}</code>
                <button class="btn small" data-copy="${origin}/e/${ev.token}">copy</button></div>` : `
              <p class="mut">Shareable link is off for this event.</p>`}
            <button class="btn" id="copy-all" ${ev.guests.length ? "" : "disabled"}>Copy all guest links</button>
            <button class="btn" id="copy-reminders" ${c.no_reply ? "" : "disabled"}>Copy reminder for ${c.no_reply} non-responder${c.no_reply === 1 ? "" : "s"}</button>
            <a class="btn" href="/api/events/${id}/guests.csv" download>Export guest list (CSV)</a>
          </div>

          <div class="card">
            <h2>What to bring</h2>
            ${items}
            <div class="row" style="margin-top:.8rem">
              <div class="field" style="flex:2"><label>Item</label><input id="ni-name" maxlength="200" placeholder="Bag of ice"></div>
              <div class="field"><label>Qty</label><input id="ni-qty" type="number" min="1" value="1"></div>
            </div>
            <button class="btn" id="add-item">＋ Add item</button>
          </div>

          <div class="card">
            <h2>Activity</h2>
            ${activity}
          </div>

          <div class="card">
            <h2>Settings</h2>
            <button class="btn" id="edit-event">Edit details</button>
            <button class="btn danger" id="del-event">Delete event</button>
          </div>
        </div>
      </div>
    </div>`;

  document.querySelectorAll("[data-copy]").forEach(b => b.onclick = () => copy(b.dataset.copy));
  document.querySelectorAll("[data-del-guest]").forEach(b => b.onclick = async () => {
    if (!confirm("Remove this guest and their RSVP?")) return;
    await api("DELETE", `/api/events/${id}/guests/${b.dataset.delGuest}`);
    viewHostEvent(id);
  });
  document.querySelectorAll("[data-del-item]").forEach(b => b.onclick = async () => {
    await api("DELETE", `/api/events/${id}/items/${b.dataset.delItem}`);
    viewHostEvent(id);
  });
  document.getElementById("add-guest").onclick = async () => {
    const name = document.getElementById("ng-name").value.trim();
    const email = document.getElementById("ng-email").value.trim();
    if (!name) return;
    await api("POST", `/api/events/${id}/guests`, { guests: [{ name, email }] });
    toast(`${name} added`);
    viewHostEvent(id);
  };
  document.getElementById("post-comment").onclick = async () => {
    const body = document.getElementById("host-comment").value.trim();
    if (!body) return;
    await api("POST", `/api/events/${id}/comments`, { body });
    viewHostEvent(id);
  };
  document.getElementById("add-item").onclick = async () => {
    const name = document.getElementById("ni-name").value.trim();
    const quantity = Math.max(1, parseInt(document.getElementById("ni-qty").value, 10) || 1);
    if (!name) return;
    await api("POST", `/api/events/${id}/items`, { name, quantity });
    viewHostEvent(id);
  };
  document.getElementById("copy-all").onclick = () => {
    const lines = ev.guests.map(g => `${g.name}: ${origin}/i/${g.token}`).join("\n");
    copy(lines);
  };
  document.getElementById("copy-reminders").onclick = () => {
    const when = ev.starts_at ? fmtDate(ev.starts_at) : "soon";
    const lines = ev.guests.filter(g => !g.rsvp).map(g =>
      `${g.name}: Friendly reminder — "${ev.title}" is ${when}. RSVP here: ${origin}/i/${g.token}`);
    copy(lines.join("\n"));
  };
  const photoFile = document.getElementById("photo-file");
  document.getElementById("upload-photo").onclick = () => photoFile.click();
  photoFile.onchange = async () => {
    const f = photoFile.files[0];
    if (!f) return;
    try {
      await uploadPhoto(`/api/events/${id}/photos`, f);
      viewHostEvent(id);
    } catch (err) { toast(err.message); }
  };
  document.querySelectorAll("[data-del-photo]").forEach(b => b.onclick = async () => {
    if (!confirm("Remove this photo?")) return;
    await api("DELETE", `/api/events/${id}/photos/${b.dataset.delPhoto}`);
    viewHostEvent(id);
  });
  document.getElementById("del-event").onclick = async () => {
    if (!confirm(`Delete "${ev.title}" and all of its guests, RSVPs, and messages?`)) return;
    await api("DELETE", `/api/events/${id}`);
    toast("Event deleted");
    navigate("/");
  };
  document.getElementById("edit-event").onclick = () => viewEditEvent(ev);
}

function mailtoFor(ev, g, origin) {
  const subject = encodeURIComponent(`You're invited: ${ev.title}`);
  const when = ev.starts_at ? fmtDate(ev.starts_at) : "TBA";
  const body = encodeURIComponent(
    `Hi ${g.name},\n\nYou're invited to ${ev.title}${ev.host_name ? ` hosted by ${ev.host_name}` : ""}.\n` +
    `When: ${when}\n${ev.location ? `Where: ${ev.location}\n` : ""}` +
    `\nView your invitation and RSVP here:\n${origin}/i/${g.token}\n`);
  return `mailto:${encodeURIComponent(g.email)}?subject=${subject}&body=${body}`;
}

/* ------------------------------------------------------------ edit event */

function viewEditEvent(ev) {
  const tplBtns = TEMPLATES.map(t => `
    <button class="tpl ${t.id === ev.template_id ? "selected" : ""}" data-tpl="${t.id}">
      <div class="invite-card small" style="background:${t.bg};color:${t.accent}">
        <div class="emoji">${t.emoji}</div><div class="title">${esc(t.name)}</div>
      </div>
    </button>`).join("");

  app.innerHTML = topbar() + `
    <div class="wrap narrow">
      <h1>Edit event</h1><div id="err"></div>
      <div class="card">
        <div class="field"><label>Event title *</label><input id="f-title" maxlength="200" value="${esc(ev.title)}"></div>
        <div class="field"><label>Host name</label><input id="f-host" maxlength="120" value="${esc(ev.host_name)}"></div>
        <div class="row">
          <div class="field"><label>Starts</label><input id="f-starts" type="datetime-local" value="${esc(ev.starts_at)}"></div>
          <div class="field"><label>Ends</label><input id="f-ends" type="datetime-local" value="${esc(ev.ends_at)}"></div>
        </div>
        <div class="field"><label>Location</label><input id="f-location" maxlength="300" value="${esc(ev.location)}"></div>
        <div class="field"><label>Message to guests</label><textarea id="f-desc" rows="4">${esc(ev.description)}</textarea></div>
        <div class="row">
          <div class="field"><label>Max attendees (0 = unlimited)</label><input id="f-capacity" type="number" min="0" value="${ev.capacity}"></div>
          <div class="field"><label>RSVP by</label><input id="f-deadline" type="date" value="${esc(ev.rsvp_deadline)}"></div>
        </div>
        <div class="checks">
          <label><input type="checkbox" id="f-plus" ${ev.allow_plus_ones ? "checked" : ""}> Allow +1s</label>
          <label><input type="checkbox" id="f-maybe" ${ev.allow_maybe ? "checked" : ""}> Allow "maybe"</label>
          <label><input type="checkbox" id="f-open" ${ev.open_invite ? "checked" : ""}> Shareable link</label>
        </div>
        <h2>Design</h2>
        <div class="grid cols-3" id="tpls">${tplBtns}</div>
        <p style="margin-top:1.2rem">
          <button class="btn" id="cancel">Cancel</button>
          <button class="btn primary" id="save">Save changes</button>
        </p>
      </div>
    </div>`;

  let template_id = ev.template_id;
  document.querySelectorAll("[data-tpl]").forEach(b => b.onclick = () => {
    template_id = b.dataset.tpl;
    document.querySelectorAll("[data-tpl]").forEach(x => x.classList.toggle("selected", x === b));
  });
  document.getElementById("cancel").onclick = () => viewHostEvent(ev.id);
  document.getElementById("save").onclick = async () => {
    try {
      await api("PUT", `/api/events/${ev.id}`, {
        title: document.getElementById("f-title").value.trim(),
        host_name: document.getElementById("f-host").value.trim(),
        starts_at: document.getElementById("f-starts").value,
        ends_at: document.getElementById("f-ends").value,
        location: document.getElementById("f-location").value.trim(),
        description: document.getElementById("f-desc").value.trim(),
        capacity: Math.max(0, parseInt(document.getElementById("f-capacity").value, 10) || 0),
        rsvp_deadline: document.getElementById("f-deadline").value,
        allow_plus_ones: document.getElementById("f-plus").checked,
        allow_maybe: document.getElementById("f-maybe").checked,
        open_invite: document.getElementById("f-open").checked,
        template_id,
      });
      toast("Saved");
      viewHostEvent(ev.id);
    } catch (err) {
      document.getElementById("err").innerHTML = `<div class="error-box">${esc(err.message)}</div>`;
    }
  };
}

/* ------------------------------------------------------------ guest invite view */

async function viewInvite(token) {
  const data = await api("GET", `/api/invite/${token}`);
  const { event: ev, guest, counts, responses, comments, items, photos } = data;
  const mine = guest.rsvp;

  const deadline = ev.rsvp_deadline ? new Date(ev.rsvp_deadline + "T23:59:59") : null;
  const deadlinePassed = deadline && Date.now() > deadline.getTime();

  const respList = responses.filter(r => r.status === "yes").map(r =>
    `${esc(r.name)}${r.party_size > 1 ? ` (+${r.party_size - 1})` : ""}`).join(", ");
  const maybeList = responses.filter(r => r.status === "maybe").map(r => esc(r.name)).join(", ");

  const commentHTML = comments.map(c => `
    <div class="comment">
      <div class="avatar ${c.is_host ? "host" : ""}">${initials(c.author_name)}</div>
      <div><div class="who">${esc(c.author_name)}${c.is_host ? " (host)" : ""}
        <span class="when">${ago(c.created_at)}</span></div>
      <div class="body">${esc(c.body)}</div></div>
    </div>`).join("") || `<p class="mut">No messages yet — say hi!</p>`;

  const itemsHTML = items.map(it => {
    const my = it.claims.find(c => c.guest_name === guest.name);
    const left = it.quantity - it.claimed + (my ? my.quantity : 0);
    return `
      <div class="item-row">
        <div style="flex:1.2"><b>${esc(it.name)}</b>
          <div class="claimers">${it.claims.map(c => `${esc(c.guest_name)} ×${c.quantity}`).join(", ") || "still needed"}</div>
        </div>
        <span class="mut">${it.claimed}/${it.quantity}</span>
        ${my
          ? `<button class="btn small" data-unclaim="${it.id}">un-claim</button>`
          : left > 0 ? `<button class="btn small" data-claim="${it.id}">I'll bring it</button>` : `<span class="pill yes">covered</span>`}
      </div>`;
  }).join("");

  const rsvpBtn = (status, label) => `
    <button class="rsvp-btn ${status} ${mine?.status === status ? "on" : ""}" data-rsvp="${status}">${label}</button>`;

  app.innerHTML = `
    <div class="guest-page">
      ${inviteCardHTML(ev)}
      <div class="card" style="margin-top:1.2rem">
        <p style="margin-top:0">Hi <b>${esc(guest.name)}</b> — ${
          ev.host_name ? `<b>${esc(ev.host_name)}</b> has invited you!` : "you're invited!"} 💌</p>
        ${ev.description ? `<p>${esc(ev.description).replace(/\n/g, "<br>")}</p>` : ""}
        ${ev.rsvp_deadline ? `<p class="mut">Please RSVP by ${esc(fmtDate(ev.rsvp_deadline, false))}.</p>` : ""}
        <div id="err"></div>
        ${deadlinePassed && !mine ? `<p class="error-box">The RSVP deadline has passed — contact the host directly.</p>` : `
          <div class="rsvp-btns">
            ${rsvpBtn("yes", "🎉 I'm in")}
            ${ev.allow_maybe ? rsvpBtn("maybe", "🤔 Maybe") : ""}
            ${rsvpBtn("no", "😢 Can't go")}
          </div>
          <div id="rsvp-extra" style="margin-top:1rem"></div>`}
        ${mine ? `<p class="mut" style="text-align:center;margin-bottom:0">You responded <b>${
          { yes: "going", no: "not going", maybe: "maybe" }[mine.status]}</b>${
          mine.party_size > 1 ? ` with a party of ${mine.party_size}` : ""}. You can change it any time.</p>` : ""}
        ${ev.starts_at ? `<p style="text-align:center;margin-bottom:0;margin-top:.9rem">
          <a class="btn small" href="/api/invite/${token}/calendar.ics" download>📅 Add to calendar</a></p>` : ""}
      </div>

      <div class="card">
        <h2>Who's coming</h2>
        <p><span class="pill yes">${counts.attending} going</span>
           ${counts.maybe ? `<span class="pill maybe">${counts.maybe} maybe</span>` : ""}</p>
        ${respList ? `<p>${respList}</p>` : `<p class="mut">Be the first to RSVP!</p>`}
        ${maybeList ? `<p class="mut">Maybe: ${maybeList}</p>` : ""}
      </div>

      ${items.length ? `<div class="card"><h2>What to bring</h2>${itemsHTML}</div>` : ""}

      <div class="card">
        <h2>Message wall</h2>
        <div>${commentHTML}</div>
        <div class="field" style="margin-top:.8rem">
          <textarea id="g-comment" rows="2" placeholder="Leave a message for the group…"></textarea></div>
        <button class="btn" id="post-comment">Post</button>
      </div>

      <div class="card">
        <h2>Photo album</h2>
        ${photoGridHTML(photos, p => p.guest_id === guest.id)}
        <input type="file" id="photo-file" accept="image/jpeg,image/png,image/gif,image/webp" hidden>
        <button class="btn" id="upload-photo">＋ Add a photo</button>
      </div>
      <p class="footer-note">💌 Evite Local — this invitation lives on the host's machine, not the cloud.</p>
    </div>`;

  let pendingStatus = mine?.status || null;

  function renderExtra() {
    const box = document.getElementById("rsvp-extra");
    if (!box) return;
    if (!pendingStatus) { box.innerHTML = ""; return; }
    const showParty = pendingStatus === "yes" && ev.allow_plus_ones;
    box.innerHTML = `
      ${showParty ? `<div class="field"><label>Total in your party (including you)</label>
        <input id="party" type="number" min="1" max="50" value="${mine?.party_size || 1}"></div>` : ""}
      <div class="field"><label>Message for the host (optional)</label>
        <input id="rsvp-msg" maxlength="1000" placeholder="Can't wait!"></div>
      <button class="btn primary" id="send-rsvp">${mine ? "Update RSVP" : "Send RSVP"}</button>`;
    document.getElementById("send-rsvp").onclick = async () => {
      try {
        await api("POST", `/api/invite/${token}/rsvp`, {
          status: pendingStatus,
          party_size: showParty ? Math.max(1, parseInt(document.getElementById("party").value, 10) || 1) : 1,
          message: document.getElementById("rsvp-msg").value.trim(),
        });
        toast("RSVP sent!");
        viewInvite(token);
      } catch (err) {
        document.getElementById("err").innerHTML = `<div class="error-box">${esc(err.message)}</div>`;
      }
    };
  }

  document.querySelectorAll("[data-rsvp]").forEach(b => b.onclick = () => {
    pendingStatus = b.dataset.rsvp;
    document.querySelectorAll("[data-rsvp]").forEach(x =>
      x.classList.toggle("on", x.dataset.rsvp === pendingStatus));
    renderExtra();
  });
  if (mine) renderExtra();

  document.getElementById("post-comment").onclick = async () => {
    const body = document.getElementById("g-comment").value.trim();
    if (!body) return;
    await api("POST", `/api/invite/${token}/comments`, { body });
    viewInvite(token);
  };
  document.querySelectorAll("[data-claim]").forEach(b => b.onclick = async () => {
    try {
      await api("POST", `/api/invite/${token}/items/${b.dataset.claim}/claim`, { quantity: 1 });
      viewInvite(token);
    } catch (err) { toast(err.message); }
  });
  document.querySelectorAll("[data-unclaim]").forEach(b => b.onclick = async () => {
    await api("POST", `/api/invite/${token}/items/${b.dataset.unclaim}/claim`, { quantity: 0 });
    viewInvite(token);
  });
  const photoFile = document.getElementById("photo-file");
  document.getElementById("upload-photo").onclick = () => photoFile.click();
  photoFile.onchange = async () => {
    const f = photoFile.files[0];
    if (!f) return;
    try {
      await uploadPhoto(`/api/invite/${token}/photos`, f);
      viewInvite(token);
    } catch (err) { toast(err.message); }
  };
  document.querySelectorAll("[data-del-photo]").forEach(b => b.onclick = async () => {
    await api("DELETE", `/api/invite/${token}/photos/${b.dataset.delPhoto}`);
    viewInvite(token);
  });
}

/* ------------------------------------------------------------ open shareable link */

async function viewOpenLink(token) {
  const saved = localStorage.getItem(`evite-local-open-${token}`);
  if (saved) return navigate(`/i/${saved}`);

  const { event: ev, counts } = await api("GET", `/api/open/${token}`);
  app.innerHTML = `
    <div class="guest-page">
      ${inviteCardHTML(ev)}
      <div class="card" style="margin-top:1.2rem">
        <h2>You're invited!</h2>
        ${ev.description ? `<p>${esc(ev.description).replace(/\n/g, "<br>")}</p>` : ""}
        <p class="mut">${counts.attending} going so far. Tell us who you are to see the full invitation and RSVP.</p>
        <div id="err"></div>
        <div class="row">
          <div class="field"><label>Your name *</label><input id="j-name" maxlength="120"></div>
          <div class="field"><label>Email (optional)</label><input id="j-email" maxlength="200"></div>
        </div>
        <button class="btn primary" id="join">Continue →</button>
      </div>
    </div>`;

  document.getElementById("join").onclick = async () => {
    const name = document.getElementById("j-name").value.trim();
    if (!name) return;
    try {
      const { guest_token } = await api("POST", `/api/open/${token}/join`, {
        name, email: document.getElementById("j-email").value.trim(),
      });
      localStorage.setItem(`evite-local-open-${token}`, guest_token);
      navigate(`/i/${guest_token}`);
    } catch (err) {
      document.getElementById("err").innerHTML = `<div class="error-box">${esc(err.message)}</div>`;
    }
  };
}

route();
