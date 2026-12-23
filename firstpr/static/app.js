// FirstPR web client. Everything from the server is inserted with textContent, never innerHTML:
// issue titles and model output come from strangers.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("form"), go = $("go"), stop = $("stop"), msg = $("msg"), logEl = $("log");
const progress = $("progress");
const blobUrls = [];  // object URLs behind "Download .md" links
let source = null, runId = null, timer = null, startedAt = 0;
let starting = false;      // a new run was asked for and the server hasn't answered yet
let seen = -1;             // id of the last event shown, so a replay adds nothing twice
let outcome = "Finished";  // the progress title once the run ends
let failures = 0;          // reconnects in a row that didn't get a stream

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined && text !== null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}

function svg(paths, size = 14) {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("width", size); s.setAttribute("height", size);
  s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("aria-hidden", "true");
  for (const d of paths) {
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", d); p.setAttribute("fill", "none"); p.setAttribute("stroke", "currentColor");
    p.setAttribute("stroke-width", "1.5"); p.setAttribute("stroke-linecap", "round");
    p.setAttribute("stroke-linejoin", "round");
    s.append(p);
  }
  return s;
}
const ICON_REPO = ["M3.5 2.5h8a1 1 0 0 1 1 1v9.5h-8.5a1.5 1.5 0 0 1 0-3h8.5", "M3.5 2.5v9"];
const ICON_OUT = ["M9 3h4v4", "M13 3 7.5 8.5", "M11.5 9.5v3a.5.5 0 0 1-.5.5H3.5a.5.5 0 0 1-.5-.5V5a.5.5 0 0 1 .5-.5h3"];

function setMessage(text, isError) {
  msg.textContent = text || "";
  msg.className = "msg" + (isError ? " err" : "");
}

// ---- Activity timeline -------------------------------------------------------------------
// The agent logs "<emoji> <verb>: <detail>". Show a plain label and the detail.
const KINDS = [
  ["🔎", "Search", "step"], ["💬", "Read issue", "step"], ["📥", "Clone", "step"],
  ["📂", "List files", "step"], ["📄", "Open file", "step"], ["🔍", "Search code", "step"],
  ["🧪", "Run", "step"], ["✅", "Brief", "brief"], ["💭", "Thinking", "note"],
  ["🤖", "Model", "setup"], ["🐳", "Sandbox", "setup"], ["📖", "Sandbox", "setup"],
  ["📏", "Context", "setup"], ["⚙️", "Adjusting", "warn"], ["⏹", "Stopped", "warn"],
  ["🔌", "Connection", "warn"],
];

function parseLog(line) {
  for (const [emoji, label, kind] of KINDS) {
    if (line.startsWith(emoji)) {
      let text = line.slice(emoji.length).trim();
      if (kind === "step" || kind === "brief" || label === "Model") {
        text = text.replace(/^[a-z ]+?(\s*\(network\))?:\s*/i, "");
      }
      return { label, kind, text };
    }
  }
  return { label: "", kind: "note", text: line };
}

function appendLog(line) {
  const nearBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 40;
  const { label, kind, text } = parseLog(String(line));
  const li = el("li", null, kind);
  li.append(el("span", label, "t-label"), el("span", text, "t-text"));
  logEl.append(li);
  if (nearBottom) logEl.scrollTop = logEl.scrollHeight;
}

// ---- Small, safe rich text: **bold**, `code` and line breaks, built as DOM nodes ----------
function inline(target, text) {
  for (const part of String(text || "").split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
    if (!part) continue;
    if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) target.append(el("strong", part.slice(2, -2)));
    else if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) target.append(el("code", part.slice(1, -1)));
    else target.append(document.createTextNode(part));
  }
  return target;
}

function richText(container, text) {
  const normalized = String(text || "").replace(/\s+-\s+(?=\*\*)/g, "\n");
  for (const para of normalized.split(/\n+/)) {
    if (para.trim()) container.append(inline(el("p"), para));
  }
}

// ---- Brief cards ------------------------------------------------------------------------
const VERIFICATION = {
  reproduced: ["Bug reproduced in a sandbox", "ok"],
  ran_tests: ["Tests run in a sandbox", "ok"],
  read_only: ["Checked by reading the code", ""],
};
const LEVELS = ["", "Trivial", "Easy", "Moderate", "Challenging", "Hard"];

function list(items, kind) {
  if (!items || !items.length) return el("p", "None", "none");
  const l = el(kind === "ol" ? "ol" : "ul", null, kind === "files" ? "files" : "");
  for (const item of items) {
    const li = el("li");
    if (kind === "files") li.append(el("code", item));
    else inline(li, item);
    l.append(li);
  }
  return l;
}

function block(title, body) {
  const b = el("div", null, "block");
  b.append(el("h4", title));
  b.append(typeof body === "string" ? inline(el("p"), body) : body);
  return b;
}

function renderBrief(b) {
  $("results").hidden = false;
  const card = el("article", null, "brief");

  const head = el("header", null, "brief-head");
  const repo = el("div", null, "brief-repo");
  const num = (String(b.issue_url).match(/\/issues\/(\d+)/) || [])[1];
  repo.append(svg(ICON_REPO), el("span", b.repo + (num ? ` · #${num}` : "")));
  head.append(repo, el("h3", b.title));

  const tags = el("div", null, "tags");
  const d = Math.max(1, Math.min(5, b.difficulty | 0));
  const diff = el("span", null, "tag");
  const dots = el("span", null, "dots");
  for (let i = 1; i <= 5; i++) dots.append(el("i", null, i <= d ? "on" : ""));
  diff.append(dots, document.createTextNode(LEVELS[d]));
  diff.title = `Difficulty ${d} of 5`;
  const [vText, vCls] = VERIFICATION[b.verification] || [b.verification, ""];
  tags.append(diff, el("span", vText, "tag " + vCls));
  head.append(tags);
  card.append(head);

  const body = el("div", null, "brief-body");
  body.append(block("Why it fits you", b.fit_reason));
  body.append(block("What's going on", b.summary));
  body.append(block("Files to change", list(b.files_to_change, "files")));
  if (b.files_to_read && b.files_to_read.length) body.append(block("Read first", list(b.files_to_read, "files")));
  const two = el("div", null, "two");
  two.append(block("Get it running", list(b.setup_steps, "ol")));
  two.append(block("Suggested approach", list(b.suggested_approach, "ol")));
  body.append(two);
  if (b.evidence) body.append(block("Evidence", el("pre", b.evidence, "evidence")));
  if (b.open_questions && b.open_questions.length) body.append(block("Open questions", list(b.open_questions)));
  card.append(body);

  card.append(briefActions(b));
  $("cards").append(card);
}

function slug(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "brief";
}

function briefActions(b) {
  const row = el("footer", null, "brief-actions");
  // Only link to GitHub, whatever the model wrote.
  if (/^https:\/\/github\.com\//.test(b.issue_url)) {
    const open = el("a", "Open the issue", "btn btn-primary");
    open.href = b.issue_url; open.rel = "noopener"; open.target = "_blank";
    open.append(svg(ICON_OUT));
    row.append(open);
  }
  if (b.markdown) {
    const copy = el("button", "Copy as Markdown", "btn btn-quiet");
    copy.type = "button";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(b.markdown);
        copy.textContent = "Copied";
      } catch {
        copy.textContent = "Copy failed: use Download";
      }
      setTimeout(() => { copy.textContent = "Copy as Markdown"; }, 2000);
    });
    const download = el("a", "Download .md", "link");
    download.href = URL.createObjectURL(new Blob([b.markdown], { type: "text/markdown" }));
    blobUrls.push(download.href);
    download.download = `${slug(b.repo + "-" + b.title)}.md`;
    row.append(copy, download);
  }
  return row;
}

// ---- Run lifecycle ----------------------------------------------------------------------
function fmtElapsed(ms) {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function setRunning(running) {
  progress.classList.toggle("is-running", running);
  progress.classList.toggle("is-done", !running);
  go.disabled = running || starting;
  for (const id of ["profile", "language", "count", "issue"]) $(id).disabled = running;
  if (!running) syncIssueMode();  // keep the count locked while an issue URL is filled in
  stop.hidden = !running;
  clearInterval(timer);
  if (running) {
    startedAt = Date.now();
    $("elapsed").textContent = "0:00";
    timer = setInterval(() => { $("elapsed").textContent = fmtElapsed(Date.now() - startedAt); }, 1000);
  }
}

function clearRun() {
  logEl.replaceChildren();
  $("summary").replaceChildren();
  blobUrls.splice(0).forEach((u) => URL.revokeObjectURL(u));  // free the last run's downloads
  $("cards").replaceChildren();
  $("results").hidden = true;
  seen = -1;
  failures = 0;
  outcome = "Finished";
}

function finish() {
  if (source) source.close();
  source = null;
  setRunning(false);
  $("progress-title").textContent = outcome;
  refreshStatus();
}

// The server no longer knows this run. Whatever it already showed stays on the page.
function runLost() {
  runId = null;
  forgetRun();
  outcome = "Interrupted";
  finish();
  setMessage("This run was lost: the server restarted, or the run ended over an hour ago. Please start a new one.", true);
}

// Why a run ended without a brief.
function noBriefMessage(d) {
  if (d.stopped === "time") return "This run reached its time limit before it wrote a brief. The AI service may be slow right now, so try again later.";
  if (d.stopped === "abandoned") return "This run was stopped because its page was closed or offline for over a minute. Start it again and keep the page open.";
  if (d.stopped) return "This run was stopped before it wrote a brief.";
  if (d.issue) return "No brief for this issue. The summary below says why.";
  return "No issue held up this time. Try a broader profile or another language.";
}

function listen(id) {
  if (source) source.close();
  const es = source = new EventSource(`/api/runs/${encodeURIComponent(id)}/events`);
  const isNew = (e) => {
    if (es !== source || Number(e.lastEventId) <= seen) return false;
    seen = Number(e.lastEventId);
    return true;
  };
  es.addEventListener("log", (e) => { if (isNew(e)) appendLog(JSON.parse(e.data)); });
  es.addEventListener("brief", (e) => { if (isNew(e)) renderBrief(JSON.parse(e.data)); });
  es.addEventListener("done", (e) => {
    if (!isNew(e)) return;
    const d = JSON.parse(e.data);
    const s = $("summary");
    s.replaceChildren();
    richText(s, d.summary || "Done.");
    const cost = d.cost_usd > 0 ? ` · about $${d.cost_usd.toFixed(2)}` : "";
    const took = d.duration_s != null ? d.duration_s * 1000 : Date.now() - startedAt;
    s.append(el("p", `${d.briefs} brief${d.briefs === 1 ? "" : "s"} · ${d.turns} steps · ${fmtElapsed(took)}${cost}`, "stats"));
    if (d.stopped) outcome = "Stopped";
    setMessage(d.briefs ? "" : noBriefMessage(d));
  });
  es.addEventListener("error", (e) => {
    if (e.data) {  // sent by the server: the run failed
      if (!isNew(e)) return;
      outcome = "Failed";
      setMessage(JSON.parse(e.data), true);
    } else if (es === source) {
      // A dropped connection. EventSource retries by itself, unless the answer wasn't a 200.
      $("progress-title").textContent = "Reconnecting";
      if (es.readyState === EventSource.CLOSED) recover(id);
    }
  });
  es.addEventListener("open", () => {
    if (es !== source) return;
    if (failures >= NOTICE_AFTER) appendLog("🔌 connected again");
    failures = 0;
    if ($("progress-title").textContent === "Reconnecting") $("progress-title").textContent = "Working";
  });
  es.addEventListener("end", () => { if (es === source) finish(); });
}

// EventSource gives up for good on a 404 (the server restarted and lost the run), a proxy's 502
// or a refused stream (too many open). Ask what became of the run and pick it up from there.
const NOTICE_AFTER = 3;
async function recover(id) {
  source = null;
  failures += 1;
  if (failures === NOTICE_AFTER) appendLog("🔌 can't get live updates right now; still trying…");
  // At most 15 s apart: the server stops a run nobody has asked about for 90 s.
  await new Promise((resolve) => setTimeout(resolve, Math.min(1000 * 2 ** (failures - 1), 15000)));
  if (id !== runId || source) return;  // the page moved on to another run
  const r = await fetch(`/api/runs/${encodeURIComponent(id)}`).catch(() => null);
  if (id !== runId || source) return;
  if (r && r.status === 404) runLost();
  else if (r && r.ok) listen(id);  // replays from the start; `seen` skips what's already shown
  else recover(id);
}

async function refreshStatus() {
  try {
    const r = await fetch("/api/status");
    const s = await r.json();
    const budget = s.provider === "anthropic" ? ` · $${s.budget_left_usd.toFixed(2)} left today` : "";
    $("status").textContent = `${s.active_runs} of ${s.max_concurrent} running${budget}`;
  } catch { /* status is decoration only */ }
}

// The server's own error message, or a readable one when a proxy answered instead (HTML, not JSON).
async function errorText(r) {
  const { detail } = await r.json().catch(() => ({}));
  if (Array.isArray(detail)) return "Check the form: " + detail.map((d) => d.msg).join("; ");
  return detail || "The server is waking up or busy. Try again in a minute.";
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  setMessage("");
  starting = go.disabled = true;
  try {
    const r = await fetch("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        profile: $("profile").value.trim(),
        language: $("language").value.trim(),
        count: Number($("count").value),
        issue_url: $("issue").value.trim(),
      }),
    }).catch(() => { throw new Error("Couldn't reach the server. Check your connection and try again."); });
    if (!r.ok) throw new Error(await errorText(r));
    const { id } = await r.json();
    clearRun();  // only now: a refused start keeps the last run's briefs on the page
    runId = id;
    rememberRun(runId);
    progress.hidden = false;
    document.body.classList.add("has-run");
    $("progress-title").textContent = "Working";
    setRunning(true);
    progress.scrollIntoView({ behavior: "smooth", block: "start" });
    listen(runId);
  } catch (err) {
    setMessage(err.message, true);
    go.disabled = false;
  } finally {
    starting = false;
  }
});

stop.addEventListener("click", async () => {
  const id = runId;
  if (!id) return;
  stop.disabled = true;
  setMessage("");
  appendLog("⏹ stopping after the current step…");
  const r = await fetch(`/api/runs/${encodeURIComponent(id)}/cancel`, { method: "POST" }).catch(() => null);
  stop.disabled = false;
  if (id !== runId || (r && r.ok)) return;
  if (r && r.status === 404) runLost();
  else setMessage("Couldn't reach the server to stop this run. Try again in a moment.", true);
});

// A pasted issue URL switches the form to "brief this one issue": no search, one brief, and the
// profile becomes optional (docs/design/brief-one-issue.md).
const PROFILE_HINT = $("profile").placeholder;
function syncIssueMode() {
  const has = $("issue").value.trim() !== "";
  $("profile").required = !has;
  $("profile").placeholder = has
    ? "Optional: a line about you, so the brief can say why this issue fits you"
    : PROFILE_HINT;
  $("count").disabled = has;
  if (has) $("count").value = "1";
  go.textContent = has ? "Brief this issue" : "Find my first PR";
}
$("issue").addEventListener("input", syncIssueMode);
syncIssueMode();

// ---- Run links: ?run=<id> survives a reload and can be shared ------------------------------
const RUN_ID = /^[A-Za-z0-9_-]{10,64}$/;

function rememberRun(id) {
  const url = new URL(location.href);
  url.searchParams.set("run", id);
  history.replaceState(null, "", url);
  $("copy-link").hidden = false;
}

function forgetRun() {
  const url = new URL(location.href);
  url.searchParams.delete("run");
  history.replaceState(null, "", url);
  $("copy-link").hidden = true;
}

$("copy-link").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  try {
    await navigator.clipboard.writeText(location.href);
    btn.textContent = "Link copied";
  } catch {
    btn.textContent = "Copy the address bar";
  }
  setTimeout(() => { btn.textContent = "Copy link"; }, 2000);
});

async function resumeFromUrl() {
  const id = new URLSearchParams(location.search).get("run");
  if (!id) return;
  if (!RUN_ID.test(id)) { forgetRun(); return; }
  try {
    const r = await fetch(`/api/runs/${encodeURIComponent(id)}`);
    if (runId || starting) return;  // a new run was started while this one was being looked up
    if (r.status === 404) {
      forgetRun();
      setMessage("That run's results are gone: they're kept for about an hour, and a server restart clears them. Start a new run below.");
      return;
    }
    if (!r.ok) throw new Error(`run lookup failed (${r.status})`);
    const info = await r.json();
    if (runId || starting) return;
    runId = id;
    $("copy-link").hidden = false;
    progress.hidden = false;
    document.body.classList.add("has-run");
    $("progress-title").textContent = info.done ? "Finished" : "Working";
    startedAt = Date.now() - info.elapsed_s * 1000;
    if (!info.done) {
      setRunning(true);
      startedAt = Date.now() - info.elapsed_s * 1000;  // setRunning resets the clock
    }
    listen(id);
  } catch {  // offline or the server is waking up. The link may be fine, so keep it
    if (runId || starting) return;
    setMessage("Couldn't load the run in this link. Reload the page in a minute to try again.", true);
  }
}

$("how-toggle").addEventListener("click", (e) => {
  const open = e.currentTarget.getAttribute("aria-expanded") !== "true";
  e.currentTarget.setAttribute("aria-expanded", String(open));
  $("how").hidden = !open;
});

for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    $("profile").value = chip.dataset.profile || "";
    $("language").value = chip.dataset.language || "";
    $("profile").focus();
  });
}

refreshStatus();

resumeFromUrl();
