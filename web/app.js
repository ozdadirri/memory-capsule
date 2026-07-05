/* Memory Capsule SPA — hash router + fetch, no build step. */
const $ = (sel, el = document) => el.querySelector(sel);
const api = async (path, opts) => {
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.json();
};
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const el = html => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstChild; };

let PROJECTS = [];

/* Minimal markdown renderer for chat answers (bold, italic, code, lists,
   headings, [n] citations). Input is escaped first, so output is safe HTML. */
function renderMd(src) {
  const inline = s => s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|\W)\*([^*\n]+)\*(?=\W|$)/g, "$1<em>$2</em>")
    .replace(/\[(\d+)\](?:\[(\d+)\])*/g, m =>
      m.match(/\d+/g).map(n => `<sup class="cite" data-n="${n}">[${n}]</sup>`).join(""));
  const lines = esc(src).split("\n");
  const out = [];
  let list = null; // "ul" | "ol" | null
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const raw of lines) {
    const line = raw.trimEnd();
    const ul = line.match(/^\s*[*-]\s+(.*)/);
    const ol = line.match(/^\s*\d+[.)]\s+(.*)/);
    const h = line.match(/^(#{1,4})\s+(.*)/);
    if (ul || ol) {
      const kind = ul ? "ul" : "ol";
      if (list !== kind) { closeList(); out.push(`<${kind}>`); list = kind; }
      out.push(`<li>${inline((ul || ol)[1])}</li>`);
    } else if (h) {
      closeList(); out.push(`<h4>${inline(h[2])}</h4>`);
    } else if (!line.trim()) {
      closeList();
    } else {
      closeList(); out.push(`<p>${inline(line)}</p>`);
    }
  }
  closeList();
  return out.join("");
}

/* ---------- shared ---------- */

async function loadProjects() {
  PROJECTS = await api("/api/projects");
  document.querySelectorAll("select[id$='-project'], #focus-project").forEach(sel => {
    const keep = sel.id === "focus-project" ? "" : '<option value="">all projects</option>';
    sel.innerHTML = keep + PROJECTS.map(p => `<option>${esc(p)}</option>`).join("");
  });
}

async function loadStats() {
  try {
    const s = await api("/api/stats");
    const g = s.graph || {};
    $("#stats-chip").textContent =
      `${s.sessions_total} sessions · ${g.Fact || 0} facts · ${g.Decision || 0} decisions`;
  } catch { $("#stats-chip").textContent = ""; }
}

function sessionCard(x) {
  const card = el(`<div class="card">
    <div class="kind">SESSION</div>
    <h3 data-id="${esc(x.id || x.session_id)}">${esc(x.title || x.title_hint || x.id || x.session_id)}</h3>
    <p>${esc((x.text || "").slice(0, 260))}</p>
    <div class="meta">
      <span class="chip">${esc(x.project || "?")}</span>
      <span>${esc((x.date || x.started_at || "?").slice(0, 10))}</span>
      ${x.outcome ? `<span>${esc(x.outcome)}</span>` : ""}
    </div></div>`);
  $("h3", card).onclick = () => openSession($("h3", card).dataset.id);
  return card;
}

function factCard(x, withRetire = false) {
  const card = el(`<div class="card">
    <div class="kind fact">FACT</div>
    <p>${esc(x.text)}</p>
    <div class="meta">
      <span class="chip ${x.scope === "global" || !x.project ? "global" : ""}">${esc(x.project || x.scope || "global")}</span>
      ${x.topic ? `<span>${esc(x.topic)}</span>` : ""}
      ${withRetire ? '<button class="btn tiny warn">retire</button>' : ""}
    </div></div>`);
  if (withRetire) $("button", card).onclick = async () => {
    if (!confirm("Retire this fact? It will stop appearing in focus and search.")) return;
    await api("/api/facts/retire", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: x.text }) });
    card.remove();
  };
  return card;
}

async function openSession(id) {
  const data = await api(`/api/session/${id}?raw=true`);
  const c = data.card || {};
  $("#modal-body").innerHTML = `
    <h2>${esc(c.title || id)}</h2>
    <div class="meta"><span class="chip">${esc(c.project || "?")}</span><span>${esc(c.outcome || "")}</span></div>
    <p style="margin:12px 0">${esc(c.narrative || "")}</p>
    ${(c.decisions || []).length ? "<h2>Decisions</h2><ul>" + c.decisions.map(d => `<li><b>${esc(d.text)}</b> — ${esc(d.why)}</li>`).join("") + "</ul>" : ""}
    ${(c.facts || []).length ? "<h2>Facts</h2><ul>" + c.facts.map(f => `<li>${esc(f.text)}</li>`).join("") + "</ul>" : ""}
    ${data.transcript ? `<h2>Transcript${data.transcript_truncated ? " (truncated)" : ""}</h2><pre>${esc(data.transcript)}</pre>` : ""}`;
  $("#modal").classList.remove("hidden");
}

/* ---------- views ---------- */

const views = {
  async search() {
    $("#search-form").onsubmit = async e => {
      e.preventDefault();
      const q = $("#search-q").value.trim();
      if (!q) return;
      const box = $("#search-results");
      box.innerHTML = '<div class="empty">searching…</div>';
      const results = await api(`/api/search?q=${encodeURIComponent(q)}&project=${encodeURIComponent($("#search-project").value)}`);
      box.innerHTML = "";
      if (!results.length) { box.innerHTML = '<div class="empty">Nothing found.</div>'; return; }
      results.forEach(x => box.append(x.kind === "fact" ? factCard(x) : sessionCard(x)));
    };
  },

  async focus() {
    const render = async () => {
      const p = $("#focus-project").value;
      if (!p) return;
      const d = await api(`/api/focus/${encodeURIComponent(p)}`);
      const body = $("#focus-body");
      body.innerHTML = "";
      if (d.digest) body.append(el(`<div class="digest">
        <h2>Digest <small>· ${esc(d.digest.created_at.slice(0, 10))} · ${d.digest.n_cards} sessions</small></h2>
        <p>${esc(d.digest.status || "")}</p>
        ${(d.digest.open_threads || []).length ? "<ul>" + d.digest.open_threads.map(t => `<li>${esc(t)}</li>`).join("") + "</ul>" : ""}
      </div>`));
      const cols = el('<div class="twocol"></div>');
      const left = el('<div class="cards"></div>'), right = el('<div class="cards"></div>');
      d.facts.forEach(f => left.append(factCard(f)));
      d.decisions.forEach(x => right.append(el(`<div class="card">
        <div class="kind">DECISION</div><p><b>${esc(x.text)}</b></p>
        ${x.why ? `<p style="color:var(--muted);font-size:13px">${esc(x.why)}</p>` : ""}</div>`)));
      cols.append(left, right);
      body.append(cols, el("<h2>Recent sessions</h2>"));
      const sess = el('<div class="cards"></div>');
      d.sessions.forEach(s => sess.append(sessionCard(s)));
      body.append(sess);
    };
    $("#focus-project").onchange = render;
    if (PROJECTS.length) { $("#focus-project").value = PROJECTS[0]; render(); }
  },

  async timeline() {
    const load = async () => {
      const qs = new URLSearchParams();
      if ($("#tl-project").value) qs.set("project", $("#tl-project").value);
      if ($("#tl-from").value) qs.set("date_from", $("#tl-from").value);
      if ($("#tl-to").value) qs.set("date_to", $("#tl-to").value + "T23:59:59Z");
      const rows = await api("/api/timeline?" + qs);
      const box = $("#tl-body");
      box.innerHTML = rows.length ? "" : '<div class="empty">No sessions in range.</div>';
      rows.forEach(x => box.append(sessionCard(x)));
      $("#tl-export").onclick = () => {
        const md = rows.map(x =>
          `- **${(x.started_at || "?").slice(0, 10)}** [${x.project || "?"}] ${x.title || x.title_hint || x.session_id}${x.outcome ? ` _(${x.outcome})_` : ""}`
        ).join("\n");
        navigator.clipboard.writeText(md);
        $("#tl-export").textContent = "Copied!";
        setTimeout(() => $("#tl-export").textContent = "Export markdown", 1500);
      };
    };
    $("#tl-go").onclick = load;
    load();
  },

  async facts() {
    const load = async () => {
      const qs = new URLSearchParams();
      if ($("#facts-topic").value) qs.set("topic", $("#facts-topic").value);
      if ($("#facts-scope").value) qs.set("scope", $("#facts-scope").value);
      const rows = await api("/api/facts?" + qs);
      const box = $("#facts-body");
      box.innerHTML = rows.length ? "" : '<div class="empty">No facts.</div>';
      rows.forEach(x => box.append(factCard(x, true)));
    };
    $("#facts-go").onclick = load;
    load();

    const proposals = await api("/api/supersedes");
    if (proposals.length) {
      $("#supersedes-sec").classList.remove("hidden");
      const box = $("#supersedes-body");
      proposals.forEach(p => {
        const card = el(`<div class="card">
          <div class="kind">PROPOSAL</div>
          <p>New info: <b>${esc(p.hint)}</b></p>
          <p style="color:var(--muted);font-size:13px;margin-top:6px">May supersede:</p></div>`);
        (p.candidate_facts || []).forEach(cf => {
          const row = el(`<div class="meta"><span>· ${esc(cf.text)}</span>
            <button class="btn tiny warn">retire old fact</button></div>`);
          $("button", row).onclick = async () => {
            await api("/api/facts/retire", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: cf.text }) });
            row.remove();
          };
          card.append(row);
        });
        box.append(card);
      });
    }
  },

  async services() {
    let timer = null;
    const load = async () => {
      const rows = await api("/api/services");
      const box = $("#svc-body");
      if (!box) { clearInterval(timer); return; }  // navigated away

      // remember open command panels and visible result messages so the
      // periodic rebuild doesn't collapse/clear what the user is reading
      const kept = {};
      box.querySelectorAll(".card.svc").forEach(c => {
        const srcs = {};
        c.querySelectorAll("input.srcbox").forEach(b => srcs[b.dataset.src] = b.checked);
        kept[c.dataset.id] = {
          open: !!c.querySelector("details[open]"),
          result: (r => r && r.textContent)(c.querySelector(".svc-result:not(.hidden)")),
          srcs,
        };
      });

      box.innerHTML = "";
      rows.forEach(s => {
        const prev = kept[s.id] || {};
        const card = el(`<div class="card svc" data-id="${esc(s.id)}">
          <div class="svc-head">
            <span class="dot ${esc(s.status)}"></span>
            <h3 style="cursor:default">${esc(s.name)}</h3>
            <span class="chip">${esc(s.status)}</span>
          </div>
          <p class="svc-detail">${esc(s.detail)}</p>
          <div class="meta actions"></div></div>`);
        const actions = $(".actions", card);

        if (s.stats) {
          const grid = el('<div class="statgrid"></div>');
          Object.entries(s.stats).forEach(([k, v]) =>
            grid.append(el(`<div class="stat"><b>${esc(v)}</b><span>${esc(k)}</span></div>`)));
          card.insertBefore(grid, actions);
        }

        if (s.commands) {
          const det = el(`<details class="cmds"${prev.open ? " open" : ""}><summary>command line</summary></details>`);
          s.commands.forEach(c => det.append(el(
            `<div class="cmdrow"><span>${esc(c.label)}</span><pre>${esc(c.cmd)}</pre></div>`)));
          card.insertBefore(det, actions);
        }

        if (s.id === "ollama" && s.status === "running") {
          const form = el('<div class="modelform"></div>');
          ["map", "reduce", "extract", "embed"].forEach(role => {
            const sel = el(`<label>${role}<select data-role="${role}">` +
              s.available.map(m => `<option ${m === s.models[role] || m.startsWith(s.models[role] + ":") ? "selected" : ""}>${esc(m)}</option>`).join("") +
              "</select></label>");
            form.append(sel);
          });
          const save = el('<button class="btn tiny">save models</button>');
          save.onclick = async () => {
            const body = {};
            form.querySelectorAll("select").forEach(sel => body[sel.dataset.role] = sel.value);
            save.disabled = true;
            try {
              const r = await api("/api/config/models", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
              save.textContent = r.message;
            } catch (err) { save.textContent = err.message; }
            setTimeout(load, 2000);
          };
          form.append(save);
          card.insertBefore(form, actions);
        }

        if (s.id === "sync-job" && s.sources) {
          const srcrow = el('<div class="modelform srcrow"><span class="srclabel">sync what:</span></div>');
          s.sources.forEach(src => {
            const wasChecked = prev.srcs && src.name in prev.srcs
              ? prev.srcs[src.name] : src.enabled;
            const lab = el(`<label class="srcopt"><input type="checkbox" class="srcbox"
              data-src="${esc(src.name)}" ${wasChecked ? "checked" : ""}
              ${src.enabled ? "" : "disabled title='disabled in capsule.toml'"}>${esc(src.name)}</label>`);
            srcrow.append(lab);
          });
          card.insertBefore(srcrow, actions);
        }

        if (s.id === "sync-job" && s.schedule) {
          const sched = el(`<div class="modelform">
            <label>auto-sync daily at<input type="time" value="${esc(s.schedule)}"></label></div>`);
          const save = el('<button class="btn tiny">save schedule</button>');
          save.onclick = async () => {
            save.disabled = true;
            try {
              const r = await api("/api/config/sync-schedule", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ time: $("input", sched).value }) });
              save.textContent = r.message;
            } catch (err) { save.textContent = err.message; }
            setTimeout(load, 2000);
          };
          sched.append(save);
          card.insertBefore(sched, actions);
        }

        const resultBox = el('<div class="svc-result hidden"></div>');
        if (prev.result) {
          resultBox.textContent = prev.result;
          resultBox.classList.remove("hidden");
        }
        s.actions.forEach(a => {
          const btn = el(`<button class="btn tiny ${a === "stop" || a === "disable" ? "warn" : ""}">${esc(a)}</button>`);
          btn.onclick = async () => {
            btn.disabled = true;
            const slow = a === "test";
            if (slow) { resultBox.textContent = "testing (spawns the server, may take ~15s)…"; resultBox.classList.remove("hidden"); }
            try {
              const opts = { method: "POST" };
              if (s.id === "sync-job" && a === "run") {
                const picked = [...card.querySelectorAll("input.srcbox:checked")]
                  .map(b => b.dataset.src);
                const all = card.querySelectorAll("input.srcbox:not(:disabled)").length;
                if (!picked.length) { resultBox.textContent = "pick at least one source"; resultBox.classList.remove("hidden"); btn.disabled = false; return; }
                if (picked.length < all) {
                  opts.headers = { "Content-Type": "application/json" };
                  opts.body = JSON.stringify({ sources: picked });
                }
              }
              const r = await api(`/api/services/${s.id}/${encodeURIComponent(a)}`, opts);
              resultBox.textContent = r.message;
            } catch (err) { resultBox.textContent = err.message; }
            resultBox.classList.remove("hidden");
            btn.disabled = false;
            if (!slow) setTimeout(load, 2500);
          };
          actions.append(btn);
        });
        card.append(resultBox);
        box.append(card);
      });
    };
    $("#svc-refresh").onclick = load;
    await load();
    timer = setInterval(load, 8000);
  },

  async chat() {
    $("#chat-form").onsubmit = async e => {
      e.preventDefault();
      const q = $("#chat-q").value.trim();
      if (!q) return;
      $("#chat-q").value = "";
      const log = $("#chat-log");
      log.append(el(`<div class="msg user">${esc(q)}</div>`));
      const pending = el('<div class="msg bot pending">thinking (local 27B model, can take a minute)…</div>');
      log.append(pending);
      pending.scrollIntoView();
      try {
        const r = await api("/api/chat", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: q, project: $("#chat-project").value || null }),
        });
        pending.classList.remove("pending");
        pending.innerHTML = renderMd(r.answer);
        pending.querySelectorAll(".cite").forEach(cite => {
          const src = r.sources[Number(cite.dataset.n) - 1];
          if (src && src.kind === "session" && src.id) {
            cite.classList.add("linked");
            cite.title = src.title || "open session";
            cite.onclick = () => openSession(src.id);
          } else if (src) {
            cite.title = src.text || "";
          }
        });
      } catch (err) {
        pending.textContent = "Error: " + err.message;
      }
    };
  },
};

/* ---------- router ---------- */

async function route() {
  const name = (location.hash || "#search").slice(1);
  const tpl = $(`#tpl-${name}`) || $("#tpl-search");
  $("#main").replaceChildren(tpl.content.cloneNode(true));
  document.querySelectorAll("#nav a").forEach(a =>
    a.classList.toggle("active", a.getAttribute("href") === "#" + name));
  await loadProjects();
  await (views[name] || views.search)();
}

$("#modal-close").onclick = () => $("#modal").classList.add("hidden");
$("#modal").onclick = e => { if (e.target.id === "modal") $("#modal").classList.add("hidden"); };
window.addEventListener("hashchange", route);
loadStats();
route();
