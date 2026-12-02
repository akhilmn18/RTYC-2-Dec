/* Factored! front end. Renders everything from the run state the server returns;
   server-sent events only tell the screen when to fetch it again. */
(function () {
  "use strict";
  var app = document.getElementById("app");
  var S = { info: null, run: null, es: null, timer: null, depth: "standard", open: {}, editing: {}, baseline: null,
            baselineQ: null, preview: "", busy: false, err: "" };

  var LABEL = { STRONG: "Validated", THIN: "Partly backed", CONFLICTED: "Disputed", MISSING: "No data",
                NOT_COVERING: "Not covering", PENDING: "Planned" };
  var COUNTERS = [["VALIDATED", "STRONG", "Validated"], ["PARTLY", "THIN", "Partly backed"], ["DISPUTED", "CONFLICTED", "Disputed"],
                  ["NO_DATA", "MISSING", "No data"], ["NOT_COVERING", "NOT_COVERING", "Not covering"]];
  var SAMPLES = ["Quick commerce in India: market size and profitability",
                 "Is India's EV two-wheeler market growing faster than China's?",
                 "Demand for millet-based packaged foods in Indian cities"];

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function icon(n) { return '<i data-lucide="' + n + '"></i>'; }
  function icons() { if (window.lucide) window.lucide.createIcons(); }
  function toast(msg) { var t = document.getElementById("toast"); t.textContent = msg; t.classList.add("on");
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.remove("on"); }, 2600); }

  function api(method, path, body) {
    return fetch(path, { method: method, headers: body ? { "Content-Type": "application/json" } : {},
                         body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) throw new Error(j.detail || ("Request failed (" + r.status + ")")); return j; }); });
  }

  /* ---------------------------------------------------------------- routing */
  function route() {
    var m = location.pathname.match(/^\/run\/([a-z0-9]+)(\/approve)?/);
    if (location.pathname === "/brief") { closeStream(); S.run = null; return renderBrief(); }
    if (!m) { closeStream(); S.run = null; return renderEnter(); }
    var id = m[1], screen = m[2] ? "approve" : "research";
    S.screen = screen;
    if (!S.run || S.run.id !== id) { app.innerHTML = loading("Loading research"); S.baseline = null; }
    refresh(id).then(function () { openStream(id); });
  }
  function go(path) { history.pushState({}, "", path); window.scrollTo(0, 0); route(); }
  window.addEventListener("popstate", route);
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[data-go]");
    if (a) { e.preventDefault(); go(a.getAttribute("href")); }
  });

  function header(step) {
    var names = ["Enter", "Brief", "Research", "Approve & export"];
    document.getElementById("steps").innerHTML = names.map(function (n, i) {
      var cls = i + 1 === step ? "on" : (i + 1 < step ? "done" : "");
      return '<li class="' + cls + '"><span class="n">' + (i + 1) + "</span>" + n + "</li>"; }).join("");
    document.getElementById("steps-m").textContent = "Step " + step + " of 4";
    document.getElementById("progress").style.width = (step / 4 * 100) + "%";
  }
  function demoBanner() {
    var d = document.getElementById("demo");
    if (S.info && S.info.mock) {
      d.hidden = false;
      d.innerHTML = "<b>Demo mode.</b> No API key is set, so Factored! runs a labelled sample through the real pipeline. Sample sources are placeholders, not research.";
    } else d.hidden = true;
  }
  function loading(t) { return '<div class="wrap loading"><span class="spin"></span>' + esc(t) + "…</div>"; }

  /* ---------------------------------------------------------------- stream */
  function closeStream() { if (S.es) { S.es.close(); S.es = null; } }
  function openStream(id) {
    if (S.es && S.es._id === id) return;
    closeStream();
    var es = new EventSource("/api/runs/" + id + "/events?start=" + (S.run ? S.run.n_events : 0));
    es._id = id; S.es = es;
    es.onmessage = function (m) {
      var ev; try { ev = JSON.parse(m.data); } catch (x) { return; }
      if (ev.type === "error") toast(ev.message);
      clearTimeout(S.timer); S.timer = setTimeout(function () { refresh(id); }, 120);
    };
  }
  function refresh(id) {
    return api("GET", "/api/runs/" + id).then(function (run) {
      S.run = run;
      if (S.screen === "approve") renderApprove(); else renderResearch();
    }).catch(function (e) { app.innerHTML = '<div class="wrap band"><h2 class="sec">' + esc(e.message) + '</h2><p><a href="/" data-go>Start a new research run</a></p></div>'; });
  }

  /* ================================================================ SCREEN 1 · ENTER */
  function renderEnter() {
    header(1); demoBanner(); document.title = "Factored! · research that shows its holes";
    var depths = [["quick", "Quick", "3 parts"], ["standard", "Standard", "5 parts"], ["deep", "Deep", "7 parts"]];
    app.innerHTML =
      '<section class="band"><div class="wrap enter-grid"><div>' +
        '<div class="eyebrow muted">Research harness · plan, check, you decide</div>' +
        '<h1 class="display" style="margin-top:14px">Research that tells you what it <mark>couldn\'t find.</mark></h1>' +
        '<p class="tagline"><span>The biggest risk isn\'t a wrong answer.</span> <span>It\'s believing it\'s complete.</span></p>' +
        '<form class="enter-form" id="f" novalidate>' +
          '<label class="field"><span class="label">Topic</span>' +
            '<input class="input lg" id="topic" autocomplete="off" maxlength="300" placeholder="What do you want researched?"></label>' +

          '<div class="field"><span class="label">Depth</span><div class="pills" role="group" aria-label="Depth">' +
            depths.map(function (d) { return '<button type="button" class="pill" data-depth="' + d[0] + '" aria-pressed="' + (S.depth === d[0]) + '">' + d[1] + "<small>" + d[2] + "</small></button>"; }).join("") +
          "</div></div>" +
          '<button class="btn accent" id="go" type="submit" disabled>Plan my research ' + icon("arrow-right") + "</button>" +
          '<div class="help" id="help">Type a topic first</div><div class="err" id="err"></div><div id="gate"></div>' +
        "</form>" +
        '<div style="margin-top:28px"><div class="label muted" style="margin-bottom:10px">Try one</div><div class="pills">' +
          SAMPLES.map(function (s) { return '<button type="button" class="chip" data-sample="' + esc(s) + '">' + icon("corner-down-right") + esc(s) + "</button>"; }).join("") +
        "</div></div>" +
      "</div>" +
      '<div class="card"><div class="eyebrow">What Factored! will not do</div><ul class="rules-list" style="margin-top:8px">' +
        rule("eye-off", "Hide what it couldn't find. Every part gets a status, and gaps are listed.") +
        rule("git-compare", "Pick a side quietly. When sources disagree you see every position.") +
        rule("copy", "Count five copies of one report as five sources. It counts origins.") +
        rule("brain", "Use its own memory as evidence. A claim without a page is not used.") +
        rule("hand", "Choose for you. Research pauses until you decide. No default, no timeout.") +
      "</ul></div></div></section>" +
      '<section class="band" data-theme="ink"><div class="wrap"><div class="eyebrow" style="color:var(--g400);margin-bottom:16px">How it works</div><div class="howto">' +
        step("00", "Brief", "Factored! asks why, for whom and through which lens, before anything else.") +
        step("01", "Plan", "The topic is split into parts before any search.") +
        step("02", "Research", "Each part is searched twice: the main view and the counter view.") +
        step("03", "You decide", "Where sources disagree, research pauses for your call.") +
        step("04", "Report", "You approve each part and export a document that shows its gaps.") +
      "</div></div></section>";
    function rule(i, t) { return "<li>" + icon(i) + "<span>" + t + "</span></li>"; }
    function step(n, t, d) { return '<div><span class="n">' + n + "</span><b>" + t + "</b><p>" + d + "</p></div>"; }
    icons();
    var topic = document.getElementById("topic"), btn = document.getElementById("go"), help = document.getElementById("help");
    function sync() { var ok = topic.value.trim().length >= 3; btn.disabled = !ok || S.busy; help.style.visibility = ok ? "hidden" : "visible"; }
    topic.addEventListener("input", sync); topic.focus();
    app.querySelectorAll("[data-depth]").forEach(function (b) { b.onclick = function () {
      S.depth = b.dataset.depth; app.querySelectorAll("[data-depth]").forEach(function (x) { x.setAttribute("aria-pressed", x === b); }); }; });
    app.querySelectorAll("[data-sample]").forEach(function (b) { b.onclick = function () { topic.value = b.dataset.sample; sync(); topic.focus(); }; });
    document.getElementById("f").onsubmit = function (e) {
      e.preventDefault(); if (btn.disabled) return;
      S.busy = true; btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Checking the question…';
      document.getElementById("err").textContent = ""; document.getElementById("gate").innerHTML = "";
      var t = topic.value.trim();
      api("POST", "/api/check", { topic: t })
        .then(function (r) {
          S.busy = false; btn.innerHTML = "Plan my research " + icon("arrow-right"); sync();
          if (r.valid) { S.pending = { topic: t, depth: S.depth, check: r, answers: {}, notes: "", draft: null };
            sessionStorage.setItem("skeptic.pending", JSON.stringify(S.pending)); go("/brief"); return; }
          document.getElementById("gate").innerHTML = '<div class="card em gate"><div class="eyebrow" style="color:var(--red)">' + icon("circle-slash") + " Not started</div>" +
            '<h3 style="font-size:22px;margin:8px 0 6px">' + (r.kind === "refused" ? esc(r.why) : "This doesn't look like a research question.") + "</h3>" +
            (r.kind === "refused" ? "" : '<p style="margin:0 0 12px;color:var(--g600)">' + esc(r.why) + "</p>") +
            (r.suggestions.length ? '<div class="label muted" style="margin-bottom:8px">Did you mean</div><div class="pills">' + r.suggestions.map(function (x) {
              return '<button type="button" class="chip" data-suggest="' + esc(x) + '">' + icon("corner-down-right") + esc(x) + "</button>"; }).join("") + "</div>" : "") + "</div>";
          app.querySelectorAll("[data-suggest]").forEach(function (b) { b.onclick = function () { topic.value = b.dataset.suggest; sync(); topic.focus(); document.getElementById("gate").innerHTML = ""; }; });
          icons();
        })
        .catch(function (e) { S.busy = false; document.getElementById("err").textContent = e.message; btn.innerHTML = "Plan my research " + icon("arrow-right"); sync(); icons(); });
    };
  }

  /* ================================================================ SCREEN 2 · BRIEF */
  function renderBrief() {
    header(2); demoBanner(); document.title = "Brief · Factored!";
    if (!S.pending) { try { S.pending = JSON.parse(sessionStorage.getItem("skeptic.pending")); } catch (x) { S.pending = null; } }
    var P = S.pending;
    if (!P || !P.check) { history.replaceState({}, "", "/"); return renderEnter(); }
    function save() { sessionStorage.setItem("skeptic.pending", JSON.stringify(P)); }
    var qs = P.check.questions;
    var qhtml = qs.map(function (q, i) {
      var a = P.answers[q.id], sel = function (o) { return q.multi ? (a || []).indexOf(o) >= 0 : a === o; };
      var other = q.multi ? (a || []).filter(function (x) { return q.options.indexOf(x) < 0; })[0] : (a && q.options.indexOf(a) < 0 ? a : "");
      return '<div class="card bq"><div class="eyebrow muted">' + (i < 3 ? "Question " + (i + 1) : "About this topic") + (q.multi ? " · pick any" : "") + "</div>" +
        '<h3 class="bqh">' + esc(q.q) + "</h3>" +
        '<div class="pills">' + q.options.map(function (o) { return '<button type="button" class="pill" data-q="' + q.id + '" data-o="' + esc(o) + '" aria-pressed="' + sel(o) + '">' + esc(o) + "</button>"; }).join("") + "</div>" +
        '<input class="input" style="margin-top:10px" data-other="' + q.id + '" placeholder="Or type your own" maxlength="120" value="' + esc(other || "") + '"></div>'; }).join("");
    var d = P.draft;
    var draftHtml = !d ? "" :
      '<section class="card em" id="draft" style="margin-top:28px"><div class="eyebrow">' + icon("compass") + " Your research brief · check it, edit it, confirm it</div>" +
        '<label class="field" style="margin-top:14px"><span class="label">What this research is for</span><textarea class="input" id="d-summary" rows="2">' + esc(d.summary) + "</textarea></label>" +
        '<div class="two"><label class="field"><span class="label">In scope · one per line</span><textarea class="input" id="d-in" rows="5">' + esc(d.in_scope.join("\n")) + "</textarea></label>" +
        '<label class="field"><span class="label">Out of scope · one per line</span><textarea class="input" id="d-out" rows="5">' + esc(d.out_of_scope.join("\n")) + "</textarea></label></div>" +
        '<div class="two"><label class="field"><span class="label">Geography</span><input class="input" id="d-geo" value="' + esc(d.geography) + '"></label>' +
        '<label class="field"><span class="label">Time period</span><input class="input" id="d-per" value="' + esc(d.period) + '"></label></div>' +
        '<p class="help" style="margin:0 0 16px">Every step follows this brief: the plan, each search, each check and the final document. Parts that fall outside it are flagged before research starts.</p>' +
        '<button class="btn accent" id="confirm">Confirm brief and plan my research ' + icon("arrow-right") + '</button><div class="err" id="cerr"></div></section>';
    app.innerHTML =
      '<section class="top"><div class="wrap"><div class="eyebrow muted">Before any research · ' + esc(P.topic) + "</div>" +
      "<h1>Tell Factored! why, so it researches in your direction.</h1>" +
      '<p class="muted" style="margin:0">Research that heads the wrong way has to be redone. Two minutes here saves that.</p></div></section>' +
      '<div class="wrap" style="padding:28px 24px 140px;max-width:900px"><div class="bqs">' + qhtml + "</div>" +
        '<div class="card bq"><div class="eyebrow muted">Your rules</div><h3 class="bqh">Anything to leave out, or any rule to follow?</h3>' +
        '<textarea class="input" id="notes" rows="3" maxlength="400" placeholder="e.g. Only consumer insights. No company financials. Use Indian sources where possible.">' + esc(P.notes) + "</textarea></div>" +
        '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:18px"><button class="btn" id="draftbtn">' + (d ? "Redraft the brief" : "Draft my brief") + " " + icon("arrow-right") + '</button>' +
        '<a class="btn ghost" href="/" data-go>Change the topic</a><span class="help" id="need"></span></div><div class="err" id="derr"></div>' +
        draftHtml + "</div>";
    icons();
    function need() {
      var miss = ["why", "audience", "lens"].filter(function (k) { var a = P.answers[k]; return !a || (Array.isArray(a) && !a.length); });
      document.getElementById("draftbtn").disabled = miss.length > 0;
      document.getElementById("need").textContent = miss.length ? "Answer the first three questions to continue" : "";
    }
    app.querySelectorAll("[data-q]").forEach(function (b) { b.onclick = function () {
      var q = qs.filter(function (x) { return x.id === b.dataset.q; })[0], o = b.dataset.o;
      if (q.multi) { var a = P.answers[q.id] || []; a = a.indexOf(o) >= 0 ? a.filter(function (x) { return x !== o; }) : a.concat([o]);
        if (o === "All of these") a = a.indexOf(o) >= 0 ? ["All of these"] : []; else a = a.filter(function (x) { return x !== "All of these"; });
        P.answers[q.id] = a; } else P.answers[q.id] = P.answers[q.id] === o ? "" : o;
      save(); app.querySelectorAll('[data-q="' + q.id + '"]').forEach(function (x) {
        x.setAttribute("aria-pressed", q.multi ? (P.answers[q.id] || []).indexOf(x.dataset.o) >= 0 : P.answers[q.id] === x.dataset.o); });
      need(); }; });
    app.querySelectorAll("[data-other]").forEach(function (inp) { inp.oninput = function () {
      var q = qs.filter(function (x) { return x.id === inp.dataset.other; })[0], v = inp.value.trim();
      if (q.multi) { var a = (P.answers[q.id] || []).filter(function (x) { return q.options.indexOf(x) >= 0; }); if (v) a.push(v); P.answers[q.id] = a; }
      else { P.answers[q.id] = v; app.querySelectorAll('[data-q="' + q.id + '"]').forEach(function (x) { x.setAttribute("aria-pressed", "false"); }); }
      save(); need(); }; });
    document.getElementById("notes").oninput = function (e) { P.notes = e.target.value; save(); };
    need();
    document.getElementById("draftbtn").onclick = function () {
      var b = this; b.disabled = true; b.innerHTML = '<span class="spin"></span> Drafting your brief…';
      api("POST", "/api/brief", { topic: P.topic, answers: P.answers, notes: P.notes })
        .then(function (r) { P.draft = r; save(); renderBrief(); var el = document.getElementById("draft"); if (el) el.scrollIntoView({ behavior: "smooth" }); })
        .catch(function (e) { document.getElementById("derr").textContent = e.message; b.disabled = false; b.innerHTML = "Draft my brief " + icon("arrow-right"); icons(); });
    };
    var c = document.getElementById("confirm");
    if (c) c.onclick = function () {
      var lines = function (id) { return document.getElementById(id).value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean); };
      var ctx = Object.assign({}, P.draft, { summary: document.getElementById("d-summary").value.trim(), in_scope: lines("d-in"), out_of_scope: lines("d-out"),
        geography: document.getElementById("d-geo").value.trim() || "Not specified", period: document.getElementById("d-per").value.trim() || "Not specified", confirmed: true });
      c.disabled = true; c.innerHTML = '<span class="spin"></span> Planning…';
      api("POST", "/api/runs", { topic: P.topic, depth: P.depth, context: ctx })
        .then(function (r) { sessionStorage.removeItem("skeptic.pending"); S.pending = null; S.run = null; go("/run/" + r.run_id); })
        .catch(function (e) { document.getElementById("cerr").textContent = e.message; c.disabled = false; c.innerHTML = "Confirm brief and plan my research " + icon("arrow-right"); icons(); });
    };
  }

  /* ================================================================ SCREEN 3 · RESEARCH */
  function stageIndex(run) {
    var map = { plan: 0, search: 1, retry: 1, check: 2, rerun: 2, decide: 3, write: 4 };
    if (run.state === "plan_ready") return 0;
    if (run.state === "ready_for_review" || run.state === "exported") return 5;
    return map[run.stage] == null ? 0 : map[run.stage];
  }
  function status(run, pid) { return run.final[pid] || (run.results[pid] ? run.results[pid].status : "PENDING"); }
  function badge(st, extra) { return '<span class="badge b-' + st + '">' + esc(extra || LABEL[st] || st) + "</span>"; }
  function partBadge(run, p) {
    var st = status(run, p.id);
    if (st === "PENDING" && run.state === "researching") return '<span class="badge b-WORK"><span class="spin" style="width:10px;height:10px"></span>Searching</span>';
    if (st === "PENDING") return badge("PENDING");
    return badge(st);
  }
  function claimsOf(run, pid) { return run.claims[pid] || []; }
  function claimById(run, pid, cid) { return claimsOf(run, pid).filter(function (c) { return c.id === cid; })[0]; }

  function renderResearch() {
    var run = S.run; header(3); demoBanner(); document.title = run.topic + " · Factored!";
    var si = stageIndex(run);
    var stages = ["Plan", "Search", "Check", "Decide", "Write"].map(function (n, i) {
      var cls = i < si ? "done" : (i === si && run.state !== "plan_ready" && si < 5 ? "on" : (i === si ? "done" : ""));
      if (run.state === "awaiting_decisions" && i === 3) cls = "on";
      return '<span class="stage ' + cls + '">' + n + "</span>"; }).join("");
    var counters = COUNTERS.map(function (c) {
      var n = run.state === "planning" || run.state === "plan_ready" ? "–" : run.counters[c[0]];
      return '<div class="counter c-' + c[1] + '"><div class="num">' + n + '</div><span class="micro">' + c[2] + "</span></div>"; }).join("");
    var conflicted = run.parts.filter(function (p) { return run.results[p.id] && run.results[p.id].status === "CONFLICTED"; });
    var asked = run.asked_topic && run.asked_topic !== run.topic ? '<p class="help">You asked: “' + esc(run.asked_topic) + '”. Demo mode shows the sample run.</p>' : "";

    var html =
      '<section class="top"><div class="wrap">' +
        '<div class="eyebrow muted">' + (run.purpose ? "For: " + esc(run.purpose) : "Research") + "</div>" +
        "<h1>" + esc(run.topic) + "</h1>" + asked +
        '<div class="stages">' + stages + "</div>" +
        '<div class="counters">' + counters + "</div>" +
      "</div></section>" +
      '<div class="wrap cols"><div class="main">';

    if (run.state === "planning") html += '<section>' + loading("Planning the research before any search") + "</section>";
    else {
      if (conflicted.length) html += contentionSection(run, conflicted);
      html += planSection(run);
      if (run.state !== "plan_ready") html += coverageSection(run);
    }
    html += '</div><aside class="side">' + briefCard(run) + (run.state !== "planning" && run.state !== "plan_ready" ? gapsSection(run) : planHelp()) + plainSection(run) + "</aside></div>";
    html += bottomBar(run);
    app.innerHTML = html;
    bindResearch(run);
    icons();
    if (run.state !== "planning" && run.state !== "plan_ready") loadBaseline(run);
    if (run.error && run.state !== "stopped") toast(run.error);
  }

  function briefCard(run) {
    var c = run.context; if (!c) return "";
    function li(xs) { return xs && xs.length ? xs.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") : "<li>Not specified</li>"; }
    return '<section class="card em brief-pin"><div class="eyebrow">' + icon("compass") + " Your brief · followed by every step</div>" +
      (c.summary ? '<p style="margin:8px 0 10px;font-weight:700">' + esc(c.summary) + "</p>" : "") +
      '<div class="micro muted">In scope</div><ul class="bl">' + li(c.in_scope) + "</ul>" +
      '<div class="micro muted">Out of scope</div><ul class="bl out">' + li(c.out_of_scope) + "</ul>" +
      '<div class="micro muted" style="margin-top:6px">' + esc(c.geography) + " · " + esc(c.period) + "</div></section>";
  }

  function planHelp() {
    return '<section class="card"><div class="eyebrow">Before research starts</div><p style="margin:8px 0 0;font-size:15px">' +
      "Gaps are measured against this plan. Remove a part, mark it as not covering, or add one. Once you press <b>Start research</b> the plan locks, so no part can disappear quietly.</p></section>";
  }

  function planSection(run) {
    var editable = run.state === "plan_ready";
    var deps = function (p) { return p.depends_on && p.depends_on.length ? '<span class="dep">Relies on ' + p.depends_on.map(function (d) { var x = run.parts.filter(function (q) { return q.id === d; })[0]; return esc(x ? x.name : d); }).join(", ") + "</span>" : ""; };
    var rerunning = {}; (run.state === "rerunning" ? lastRerun(run) : []).forEach(function (id) { rerunning[id] = 1; });
    var cards = run.parts.map(function (p) {
      var r = run.results[p.id], st = status(run, p.id);
      var ev = p.not_covering ? esc(p.nc_reason) : (r ? esc(r.evidence) : (editable ? esc(p.best) : ""));
      return '<div class="card part ' + (st === "NOT_COVERING" ? "nc " : "") + (rerunning[p.id] ? "updating" : "") + '">' +
        "<div>" + partBadge(run, p) + "</div>" +
        '<div class="nm">' + esc(p.name) + "</div>" +
        '<p class="q">' + esc(p.q) + "</p>" + deps(p) +
        (p.scope_flag && !p.not_covering ? '<div class="warnline">' + icon("alert-triangle") + "<span>May be out of your brief: " + esc(p.scope_flag) + "</span></div>" : "") +
        (rerunning[p.id] ? '<div class="working" style="padding:0;font-size:13px"><span class="spin"></span>Updating with your choice</div>' : "") +
        '<div class="ev">' + ev + "</div>" +
        (editable ? '<div class="acts">' + (p.not_covering
          ? '<button class="btn ghost" data-restore="' + p.id + '">' + icon("undo-2") + "Restore</button>"
          : '<button class="btn sec sm" data-remove="' + p.id + '">' + icon("x") + 'Remove</button><button class="btn ghost" data-nc="' + p.id + '">Mark not covering</button>') + "</div>" : "") +
      "</div>"; }).join("");
    if (editable) cards += '<div class="card part addcard"><label class="label" for="addq">+ Add a part</label>' +
      '<input class="input" id="addq" placeholder="A question to research" maxlength="200"><button class="btn sec sm" id="addbtn">' + icon("plus") + "Add</button></div>";
    var removed = run.removed.length ? '<div class="removed">Removed by you: ' + run.removed.map(function (p) { return esc(p.name); }).join(", ") + ". Listed as not covering in the report.</div>" : "";
    return '<section id="plan"><div class="sec-head"><div><div class="eyebrow muted">A · Research plan</div><h2 class="sec">' +
      (editable ? "Here is the plan. Edit it, then start." : "The plan, and where each part stands") + "</h2></div>" +
      (run.plan_locked_at ? '<span class="mchip">' + icon("lock") + "Plan locked</span>" : "") + "</div>" +
      '<div class="flow"><div class="card topic-card em"><div class="eyebrow muted">Topic</div><div class="t">' + esc(run.topic) + "</div></div>" +
      '<div class="flow-line"></div><div class="flow-rail"></div><div class="parts">' + cards + "</div></div>" + removed + "</section>";
  }

  function lastRerun(run) {
    return run.pending_rerun || [];
  }

  function contentionSection(run, parts) {
    var waiting = run.pending.length;
    var banner = waiting
      ? '<div class="banner" id="cbanner">' + icon("pause") + '<span style="flex:1">Research paused · ' + waiting + " point" + (waiting > 1 ? "s need" : " needs") + " your call</span></div>"
      : '<div class="banner ok">' + icon("check") + '<span style="flex:1">Every point of contention has your decision</span></div>';
    return '<section id="contention"><div class="eyebrow muted" style="margin-bottom:6px">B · Points of contention</div>' + banner +
      parts.map(function (p) { return contentionCard(run, p); }).join("") + "</section>";
  }

  function contentionCard(run, p) {
    var r = run.results[p.id], dec = run.decisions[p.id], deeper = run.deeper[p.id] && run.deeper[p.id].running;
    var editing = !dec || S.editing[p.id];
    var n = r.positions.length;
    var pos = r.positions.map(function (x) {
      var chosen = dec && dec.choice === "pick" && dec.position === x.id;
      var srcs = [], seen = {};
      x.claims.forEach(function (cid) { var c = claimById(run, p.id, cid); if (!c) return; c.sources.forEach(function (s) { if (!seen[s.url]) { seen[s.url] = 1; srcs.push(s); } }); });
      var evid = x.pages + " page" + (x.pages === 1 ? "" : "s") + (x.origins === 1 ? (x.pages > 1 ? ", all quoting 1 report" : ", 1 origin") : ", " + x.origins + " origins");
      var spread = x.is_text ? null : r.evidence.match(/([\d.]+)x apart/);
      var tag = x.tag === "REAL" ? '<span class="tag REAL">Real disagreement' + (spread ? ", " + spread[1] + "x apart" : "") + "</span>"
                                  : '<span class="tag EXPLAINED">Explained: a different measure</span>';
      return '<div class="card pos ' + (chosen ? "chosen" : "") + '">' +
        '<div class="eyebrow muted">Position ' + x.id + "</div>" +
        '<div class="val ' + (x.is_text ? "txt" : "") + '">' + esc(x.value) + "</div>" +
        '<div class="meas">' + esc(x.measure || "Measure not stated") + "</div>" +
        '<div class="who">' + esc(x.who) + ' <span class="badge b-type">' + esc(x.type) + "</span></div>" +
        '<div class="micro muted">' + esc(evid) + "</div>" +
        '<div class="srcs">' + srcs.slice(0, 4).map(function (s) { return '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + icon("external-link") + " " + esc(s.domain) + "</a>"; }).join("") + "</div>" +
        (x.why ? '<div class="why"><b>Why it differs:</b> ' + esc(x.why) + "</div>" : "") +
        "<div>" + tag + "</div>" +
        (chosen ? '<button class="btn" disabled>' + icon("check") + "Chosen</button>"
          : (editing && !deeper ? '<button class="btn sec" data-pick="' + p.id + '" data-pos="' + x.id + '">Go with ' + x.id + "</button>" : "")) +
      "</div>"; }).join("");
    var dots = '<div class="dots">' + r.positions.map(function (x, i) { return "<span" + (i === 0 ? ' class="on"' : "") + "></span>"; }).join("") + "</div>";
    var after = "";
    if (deeper) after = '<div class="working"><span class="spin"></span>Searching deeper for more sources…</div>';
    else if (dec && !S.editing[p.id]) {
      var others = r.positions.filter(function (x) { return x.id !== dec.position; }).map(function (x) { return x.id; });
      var line = dec.choice === "pick" ? "You chose " + dec.position + ". " + others.join(" and ") + (others.length > 1 ? " stay" : " stays") + " listed as alternatives."
        : dec.choice === "keep_all" ? "You kept all positions. The report compares them side by side."
        : "You marked this as not covering. It moves to “Not in this report”.";
      after = '<div class="chosen-line">' + icon("check-circle-2") + "<span>" + line + '</span><button class="btn ghost" data-change="' + p.id + '">Change</button></div>';
    } else {
      after = '<div class="more-choices">' +
        '<button class="btn sec sm" data-keep="' + p.id + '">' + icon("columns-3") + "Keep all and compare</button>" +
        '<button class="btn sec sm" data-deeper="' + p.id + '">' + icon("search") + "Search deeper</button>" +
        '<button class="btn ghost" data-dnc="' + p.id + '">Mark as not covering</button>' +
        (dec ? '<button class="btn ghost" data-cancel="' + p.id + '">Cancel</button>' : "") + "</div>";
    }
    return '<div class="card ccard" id="c-' + p.id + '">' +
      '<div style="display:flex;gap:8px;align-items:center;margin-bottom:8px">' + badge("CONFLICTED") + '<span class="micro muted">' + esc(p.name) + "</span></div>" +
      "<h3>" + esc(p.q) + "</h3>" +
      '<p class="lead">We found ' + n + " answers. Factored! won't pick one.</p>" +
      '<div class="positions">' + pos + "</div>" + dots + after + "</div>";
  }

  function coverageSection(run) {
    var rows = run.parts.map(function (p) {
      var r = run.results[p.id], st = status(run, p.id), cl = claimsOf(run, p.id);
      if (!r && st !== "NOT_COVERING") return '<div class="row"><div class="row-h"><div class="row-q">' + esc(p.q) + "</div>" + partBadge(run, p) + "</div></div>";
      if (st === "NOT_COVERING" && !r) return '<div class="row"><div class="row-h"><div class="row-q">' + esc(p.q) + "</div>" + badge("NOT_COVERING") + '</div><p class="row-a muted">' + esc(p.nc_reason) + "</p></div>";
      var oneOrigin = r.origins.length === 1 && r.pages >= 3;
      var unsourced = cl.filter(function (c) { return !c.sourced; }).length;
      var table = '<table class="ctable"><thead><tr><th>Angle</th><th>Claim</th><th>Value</th><th>Year</th><th>Origin</th><th>Source</th></tr></thead><tbody>' +
        cl.map(function (c) {
          var src = c.sources.length ? c.sources.map(function (s) { return '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.domain) + "</a>"; }).join(", ") + ' <span class="badge b-type">' + esc(c.type) + "</span>"
            : (c.flag ? "" : "<i>No page backs this. Not used.</i>");
          var flag = c.flag === "off_question" ? "<br><i>Doesn't answer this question. Not used.</i>" : c.flag ? "<br><i>Generalises about a group of people. Not used.</i>" : "";
          return '<tr class="' + (c.sourced && !c.flag ? "" : "unsourced") + '"><td data-l="Angle">' + esc(c.angle) + '</td><td data-l="Claim">' + esc(c.text) + flag + '</td><td data-l="Value">' + esc(c.value || "–") +
            '</td><td data-l="Year">' + esc(c.year || "–") + '</td><td data-l="Origin">' + esc(c.origin || "–") + '</td><td data-l="Source">' + src + "</td></tr>"; }).join("") + "</tbody></table>";
      return '<div class="row"><div class="row-h"><div class="row-q">' + esc(p.q) + "</div>" + badge(st) + "</div>" +
        '<p class="row-a">' + (r.answer ? esc(r.answer) : '<span class="muted">No sourced answer.</span>') + "</p>" +
        (r.rerun_note ? '<div class="note"><b>After your choice:</b> ' + esc(r.rerun_note) + "</div>" : "") +
        (oneOrigin ? '<div class="warnline">' + icon("alert-triangle") + r.pages + " pages, but all trace back to one report.</div>" : "") +
        '<span class="mchip">' + r.claims + " claims</span>" + '<span class="mchip">' + r.pages + " pages</span>" + '<span class="mchip">' + r.origins.length + " independent origin" + (r.origins.length === 1 ? "" : "s") + "</span>" +
        (unsourced ? '<span class="mchip">' + unsourced + " without a page</span>" : "") +
        (cl.length ? '<details class="claims" data-open="' + p.id + '"' + (S.open[p.id] ? " open" : "") + "><summary>" + icon("chevron-down") + "All claims (" + cl.length + ")</summary>" + table + "</details>" : "") +
      "</div>"; }).join("");
    return '<section id="coverage"><div class="eyebrow muted">C · Coverage map</div><h2 class="sec" style="margin-bottom:14px">What each part found</h2>' + rows + "</section>";
  }

  function gapsSection(run) {
    var gaps = run.parts.filter(function (p) { var s = status(run, p.id); return s === "MISSING" || s === "THIN"; });
    var body = gaps.length ? gaps.map(function (p) {
      var r = run.results[p.id], q = run.queries[p.id] || [];
      return '<div class="gap">' + badge(status(run, p.id)) + "<b>" + esc(p.q) + "</b>" +
        '<div class="micro muted" style="margin:6px 0">What we searched</div>' + q.slice(0, 6).map(function (x) { return '<span class="qchip" title="' + esc(x) + '">' + esc(x) + "</span>"; }).join("") +
        '<p class="how"><b>How you could get it:</b> ' + esc(r.how_to_get) + "</p></div>"; }).join("")
      : (run.state === "researching" ? '<p class="empty">Filling in as the search runs.</p>' : '<p class="empty">Every part has at least two independent origins or a decision.</p>');
    return '<section><div class="eyebrow muted">D · Gaps</div><h2 class="sec" style="font-size:24px;margin-bottom:8px">What we don\'t have data for</h2>' + body + "</section>";
  }

  function plainSection(run) {
    var b = S.baseline && S.baselineQ === run.topic ? S.baseline : null;
    var inner = !b ? (run.state === "planning" || run.state === "plan_ready" ? '<p class="empty" style="margin:10px 0 0">Appears once research starts: the same question, answered by a plain agent with the same model and search.</p>' : '<div class="working"><span class="spin"></span>Asking a plain agent…</div>')
      : (b.error ? '<p class="err">' + esc(b.error) + "</p>" : '<div class="txt">' + esc(b.text) + '</div><div class="micro muted">' + b.sources + " pages · " + (b.mock ? "sample answer" : "same model, same search, no harness") + "</div>");
    return '<section class="card plain"><details class="acc" open><summary>Plain AI answer ' + icon("chevron-down") + "</summary>" +
      '<div class="eyebrow">Plain AI answer · for contrast</div>' + inner +
      '<div class="ask">Does it say what\'s missing, or where sources disagree?</div></details></section>';
  }
  function loadBaseline(run) {
    if (S.baselineQ === run.topic) return;
    S.baselineQ = run.topic; S.baseline = null;
    api("GET", "/api/baseline?q=" + encodeURIComponent(run.topic)).then(function (b) {
      if (S.baselineQ !== run.topic) return; S.baseline = b;
      var el = app.querySelector(".plain"); if (el) { el.outerHTML = plainSection(run); icons(); }
    }).catch(function (e) { S.baseline = { error: e.message }; });
  }

  function bottomBar(run) {
    var left = "", btn = "";
    if (run.state === "plan_ready") {
      var active = run.parts.filter(function (p) { return !p.not_covering; }).length;
      left = "<span><b>" + active + "</b> part" + (active === 1 ? "" : "s") + " to research. Each is searched from two angles.</span>";
      btn = '<button class="btn primary" id="startbtn"' + (active ? "" : " disabled") + ">Start research " + icon("arrow-right") + "</button>";
    } else {
      var left_n = run.pending.length;
      var ready = run.state === "ready_for_review" || run.state === "exported";
      var working = ["planning", "researching", "rerunning"].indexOf(run.state) >= 0;
      if (run.state === "stopped") left = "<span><b>Stopped by you.</b> Nothing else will run.</span>";
      else if (left_n) left = "<span><b>" + left_n + " decision" + (left_n > 1 ? "s" : "") + " left.</b> Research waits for you. There is no default.</span>";
      else if (working) left = '<span class="working" style="padding:0"><span class="spin"></span>Researching. You can stop it at any time.</span><button class="btn ghost" id="stopbtn">' + icon("square") + "Stop</button>";
      else if (ready) left = "<span>All decisions made. " + (run.done ? run.done.pages + " pages, " + run.done.origins + " independent origins, " + run.done.calls + " model calls." : "") + "</span>";
      btn = '<a class="btn primary" href="/run/' + run.id + '/approve" data-go' + (ready ? "" : ' aria-disabled="true" style="opacity:.35;pointer-events:none"') + ">Review and approve " + icon("arrow-right") + "</a>";
    }
    return '<div class="bar"><div class="wrap bar-in"><div class="left">' + left + "</div>" + btn + "</div></div>";
  }

  function bindResearch(run) {
    var id = run.id;
    function plan(body) { api("PATCH", "/api/runs/" + id + "/plan", body).then(function (r) { S.run = r; renderResearch(); }).catch(function (e) { toast(e.message); }); }
    app.querySelectorAll("[data-remove]").forEach(function (b) { b.onclick = function () { plan({ remove: [b.dataset.remove] }); }; });
    app.querySelectorAll("[data-nc]").forEach(function (b) { b.onclick = function () { plan({ not_covering: [b.dataset.nc] }); }; });
    app.querySelectorAll("[data-restore]").forEach(function (b) { b.onclick = function () { plan({ restore: [b.dataset.restore] }); }; });
    var addq = document.getElementById("addq"), addbtn = document.getElementById("addbtn");
    if (addbtn) {
      var add = function () { if (addq.value.trim().length < 4) { toast("Type a question to add"); return; } plan({ add: [addq.value] }); };
      addbtn.onclick = add; addq.onkeydown = function (e) { if (e.key === "Enter") add(); };
    }
    var sb = document.getElementById("startbtn");
    if (sb) sb.onclick = function () { sb.disabled = true; sb.innerHTML = '<span class="spin"></span> Starting…';
      api("POST", "/api/runs/" + id + "/start").then(function (r) { S.run = r; renderResearch(); window.scrollTo({ top: 0, behavior: "smooth" }); }).catch(function (e) { toast(e.message); sb.disabled = false; }); };
    var st = document.getElementById("stopbtn");
    if (st) st.onclick = function () { if (confirm("Stop this research run? Nothing else will run.")) api("POST", "/api/runs/" + id + "/stop").then(function (r) { S.run = r; renderResearch(); }); };
    function decide(pid, choice, pos) {
      api("POST", "/api/runs/" + id + "/decisions", { part_id: pid, choice: choice, position_id: pos || null })
        .then(function (r) { S.editing[pid] = false; S.run = r.run; renderResearch(); if (choice === "deeper") toast("Searching deeper. Research stays paused."); })
        .catch(function (e) { toast(e.message); });
    }
    app.querySelectorAll("[data-pick]").forEach(function (b) { b.onclick = function () { decide(b.dataset.pick, "pick", b.dataset.pos); }; });
    app.querySelectorAll("[data-keep]").forEach(function (b) { b.onclick = function () { decide(b.dataset.keep, "keep_all"); }; });
    app.querySelectorAll("[data-deeper]").forEach(function (b) { b.onclick = function () { decide(b.dataset.deeper, "deeper"); }; });
    app.querySelectorAll("[data-dnc]").forEach(function (b) { b.onclick = function () { decide(b.dataset.dnc, "not_covering"); }; });
    app.querySelectorAll("[data-change]").forEach(function (b) { b.onclick = function () { S.editing[b.dataset.change] = true; renderResearch(); }; });
    app.querySelectorAll("[data-cancel]").forEach(function (b) { b.onclick = function () { S.editing[b.dataset.cancel] = false; renderResearch(); }; });
    app.querySelectorAll("details[data-open]").forEach(function (d) { d.ontoggle = function () { S.open[d.dataset.open] = d.open; }; });
    app.querySelectorAll(".positions").forEach(function (row) {
      row.onscroll = function () { var dots = row.nextElementSibling; if (!dots || !dots.classList.contains("dots")) return;
        var i = Math.round(row.scrollLeft / (row.firstElementChild.offsetWidth + 12));
        Array.prototype.forEach.call(dots.children, function (d, k) { d.classList.toggle("on", k === i); }); };
    });
    if (location.hash) { var el = document.querySelector(location.hash); if (el) { el.scrollIntoView(); history.replaceState({}, "", location.pathname); } }
  }

  /* ================================================================ SCREEN 3 · APPROVE & EXPORT */
  function renderApprove() {
    var run = S.run; header(4); demoBanner(); document.title = "Approve · " + run.topic;
    if (["ready_for_review", "exported"].indexOf(run.state) < 0) {
      app.innerHTML = '<div class="wrap band"><h2 class="sec">This research isn\'t ready for review yet.</h2><p>Finish the decisions first.</p><a class="btn" href="/run/' + run.id + '" data-go>Back to research</a></div>';
      return;
    }
    var left = run.needs_approval.filter(function (pid) { return !run.approvals[pid]; }).length;
    var rows = run.parts.concat(run.removed).map(function (p) {
      var st = status(run, p.id), r = run.results[p.id] || {}, dec = run.decisions[p.id];
      var finding = st === "NOT_COVERING" ? esc(p.nc_reason || "Marked not covering at a decision") : st === "MISSING" ? "Nothing sourced. Listed as a gap." : esc(r.answer || "");
      if (st === "CONFLICTED" && dec) finding += '<div class="micro" style="margin-top:6px">Direction: ' + (dec.choice === "pick" ? "Position " + dec.position + " · " + esc(posVal(r, dec.position)) : "kept all positions") + "</div>";
      var ctl = run.needs_approval.indexOf(p.id) >= 0
        ? '<div class="seg" role="group"><button data-ap="' + p.id + '" aria-pressed="' + (run.approvals[p.id] === "approve") + '">Approve</button><button data-ex="' + p.id + '" aria-pressed="' + (run.approvals[p.id] === "exclude") + '">Exclude</button></div>'
        : '<span class="gaptag">' + icon("minus-circle") + " Listed as a gap</span>";
      return '<div class="ck"><div><div style="display:flex;gap:8px;align-items:center;margin-bottom:6px">' + badge(st) + '<b style="letter-spacing:-.01em">' + esc(p.name) + '</b></div><div style="font-size:15px">' + finding + "</div></div>" + ctl + "</div>"; }).join("");
    var decs = Object.keys(run.decisions).map(function (pid) {
      var d = run.decisions[pid], p = run.parts.filter(function (x) { return x.id === pid; })[0], r = run.results[pid];
      var alts = r.positions.filter(function (x) { return x.id !== d.position; }).map(function (x) { return x.id + " " + x.value; }).join(" · ");
      var what = d.choice === "pick" ? "Position " + d.position + ": " + posVal(r, d.position) : d.choice === "keep_all" ? "Keep all and compare" : "Mark as not covering";
      return '<div class="dec"><div class="micro muted">' + esc(p.name) + " · " + esc(new Date(d.at).toLocaleString()) + '</div><div style="font-weight:800;font-size:18px;letter-spacing:-.02em;margin:4px 0">' + esc(what) + "</div>" +
        '<div style="font-size:14px">' + (alts ? "Alternatives kept: " + esc(alts) : "") + ' <a href="/run/' + run.id + "#c-" + pid + '" data-go class="btn ghost">Change</a></div></div>'; }).join("") || '<p class="empty">No points of contention in this run.</p>';
    app.innerHTML =
      '<section class="top"><div class="wrap"><div class="eyebrow muted">' + esc(run.topic) + '</div><h1>Review and export your research.</h1>' +
      '<p class="muted" style="margin:0">Approve or exclude each finding. Gaps stay in the document either way.</p></div></section>' +
      '<div class="wrap cols"><div class="main">' +
        '<section><div class="eyebrow muted">1 · Approve each part</div><h2 class="sec" style="margin-bottom:12px">Findings</h2><div class="checklist">' + rows + "</div></section>" +
        '<section><div class="eyebrow muted">2 · Your decisions</div><h2 class="sec" style="margin-bottom:8px">The calls you made</h2><div class="decs">' + decs + "</div></section>" +
      "</div>" +
      '<aside class="side"><section class="card"><div class="eyebrow">Before you export</div><ul class="rules-list" style="margin-top:6px">' +
        "<li>" + icon("link") + "<span>Every claim in the document links to its source page.</span></li>" +
        "<li>" + icon("list-x") + "<span>Gaps and excluded parts are listed in “Not in this report”.</span></li>" +
        "<li>" + icon("user-check") + "<span>Your decisions and the alternatives are written into it.</span></li>" +
      "</ul></section></aside></div>" +
      '<section class="band tight" style="border-top:1px solid var(--g200)"><div class="wrap"><div class="eyebrow muted">3 · Document preview</div><h2 class="sec" style="margin-bottom:14px">The final research document</h2>' +
        '<div class="doc" id="doc">' + (S.preview || loading("Building preview")) + "</div>" +
        '<p class="help" style="margin-top:14px">Every claim in this document links to its source. Gaps and choices are listed inside it.</p></div></section>' +
      '<div class="bar expbar"><div class="wrap bar-in"><div class="left">' + (left ? "<span><b>" + left + " part" + (left > 1 ? "s" : "") + " left to review.</b> Export unlocks when each is approved or excluded.</span>" : "<span><b>Ready to export.</b></span>") + "</div>" +
        '<div class="rowbtns" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
          '<button class="btn accent primary" data-exp="md"' + dis(left) + ">" + icon("download") + "Download .md</button>" +
          '<button class="btn sec opt" data-exp="docx"' + dis(left) + ">.docx</button>" +
          '<button class="btn sec opt" data-exp="pdf"' + dis(left) + ">PDF</button>" +
          '<button class="btn sec opt" data-copy' + dis(left) + ">" + icon("copy") + "Copy as text</button>" +
          '<div class="morewrap more"><button class="btn sec" id="morebtn"' + dis(left) + ">More " + icon("chevron-up") + '</button><div class="menu hidden" id="menu">' +
            '<button data-exp="docx">' + icon("file-text") + "Download .docx</button><button data-exp=\"pdf\">" + icon("printer") + "PDF (print)</button><button data-copy>" + icon("copy") + "Copy as text</button></div></div>" +
        "</div></div></div>";
    bindApprove(run); icons(); loadPreview(run);
  }
  function dis(left) { return left ? " disabled" : ""; }
  function posVal(r, id) { var x = r.positions.filter(function (p) { return p.id === id; })[0]; return x ? x.value : ""; }
  function loadPreview(run) {
    api("GET", "/api/runs/" + run.id + "/preview").then(function (r) { S.preview = r.html; var d = document.getElementById("doc"); if (d) d.innerHTML = r.html; });
  }
  function bindApprove(run) {
    var id = run.id;
    function send(body) { api("POST", "/api/runs/" + id + "/approve", body).then(function (r) { S.run = r; renderApprove(); }).catch(function (e) { toast(e.message); }); }
    app.querySelectorAll("[data-ap]").forEach(function (b) { b.onclick = function () { send({ approved: [b.dataset.ap] }); }; });
    app.querySelectorAll("[data-ex]").forEach(function (b) { b.onclick = function () { send({ excluded: [b.dataset.ex] }); }; });
    app.querySelectorAll("[data-exp]").forEach(function (b) { b.onclick = function () {
      var f = b.dataset.exp, url = "/api/runs/" + id + "/export?format=" + f;
      if (f === "pdf") window.open(url, "_blank"); else { var a = document.createElement("a"); a.href = url; a.download = ""; document.body.appendChild(a); a.click(); a.remove(); }
      toast(f === "pdf" ? "Opening the print view. Choose “Save as PDF”." : "Downloading ." + f); }; });
    app.querySelectorAll("[data-copy]").forEach(function (b) { b.onclick = function () {
      fetch("/api/runs/" + id + "/export?format=txt").then(function (r) { return r.text(); }).then(function (t) {
        return navigator.clipboard.writeText(t); }).then(function () { toast("Copied the document as text"); }).catch(function () { toast("Copy failed. Use Download .md instead."); }); }; });
    var mb = document.getElementById("morebtn"), menu = document.getElementById("menu");
    if (mb) mb.onclick = function () { menu.classList.toggle("hidden"); };
  }

  /* ---------------------------------------------------------------- boot */
  api("GET", "/api/info").then(function (i) { S.info = i; }).catch(function () { S.info = {}; }).then(route);
})();
