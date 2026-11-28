// FirstPR web client. Everything from the server is inserted with textContent, never innerHTML:
// issue titles and model output come from strangers.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("form"), go = $("go"), stop = $("stop"), msg = $("msg"), logEl = $("log");
let source = null, runId = null;

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined && text !== null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}

function setMessage(text, isError) {
  msg.textContent = text || "";
  msg.className = "msg" + (isError ? " err" : "");
}

function appendLog(line) {
  const nearBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 40;
  logEl.append(line + "\n");
  if (nearBottom) logEl.scrollTop = logEl.scrollHeight;
}

function list(items, ordered, asCode) {
  if (!items || !items.length) return el("p", "None", "hint");
  const l = el(ordered ? "ol" : "ul");
  for (const item of items) {
    const li = el("li");
    li.append(asCode ? el("code", item) : document.createTextNode(item));
    l.append(li);
  }
  return l;
}

function section(card, title, body) {
  card.append(el("h4", title));
  card.append(typeof body === "string" ? el("p", body) : body);
}

const VERIFICATION = {
  reproduced: "Bug reproduced in sandbox",
  ran_tests: "Tests run in sandbox",
  read_only: "Checked by reading code",
};

function renderBrief(b) {
  $("results").hidden = false;
  const card = el("article", null, "panel card");
  card.append(el("h3", b.title));
  const meta = el("div", null, "meta");
  const link = el("a", `${b.repo} — open the issue`);
  // Only link to GitHub, whatever the model wrote.
  if (/^https:\/\/github\.com\//.test(b.issue_url)) { link.href = b.issue_url; link.rel = "noopener"; }
  meta.append(link);
  const d = Math.max(1, Math.min(5, b.difficulty | 0));
  meta.append(el("span", "Difficulty " + "★".repeat(d) + "☆".repeat(5 - d)));
  meta.append(el("span", VERIFICATION[b.verification] || b.verification, "badge " + b.verification));
  card.append(meta);
  section(card, "Why it fits you", b.fit_reason);
  section(card, "What's going on", b.summary);
  section(card, "Files to look at", list(b.relevant_files, false, true));
  section(card, "Get it running", list(b.setup_steps, true));
  section(card, "Suggested approach", list(b.suggested_approach, true));
  if (b.open_questions && b.open_questions.length) section(card, "Open questions", list(b.open_questions));
  if (b.markdown) card.append(briefActions(b));
  $("cards").append(card);
}

function slug(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "brief";
}

function briefActions(b) {
  const row = el("div", null, "actions");
  const copy = el("button", "Copy as Markdown", "secondary");
  copy.type = "button";
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(b.markdown);
      copy.textContent = "Copied ✓";
    } catch {
      copy.textContent = "Copy failed: use Download";
    }
    setTimeout(() => { copy.textContent = "Copy as Markdown"; }, 2000);
  });
  const download = el("a", "Download .md", "button-link");
  download.href = URL.createObjectURL(new Blob([b.markdown], { type: "text/markdown" }));
  download.download = `${slug(b.repo + "-" + b.title)}.md`;
  row.append(copy, download);
  return row;
}

function finish() {
  if (source) source.close();
  source = null;
  go.disabled = false;
  stop.hidden = true;
  refreshStatus();
}

function listen(id) {
  source = new EventSource(`/api/runs/${encodeURIComponent(id)}/events`);
  source.addEventListener("log", (e) => appendLog(JSON.parse(e.data)));
  source.addEventListener("brief", (e) => renderBrief(JSON.parse(e.data)));
  source.addEventListener("done", (e) => {
    const d = JSON.parse(e.data);
    const s = $("summary");
    s.replaceChildren(el("p", d.summary || "Done."));
    s.append(el("p", `${d.briefs} brief(s) · ${d.turns} turns · about $${d.cost_usd.toFixed(2)}`, "hint"));
    if (!d.briefs) setMessage("No issue held up this time. Try a broader profile or another language.");
  });
  source.addEventListener("error", (e) => {
    if (e.data) setMessage(JSON.parse(e.data), true);  // server-sent error event
  });
  source.addEventListener("end", finish);
}

async function refreshStatus() {
  try {
    const r = await fetch("/api/status");
    const s = await r.json();
    $("status").textContent = `${s.active_runs}/${s.max_concurrent} runs active · $${s.budget_left_usd.toFixed(2)} of today's demo budget left`;
  } catch { /* status is decoration only */ }
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  setMessage("");
  go.disabled = true;
  logEl.textContent = "";
  $("summary").replaceChildren();
  $("cards").replaceChildren();
  $("results").hidden = true;
  try {
    const r = await fetch("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        profile: $("profile").value.trim(),
        language: $("language").value.trim(),
        count: Number($("count").value),
      }),
    });
    const body = await r.json();
    if (!r.ok) {
      const detail = Array.isArray(body.detail) ? "Check the form: " + body.detail.map((d) => d.msg).join("; ") : body.detail;
      throw new Error(detail || `Request failed (${r.status})`);
    }
    runId = body.id;
    $("progress").hidden = false;
    stop.hidden = false;
    listen(runId);
  } catch (err) {
    setMessage(err.message, true);
    go.disabled = false;
  }
});

stop.addEventListener("click", async () => {
  if (!runId) return;
  stop.disabled = true;
  appendLog("⏹ stopping after the current step…");
  try { await fetch(`/api/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" }); } finally { stop.disabled = false; }
});

refreshStatus();
