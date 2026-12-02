/*
 * fpl-intel component gallery (D1). Plain JS, no modules, no network: opens from disk.
 * ALL DATA BELOW IS FICTIONAL SAMPLE DATA ("Player A", clubs "ALP".."JNP"). No real players' numbers.
 * In the real app every number comes from the API; here the "API" is the SAMPLE object.
 * Motion durations are read from tokens.css custom properties, so the reduced-motion values
 * (OS setting or the "Simulate reduced motion" switch) apply automatically.
 */
(function () {
  "use strict";

  var root = document.documentElement;
  var mq = window.matchMedia("(prefers-reduced-motion: reduce)");

  function reduced() { return mq.matches || root.getAttribute("data-motion") === "reduce"; }
  function ms(name) { return parseFloat(getComputedStyle(root).getPropertyValue(name)) || 0; }
  function $(sel, ctx) { return (ctx || document).querySelector(sel); }
  function $all(sel, ctx) { return Array.prototype.slice.call((ctx || document).querySelectorAll(sel)); }
  function el(tag, attrs, html) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (html != null) e.innerHTML = html;
    return e;
  }
  var SVGNS = "http://www.w3.org/2000/svg";
  function svg(tag, attrs) {
    var e = document.createElementNS(SVGNS, tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    return e;
  }

  // cubic-bezier(x1,y1,x2,y2) solver, used for JS tweens so they match --ease-standard.
  function bezier(x1, y1, x2, y2) {
    var cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    var cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    function sx(t) { return ((ax * t + bx) * t + cx) * t; }
    function sy(t) { return ((ay * t + by) * t + cy) * t; }
    function dsx(t) { return (3 * ax * t + 2 * bx) * t + cx; }
    return function (x) {
      if (x <= 0) return 0;
      if (x >= 1) return 1;
      var lo = 0, hi = 1, t = x;
      for (var i = 0; i < 8; i++) {
        var d = sx(t) - x;
        if (Math.abs(d) < 1e-5) return sy(t);
        var dd = dsx(t);
        if (Math.abs(dd) < 1e-6) break;
        t -= d / dd;
      }
      t = x;
      for (var j = 0; j < 30; j++) { // bisection fallback
        var v = sx(t);
        if (Math.abs(v - x) < 1e-5) break;
        if (v < x) lo = t; else hi = t;
        t = (lo + hi) / 2;
      }
      return sy(t);
    };
  }
  var EASE = { standard: bezier(0.2, 0, 0, 1), linear: function (x) { return x; } };

  // Tween with interruption: a new tween on the same key cancels the old one and starts from
  // the current on-screen value (spec 7.1 rule 4). Duration 0 jumps straight to the end.
  // A timeout guard lands the final (data) value even if animation frames are throttled or paused
  // (background tab, headless), so the screen never keeps an in-between number.
  var running = {};
  function stop(key) {
    var st = running[key];
    if (!st) return;
    cancelAnimationFrame(st.raf);
    clearTimeout(st.guard);
    delete running[key];
  }
  function tween(key, from, to, dur, ease, onUpdate, onDone) {
    stop(key);
    if (!dur) { onUpdate(to, 1); if (onDone) onDone(); return; }
    var start = performance.now();
    var st = { raf: 0, guard: 0, value: from };
    running[key] = st;
    function finish() {
      if (running[key] !== st) return;
      stop(key);
      st.value = to;
      onUpdate(to, 1);
      if (onDone) onDone();
    }
    function frame(now) {
      if (running[key] !== st) return;
      var p = Math.min(1, (now - start) / dur);
      if (p >= 1) { finish(); return; }
      var e = ease(p);
      var v = Array.isArray(from) ? from.map(function (f, i) { return f + (to[i] - f) * e; }) : from + (to - from) * e;
      st.value = v;
      onUpdate(v, p);
      st.raf = requestAnimationFrame(frame);
    }
    st.raf = requestAnimationFrame(frame);
    st.guard = setTimeout(finish, dur + 50);
  }
  function current(key, fallback) { return running[key] ? running[key].value : fallback; }

  // =================================================================== SAMPLE DATA (fictional)
  var SAMPLE = {
    run: "r-0912",
    squad: [
      { id: "A", pos: "GKP", club: "ALP", fix: "BRV (H)", mean: 3.9, p10: 1, p90: 7 },
      { id: "B", pos: "DEF", club: "BRV", fix: "ALP (A)", mean: 3.6, p10: 0, p90: 8 },
      { id: "E", pos: "DEF", club: "CDR", fix: "FJD (H)", mean: 3.4, p10: 0, p90: 8 },
      { id: "F", pos: "DEF", club: "DLT", fix: "GRN (A)", mean: 3.2, p10: 0, p90: 8, flag: "75%" },
      { id: "G", pos: "DEF", club: "EMB", fix: "HLX (H)", mean: 3.1, p10: 0, p90: 7 },
      { id: "C", pos: "MID", club: "FJD", fix: "IVY (H)", mean: 5.2, p10: 1, p90: 11, cap: "C" },
      { id: "D", pos: "MID", club: "GRN", fix: "DLT (H)", mean: 4.1, p10: 1, p90: 9 },
      { id: "H", pos: "MID", club: "HLX", fix: "EMB (A)", mean: 4.0, p10: 1, p90: 9 },
      { id: "J", pos: "MID", club: "IVY", fix: "FJD (A)", mean: 3.8, p10: 1, p90: 9 },
      { id: "K", pos: "FWD", club: "JNP", fix: "CDR (H)", mean: 4.9, p10: 1, p90: 13, cap: "V" },
      { id: "L", pos: "FWD", club: "ALP", fix: "BRV (H)", mean: 4.4, p10: 1, p90: 11 }
    ],
    bench: [
      { id: "M", pos: "GKP", club: "BRV", fix: "ALP (A)", mean: 3.0, p10: 1, p90: 6 },
      { id: "N", pos: "DEF", club: "CDR", fix: "FJD (H)", mean: 2.7, p10: 0, p90: 7 },
      { id: "O", pos: "MID", club: "DLT", fix: "GRN (A)", mean: 2.9, p10: 0, p90: 8 },
      { id: "P", pos: "FWD", club: "EMB", fix: "HLX (H)", mean: 3.1, p10: 0, p90: 9 }
    ],
    candidates: {
      Q: { id: "Q", pos: "MID", club: "HLX", fix: "EMB (A)", mean: 6.0, p10: 1, p90: 12 },
      R: { id: "R", pos: "MID", club: "JNP", fix: "CDR (H)", mean: 5.4, p10: 1, p90: 13 }
    },
    // What the what-if service would return for each trial (all from "the API", none computed here).
    trials: {
      hold: { label: "Holding", swap: null, mean: 48.8, p10: 35, p90: 64, delta: 0, worse: null, beat: null, bank: "£0.6m", hits: "1 free left",
        hist: [0.02, 0.05, 0.10, 0.16, 0.20, 0.18, 0.13, 0.08, 0.05, 0.02, 0.01] },
      t1: { label: "Trial: D → Q", swap: { out: "D", "in": "Q" }, mean: 50.7, p10: 36, p90: 67, delta: 1.9, worse: 37, beat: 63, bank: "£0.2m", hits: "free (0 left)",
        hist: [0.015, 0.04, 0.085, 0.14, 0.19, 0.19, 0.15, 0.10, 0.06, 0.025, 0.005] },
      t2: { label: "Trial: H → R (−4)", swap: { out: "H", "in": "R" }, mean: 46.2, p10: 32, p90: 63, delta: -2.6, worse: 59, beat: 41, bank: "£0.3m", hits: "−4 hit",
        hist: [0.03, 0.07, 0.13, 0.18, 0.20, 0.16, 0.11, 0.065, 0.035, 0.015, 0.005] }
    },
    xiScale: [25, 80],
    // Captain options: captain points (doubled by the model). Ranks per appetite come from data.
    captains: [
      { id: "C", club: "FJD", pos: "MID", fix: "IVY (H)", owned: true, mean: 10.4, p10: 2, p90: 22, haul: 16, blank: 31, rank: { safe: 3, balanced: 3, bold: 4 } },
      { id: "K", club: "JNP", pos: "FWD", fix: "CDR (H)", owned: true, mean: 9.8, p10: 2, p90: 26, haul: 19, blank: 38, rank: { safe: 5, balanced: 4, bold: 3 } },
      { id: "H", club: "HLX", pos: "MID", fix: "EMB (A)", owned: true, mean: 8.0, p10: 2, p90: 18, haul: 9, blank: 24, rank: { safe: 1, balanced: 6, bold: 6 } },
      { id: "L", club: "ALP", pos: "FWD", fix: "BRV (H)", owned: true, mean: 8.8, p10: 2, p90: 22, haul: 14, blank: 35, rank: { safe: 4, balanced: 5, bold: 5 } },
      { id: "Q", club: "HLX", pos: "MID", fix: "EMB (A)", owned: false, mean: 12.0, p10: 2, p90: 24, haul: 21, blank: 28, rank: { safe: 2, balanced: 1, bold: 2 } },
      { id: "R", club: "JNP", pos: "MID", fix: "CDR (H)", owned: false, mean: 10.8, p10: 2, p90: 28, haul: 23, blank: 40, rank: { safe: 6, balanced: 2, bold: 1 } }
    ],
    captainRecommended: { safe: "H", balanced: "C", bold: "K" },
    modeHelp: {
      safe: "Safe = lowest blank % first.",
      balanced: "Balanced = highest mean captain points first.",
      bold: "Bold = highest haul % first."
    },
    capScale: [0, 30],
    // Player C, GW14, 5,000 sims: share of sims by points (0..15, last bin = 15+).
    dist: {
      nSims: 5000, mean: 5.2, p10: 1, p90: 11, haulFrom: 10, blankTo: 2,
      shares: [0.06, 0.12, 0.13, 0.10, 0.09, 0.08, 0.08, 0.07, 0.06, 0.05, 0.04, 0.04, 0.03, 0.02, 0.015, 0.015]
    }
  };

  // =================================================================== motion state + tokens
  function updateMotionState() {
    var s = $("#motion-state");
    s.textContent = "System motion: " + (mq.matches ? "reduced (OS setting)" : "full") +
      (root.getAttribute("data-motion") === "reduce" ? " · simulated: reduced" : "");
    renderDurations();
  }
  $("#reduce-toggle").addEventListener("change", function (e) {
    if (e.target.checked) root.setAttribute("data-motion", "reduce"); else root.removeAttribute("data-motion");
    updateMotionState();
  });
  if (mq.addEventListener) mq.addEventListener("change", updateMotionState);

  function renderDurations() {
    var list = $("#dur-list");
    var names = [["--dur-fast", "fast"], ["--dur-fade", "fade (opacity)"], ["--dur-base", "base"], ["--dur-data", "data"],
      ["--dur-layout", "layout"], ["--dur-bar", "bin"], ["--stagger-max", "stagger budget"]];
    list.innerHTML = "<span class='state-label'>Motion durations now (cap 300 ms)</span>";
    names.forEach(function (n) {
      var v = ms(n[0]);
      var row = el("div", { "class": "type-row" },
        "<span class='xs muted'>" + n[1] + "</span><div class='row' style='flex-wrap:nowrap'><div class='dur-bar' style='width:" +
        Math.max(2, v / 300 * 100) + "%'></div><span class='xs num'>" + v + " ms</span></div>");
      list.appendChild(row);
    });
  }

  // generic disclosure toggles (provenance popover)
  $all("[data-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var t = document.getElementById(btn.getAttribute("data-toggle"));
      var open = t.hasAttribute("hidden");
      if (open) t.removeAttribute("hidden"); else t.setAttribute("hidden", "");
      btn.setAttribute("aria-expanded", String(open));
    });
    btn.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        document.getElementById(btn.getAttribute("data-toggle")).setAttribute("hidden", "");
        btn.setAttribute("aria-expanded", "false");
      }
    });
  });

  // roving-tabindex radio group (arrow keys move and select)
  function radioGroup(group, onChange) {
    var items = $all('[role="radio"]', group);
    function select(btn, focus) {
      items.forEach(function (b) {
        var on = b === btn;
        b.setAttribute("aria-checked", String(on));
        b.tabIndex = on ? 0 : -1;
      });
      if (focus) btn.focus();
      onChange(btn);
    }
    items.forEach(function (b, i) {
      b.addEventListener("click", function () { if (b.getAttribute("aria-checked") !== "true") select(b, false); });
      b.addEventListener("keydown", function (e) {
        var d = (e.key === "ArrowRight" || e.key === "ArrowDown") ? 1 : (e.key === "ArrowLeft" || e.key === "ArrowUp") ? -1 : 0;
        if (!d) return;
        e.preventDefault();
        select(items[(i + d + items.length) % items.length], true);
      });
    });
  }

  function pct(v, scale) { return (v - scale[0]) / (scale[1] - scale[0]) * 100; }
  function setRange(bar, p10, p90, mean, scale) {
    var band = $(".band", bar), m = $(".mean", bar);
    band.style.left = pct(p10, scale) + "%";
    band.style.width = (pct(p90, scale) - pct(p10, scale)) + "%";
    m.style.left = pct(mean, scale) + "%";
  }
  function setGhost(bar, p10, p90, scale) {
    var g = $(".ghost", bar);
    g.style.left = pct(p10, scale) + "%";
    g.style.width = (pct(p90, scale) - pct(p10, scale)) + "%";
  }
  function fmt1(v) { return (Math.round(v * 10) / 10).toFixed(1); }
  function signed(v) { return v > 0 ? "+" + fmt1(v) : v < 0 ? "−" + fmt1(-v) : "0.0"; }

  // =================================================================== DEMO 1: transfer swap
  var trialKey = "hold";
  var allPlayers = {};
  SAMPLE.squad.concat(SAMPLE.bench).forEach(function (p) { allPlayers[p.id] = p; });
  Object.keys(SAMPLE.candidates).forEach(function (k) { allPlayers[k] = SAMPLE.candidates[k]; });

  function tokenHTML(p, opts) {
    var badge = p.cap === "C" ? "<span class='t-badge c' aria-hidden='true'>C</span>" : p.cap === "V" ? "<span class='t-badge v' aria-hidden='true'>V</span>" : "";
    var flag = p.flag ? "<span class='t-flag badge badge--risk' aria-hidden='true'><span class='diamond'></span>" + p.flag + "</span>" : "";
    return badge + flag + "<div class='t-name'>Player " + p.id + "</div><div class='t-fix'>vs " + p.fix +
      "</div><div class='t-xp'><b>" + fmt1(p.mean) + "</b> · " + p.p10 + "–" + p.p90 + "</div>";
  }
  function tokenLabel(p, wasId) {
    return "Player " + p.id + ", " + p.pos + ", club " + p.club + ", " + p.fix + ", mean " + fmt1(p.mean) +
      ", range " + p.p10 + " to " + p.p90 + (p.cap === "C" ? ", captain" : p.cap === "V" ? ", vice-captain" : "") +
      (p.flag ? ", doubtful " + p.flag : "") + (wasId ? ", trial transfer in, replaces Player " + wasId : "");
  }
  function playerInSlot(baseId, key) {
    var sw = SAMPLE.trials[key].swap;
    return sw && sw.out === baseId ? allPlayers[sw["in"]] : allPlayers[baseId];
  }
  function paintToken(btn, baseId, key) {
    var p = playerInSlot(baseId, key);
    var swapped = p.id !== baseId;
    btn.innerHTML = tokenHTML(swapped ? Object.assign({}, p, { cap: allPlayers[baseId].cap }) : p);
    btn.classList.toggle("is-in", swapped);
    if (swapped) btn.setAttribute("data-was", "IN · was Player " + baseId); else btn.removeAttribute("data-was");
    btn.setAttribute("aria-label", tokenLabel(p, swapped ? baseId : null));
  }
  function buildPitch() {
    var pitch = $("#pitch"), bench = $("#bench");
    ["FWD", "MID", "DEF", "GKP"].forEach(function (pos) {
      var line = el("div", { "class": "pitch-line" });
      SAMPLE.squad.filter(function (p) { return p.pos === pos; }).forEach(function (p) {
        var b = el("button", { "class": "token", type: "button", "data-base": p.id });
        paintToken(b, p.id, "hold");
        line.appendChild(b);
      });
      pitch.appendChild(line);
    });
    SAMPLE.bench.forEach(function (p, i) {
      var b = el("button", { "class": "token", type: "button", "data-base": p.id });
      paintToken(b, p.id, "hold");
      b.insertAdjacentHTML("afterbegin", "<span class='t-badge v' aria-hidden='true'>" + (p.pos === "GKP" ? "GK" : i) + "</span>");
      bench.appendChild(b);
    });
  }

  var histOverlay;
  function paintPanel(t, animate) {
    var dur = animate ? ms("--dur-data") : 0;
    var hold = SAMPLE.trials.hold;
    var meanEl = $("#pvh-mean");
    var from = current("pvh-mean", parseFloat(meanEl.textContent));
    tween("pvh-mean", from, t.mean, dur, EASE.standard, function (v) { meanEl.textContent = fmt1(v); });

    var d = $("#pvh-delta");
    d.className = "delta " + (t.delta > 0 ? "delta--good" : t.delta < 0 ? "delta--bad" : "delta--zero");
    d.textContent = (t.delta > 0 ? "▲ " : t.delta < 0 ? "▼ " : "= ") + signed(t.delta);

    var was = $("#pvh-was");
    if (t === hold) was.setAttribute("hidden", "");
    else { was.removeAttribute("hidden"); was.textContent = "was " + fmt1(hold.mean) + " holding · P10 " + hold.p10 + " → " + t.p10 + " · P90 " + hold.p90 + " → " + t.p90; }

    var bar = $("#pvh-range");
    setRange(bar, t.p10, t.p90, t.mean, SAMPLE.xiScale);
    bar.classList.toggle("show-ghost", t !== hold);
    $("#pvh-range-nums").textContent = t.p10 + "–" + t.p90;

    var risk = $("#pvh-risk .fill");
    risk.style.width = (t.worse == null ? 0 : t.worse) + "%";
    $("#pvh-risk-v").textContent = t.worse == null ? "—" : t.worse + "%";
    $("#pvh-beat").textContent = t.beat == null ? "Beats holding: — (this is holding)" : "Beats holding in " + t.beat + "% of simulations";
    $("#pvh-bank").textContent = "bank " + t.bank;
    var hits = $("#pvh-hits");
    hits.textContent = t.hits;
    hits.previousElementSibling.previousElementSibling.textContent = t.hits.indexOf("−4") === 0 ? "◆" : "✓";
    hits.previousElementSibling.previousElementSibling.className = "sign " + (t.hits.indexOf("−4") === 0 ? "" : "good");
    hits.previousElementSibling.previousElementSibling.style.color = t.hits.indexOf("−4") === 0 ? "var(--color-risk)" : "";
    $("#pvh-state").textContent = t.label;
    $("#pvh-state").className = "badge" + (t === hold ? "" : " badge--accent");
    if (histOverlay) histOverlay.morph(t.hist, animate);
  }

  function trySwap(key) {
    if (key === trialKey) return;
    var prev = trialKey;
    trialKey = key;
    var t = SAMPLE.trials[key];
    // Simulated API wait (not animation): numbers dim and say "Evaluating…" until the answer arrives.
    var state = $("#pvh-state");
    state.textContent = "Evaluating…";
    $("#pvh-mean").parentNode.classList.add("evaluating");
    setTimeout(function () {
      if (trialKey !== key) return; // latest request wins
      $("#pvh-mean").parentNode.classList.remove("evaluating");
      var affected = {};
      [SAMPLE.trials[prev].swap, t.swap].forEach(function (s) { if (s) affected[s.out] = true; });
      var r = reduced();
      Object.keys(affected).forEach(function (baseId) {
        var btn = $('.token[data-base="' + baseId + '"]');
        if (r) { btn.classList.remove("anim-exit", "anim-enter"); paintToken(btn, baseId, key); return; }
        btn.classList.remove("anim-enter");
        btn.classList.add("anim-exit");
        setTimeout(function () {
          paintToken(btn, baseId, key);
          btn.classList.remove("anim-exit");
          void btn.offsetWidth;
          btn.classList.add("anim-enter");
        }, ms("--dur-fast"));
      });
      paintPanel(t, true);
      $("#swap-timing").textContent = r
        ? "Reduced motion: swap 0 ms, numbers 0 ms; change explained by 'IN · was' and 'was … holding' text."
        : "Token out " + ms("--dur-fast") + " ms + in " + (ms("--dur-layout") - ms("--dur-fast")) + " ms = " + ms("--dur-layout") +
          " ms; numbers, range, risk " + ms("--dur-data") + " ms. (The 350 ms wait before is the simulated API, not animation.)";
      $("#swap-live").textContent = t.swap
        ? "Trial plan: " + fmt1(t.mean) + " points, " + (t.delta >= 0 ? "up " : "down ") + fmt1(Math.abs(t.delta)) +
          " on holding, range " + t.p10 + " to " + t.p90 + ", beats holding in " + t.beat + " percent of simulations."
        : "Back to holding: " + fmt1(t.mean) + " points, range " + t.p10 + " to " + t.p90 + ".";
    }, 350);
  }

  // Histogram renderer: bins as rects; supports overlay (hold outline + plan fill) and morphing.
  function histogram(container, opts) {
    var W = opts.W || 360, H = opts.H || 150, padL = 8, padR = 8, padT = 22, padB = 22;
    var n = opts.bins;
    var bw = (W - padL - padR) / n;
    var maxShare = opts.max;
    var s = svg("svg", { viewBox: "0 0 " + W + " " + H, "aria-hidden": "true", focusable: "false" });
    var base = H - padB;
    s.appendChild(svg("line", { x1: padL, x2: W - padR, y1: base, y2: base, stroke: "rgba(255,255,255,0.18)" }));
    function hFor(share) { return share / maxShare * (H - padT - padB); }
    var rects = [], outlines = [];
    for (var i = 0; i < n; i++) {
      if (opts.overlay) {
        var o = svg("rect", { "class": "hold", x: padL + i * bw + 2, width: bw - 4, y: base, height: 0 });
        outlines.push(o);
      }
      var cls = opts.classFor ? opts.classFor(i) : "";
      var r = svg("rect", { "class": opts.overlay ? "plan" : "bin " + cls, x: padL + i * bw + 1.5, width: bw - 3, y: base, height: 0, rx: 2 });
      if (cls === "blank") r.style.fill = "url(#hatch-bad)"; // inline so the fragment resolves against the document
      rects.push(r);
      s.appendChild(r);
    }
    outlines.forEach(function (o) { s.appendChild(o); });
    (opts.ticks || []).forEach(function (t) {
      var tx = svg("text", { "class": "axis", x: padL + t.i * bw + bw / 2, y: H - 6, "text-anchor": "middle" });
      tx.textContent = t.label;
      s.appendChild(tx);
    });
    container.appendChild(s);
    var shown = new Array(n).fill(0);
    function set(shares, target) {
      shares.forEach(function (sh, i) {
        var h = hFor(sh);
        target[i].setAttribute("y", base - h);
        target[i].setAttribute("height", h);
      });
    }
    return {
      svg: s, rects: rects, base: base, bw: bw, padL: padL, padT: padT, hFor: hFor,
      setHold: function (shares) { set(shares, outlines); },
      setNow: function (shares) { shown = shares.slice(); set(shares, rects); },
      morph: function (shares, animate) {
        var from = current("hist-" + container.id, shown);
        tween("hist-" + container.id, from, shares, animate ? ms("--dur-data") : 0, EASE.standard, function (v) { set(v, rects); shown = v; });
      }
    };
  }

  function initSwap() {
    buildPitch();
    var hold = SAMPLE.trials.hold;
    histOverlay = histogram($("#overlay-dist"), {
      bins: 11, max: 0.22, overlay: true,
      ticks: [{ i: 0, label: "25" }, { i: 3, label: "40" }, { i: 6, label: "55" }, { i: 9, label: "70" }, { i: 10, label: "75+" }]
    });
    histOverlay.setHold(hold.hist);
    histOverlay.setNow(hold.hist);
    setRange($("#pvh-range-hold"), hold.p10, hold.p90, hold.mean, SAMPLE.xiScale);
    setGhost($("#pvh-range"), hold.p10, hold.p90, SAMPLE.xiScale);
    paintPanel(hold, false);
    $("#pvh-range-nums").textContent = hold.p10 + "–" + hold.p90;
    $("#try-1").addEventListener("click", function () { trySwap("t1"); });
    $("#try-2").addEventListener("click", function () { trySwap("t2"); });
    $("#try-reset").addEventListener("click", function () { trySwap("hold"); });
  }

  // =================================================================== DEMO 2: re-rank (FLIP)
  var capMode = "balanced", capShow = "owned";
  function capRow(c, pos, rec) {
    var li = el("li", { "class": "rank-item" + (rec ? " is-rec" : ""), "data-id": c.id });
    var range = "<div class='rangebar' role='img' aria-label='Mean " + fmt1(c.mean) + ", range " + c.p10 + " to " + c.p90 + "'><div class='track'></div><div class='band' style='left:" +
      pct(c.p10, SAMPLE.capScale) + "%;width:" + (pct(c.p90, SAMPLE.capScale) - pct(c.p10, SAMPLE.capScale)) + "%'></div><div class='mean' style='left:" + pct(c.mean, SAMPLE.capScale) + "%'></div></div>";
    li.innerHTML = "<span class='rk'>" + pos + "</span>" +
      "<div><div class='nm'>Player " + c.id + (rec ? " <span class='badge badge--accent'>Recommended (" + capMode + ")</span>" : "") +
      (c.owned ? "" : " <span class='badge'>Target · needs a transfer</span>") + "<span class='moved' aria-hidden='true'></span></div>" +
      "<div class='meta'>" + c.pos + " · " + c.club + " · " + c.fix + "</div></div>" +
      "<div><div class='row' style='gap:8px;flex-wrap:nowrap'><span class='mean'>" + fmt1(c.mean) + "</span><span class='xs muted num'>" + c.p10 + "–" + c.p90 + "</span></div>" + range + "</div>" +
      "<div class='hbmini'><span class='h'>▲ haul " + c.haul + "%</span><span class='b'>▼ blank " + c.blank + "%</span></div>";
    return li;
  }
  function capVisible() {
    return SAMPLE.captains
      .filter(function (c) { return capShow === "all" || c.owned; })
      .sort(function (a, b) { return a.rank[capMode] - b.rank[capMode]; }); // sort by stored rank
  }
  function renderCaptains(animate) {
    var list = $("#cap-list");
    var r = reduced();
    var firstTop = {}, oldPos = {};
    $all(".rank-item", list).forEach(function (it, i) {
      firstTop[it.getAttribute("data-id")] = it.getBoundingClientRect().top;
      oldPos[it.getAttribute("data-id")] = i + 1;
    });
    var listTop = list.getBoundingClientRect().top;
    var oldNodes = {};
    $all(".rank-item", list).forEach(function (it) { oldNodes[it.getAttribute("data-id")] = it; });

    var vis = capVisible();
    var rec = SAMPLE.captainRecommended[capMode];
    var keep = {};
    vis.forEach(function (c) { keep[c.id] = true; });

    // leaving rows: fade out as absolutely positioned ghosts so the others can move at once
    Object.keys(oldNodes).forEach(function (id) {
      if (keep[id]) return;
      var node = oldNodes[id];
      if (!animate || r) { node.remove(); return; }
      var top = node.getBoundingClientRect().top - listTop;
      node.style.position = "absolute"; node.style.left = "0"; node.style.right = "0"; node.style.top = top + "px";
      node.classList.add("is-leaving");
      setTimeout(function () { node.remove(); }, ms("--dur-fast"));
    });

    vis.forEach(function (c, i) {
      var row = capRow(c, i + 1, c.id === rec);
      var old = oldNodes[c.id];
      if (old) list.replaceChild(row, old); else row.classList.add(animate && !r ? "is-entering" : "x");
      list.appendChild(row); // append in new order (moves existing)
      var mv = $(".moved", row);
      if (animate && oldPos[c.id] && oldPos[c.id] !== i + 1 && r) {
        // Reduced motion: static rank-change marker (position change in the list, not a data value)
        var d = oldPos[c.id] - (i + 1);
        mv.textContent = d > 0 ? "▲" + d : "▼" + (-d);
        mv.className = "moved " + (d > 0 ? "up" : "down");
        mv.removeAttribute("aria-hidden");
        mv.setAttribute("aria-label", d > 0 ? "moved up " + d : "moved down " + (-d));
      }
    });
    $all(".rank-item.x", list).forEach(function (n) { n.classList.remove("x"); });

    if (animate && !r) {
      var dur = ms("--dur-layout");
      $all(".rank-item", list).forEach(function (it) {
        var id = it.getAttribute("data-id");
        if (!keep[id] || firstTop[id] == null) return;
        var dy = firstTop[id] - it.getBoundingClientRect().top;
        if (!dy) return;
        it.style.transition = "none";
        it.style.transform = "translateY(" + dy + "px)";
        void it.offsetWidth;
        it.style.transition = "transform " + dur + "ms var(--ease-standard)";
        it.style.transform = "";
        setTimeout(function () { it.style.transition = ""; }, dur + 20);
      });
    }
    $("#mode-help").textContent = SAMPLE.modeHelp[capMode] + " Captain points are doubled by the model, not by the page.";
    if (animate) {
      $("#rank-timing").textContent = r
        ? "Reduced motion: instant reorder; moved rows show ▲/▼ markers."
        : "Rows move " + ms("--dur-layout") + " ms (FLIP); leaving rows fade " + ms("--dur-fast") + " ms; new rows enter " + ms("--dur-base") + " ms.";
      $("#rank-live").textContent = "List re-ordered: " + capMode + ", " + (capShow === "all" ? "including targets" : "my XI only") +
        ". Player " + vis[0].id + " now first; recommended: Player " + rec + ".";
    }
  }
  function initRank() {
    renderCaptains(false);
    radioGroup($("#appetite"), function (b) { capMode = b.getAttribute("data-mode"); renderCaptains(true); });
    radioGroup($("#showset"), function (b) { capShow = b.getAttribute("data-show"); renderCaptains(true); });
  }

  // =================================================================== DEMO 3: distribution build
  var distChart;
  function initDist() {
    var d = SAMPLE.dist;
    var ticks = [0, 2, 4, 6, 8, 10, 12, 15].map(function (i) { return { i: i, label: i === 15 ? "15+" : String(i) }; });
    distChart = histogram($("#dist-main"), {
      bins: d.shares.length, max: 0.14, ticks: ticks, W: 600, H: 220,
      classFor: function (i) { return i <= d.blankTo ? "blank" : i >= d.haulFrom ? "haul" : ""; }
    });
    // markers: P10, P90 (dashed) and mean (solid), from data
    var s = distChart.svg;
    function xAt(v) { return distChart.padL + (v + 0.5) * distChart.bw; }
    var g = svg("g", { "class": "marker", opacity: "0" });
    [["P10 " + d.p10, d.p10, "4 3"], ["P90 " + d.p90, d.p90, "4 3"], ["mean " + fmt1(d.mean), d.mean, null]].forEach(function (m, k) {
      var x = xAt(m[1]);
      var ln = svg("line", { x1: x, x2: x, y1: 14, y2: distChart.base, stroke: k === 2 ? "#ECEFF4" : "#B7C0CC", "stroke-width": k === 2 ? 2 : 1.5 });
      if (m[2]) ln.setAttribute("stroke-dasharray", m[2]);
      g.appendChild(ln);
      var tx = svg("text", { "class": "mk-label", x: x + (k === 0 ? -3 : 3), y: 11, "text-anchor": k === 0 ? "end" : "start" });
      tx.textContent = m[0];
      g.appendChild(tx);
    });
    s.appendChild(g);
    distChart.markers = g;
    var tb = $("#dist-table tbody");
    d.shares.forEach(function (sh, i) {
      tb.appendChild(el("tr", null, "<td>" + (i === 15 ? "15+" : i) + "</td><td class='num'>" + Math.round(sh * 1000) / 10 + "%</td>"));
    });
    $("#dist-table-btn").addEventListener("click", function (e) {
      var t = $("#dist-table"), open = t.hasAttribute("hidden");
      if (open) t.removeAttribute("hidden"); else t.setAttribute("hidden", "");
      e.target.setAttribute("aria-expanded", String(open));
      e.target.textContent = open ? "Hide table" : "Show as table";
    });
    $("#dist-build").addEventListener("click", buildDist);
    buildDist();
  }
  function buildDist() {
    var d = SAMPLE.dist, r = reduced();
    var bar = ms("--dur-bar"), step = ms("--stagger-step"), maxS = ms("--stagger-max"), total = ms("--dur-layout");
    var g = distChart.markers;
    g.style.transition = "none";
    g.setAttribute("opacity", "0");
    distChart.rects.forEach(function (rc, i) {
      rc.classList.remove("grow");
      rc.style.animationDelay = Math.min(i * step, maxS) + "ms";
    });
    distChart.setNow(d.shares);
    void distChart.svg.getBoundingClientRect();
    if (!r) distChart.rects.forEach(function (rc) { rc.classList.add("grow"); });
    var cnt = $("#sim-count");
    tween("simcount", 0, d.nSims, r ? 0 : total, EASE.linear, function (v) { cnt.textContent = Math.round(v).toLocaleString("en-GB"); });
    var markerFade = 80;
    setTimeout(function () {
      g.style.transition = r ? "none" : "opacity " + markerFade + "ms linear";
      g.setAttribute("opacity", "1");
      g.style.opacity = "1";
    }, r ? 0 : total - markerFade);
    g.style.opacity = "0";
    $("#dist-timing").textContent = r
      ? "Reduced motion: final chart shown at once (0 ms)."
      : "Bins " + bar + " ms each, stagger " + step + " ms/bin (max " + maxS + " ms); markers fade " + markerFade + " ms at " + (total - markerFade) + " ms. Total " + total + " ms.";
  }

  // =================================================================== compare table
  function initCompare() {
    var cols = ["Player C", "Player K", "Player Q"];
    var rows = [
      ["group", "Projection · GW14"],
      ["Mean", ["5.2", "4.9", "6.0"], 2, "▲ highest"],
      ["P10–P90", ["1–11", "1–13", "1–12"]],
      ["Haul (10+)", ["16%", "19%", "21%"], 2, "▲ highest"],
      ["Blank (≤2)", ["31%", "38%", "28%"], 2, "▼ lowest"],
      ["group", "Why (top driver)"],
      ["", ["Home; xG 0.62/90 (+0.9)", "Penalties 1st (+0.7)", "Weak opponent defence (+1.1)"]],
      ["group", "Fixtures · next 3"],
      ["", ["IVY (H) 2 · ALP (A) 3 · GRN (H) 2", "CDR (H) 2 · FJD (A) 4 · IVY (H) 3", "EMB (A) 3 · BRV (H) 2 · JNP (A) 4"]],
      ["group", "Minutes and attack (season)"],
      ["Minutes / starts", ["1,084 / 13", "1,010 / 12", "1,122 / 13"]],
      ["xG / xA", ["5.9 / 2.1", "6.8 / 1.2", "4.4 / 3.0"]],
      ["P(60+ mins)", ["phase 2", "phase 2", "phase 2"], -1],
      ["Set pieces", ["corners 1st", "penalties 1st", "penalties 1st"]],
      ["group", "Price and ownership"],
      ["Price / sell", ["£8.4m / £8.2m", "£7.6m / £7.5m", "£7.1m (not owned)"]],
      ["Overall / top 100", ["31.0% / 74%", "18.2% / 52%", "23.4% / 61%"]],
      ["Price forecast", ["phase 3", "phase 3", "phase 3"], -1]
    ];
    var t = $("#compare-table");
    var head = "<thead><tr><th scope='col'><span class='sr-only'>Field</span></th>" + cols.map(function (c) { return "<th scope='col'>" + c + "</th>"; }).join("") + "</tr></thead>";
    var body = rows.map(function (r) {
      if (r[0] === "group") return "<tr class='group'><th scope='rowgroup' colspan='" + (cols.length + 1) + "'>" + r[1] + "</th></tr>";
      return "<tr><th scope='row'>" + r[0] + "</th>" + r[1].map(function (v, i) {
        if (r[2] === -1) return "<td class='na'>" + v + "</td>";
        var best = r[2] === i; // best marker index is part of the sample data, not computed
        return "<td" + (best ? " class='best'" : "") + ">" + v + (best ? "<span class='mk'>" + r[3] + "</span>" : "") + "</td>";
      }).join("") + "</tr>";
    }).join("");
    t.innerHTML = "<caption class='sr-only'>Comparison of three sample players</caption>" + head + "<tbody>" + body + "</tbody>";
  }

  // =================================================================== plan ahead: FDR grid + paths
  function initPlan() {
    var gws = ["GW14", "GW15", "GW16", "GW17", "GW18", "GW19"];
    var rows = [
      ["Player C · MID", [["IVY", "H", 2], ["ALP", "A", 3], ["GRN", "H", 2], ["BRV", "A", 4], [["DLT", "H", 2], ["EMB", "A", 3]], ["HLX", "H", 3]]],
      ["Player D · MID", [["DLT", "H", 2, 1], ["FJD", "A", 4], ["IVY", "H", 3], null, ["ALP", "A", 5], ["CDR", "H", 2]]],
      ["Player K · FWD", [["CDR", "H", 2], ["FJD", "A", 4], ["IVY", "H", 3], ["EMB", "A", 3], ["GRN", "H", 1], ["ALP", "A", 4]]],
      ["Player B · DEF", [["ALP", "A", 3], ["HLX", "H", 2], ["JNP", "A", 5], ["CDR", "H", 2], ["IVY", "A", 3], ["DLT", "H", 2]]],
      ["Player F · DEF", [["GRN", "A", 4], ["EMB", "H", 1], ["ALP", "H", 3], ["FJD", "A", 4], ["HLX", "H", 2], ["BRV", "A", 3]]],
      ["Player A · GKP", [["BRV", "H", 3], ["CDR", "A", 2], ["DLT", "H", 2], ["IVY", "A", 3], ["JNP", "H", 4], ["GRN", "A", 3]]]
    ];
    function cell(c) {
      if (!c) return "<td><span class='fdr fdr-blank' aria-label='Blank gameweek: no fixture'>BLANK</span></td>";
      if (Array.isArray(c[0])) return "<td><span class='fdr-double' aria-label='Double gameweek'>" + c.map(function (x) {
        return "<span class='fdr fdr-" + x[2] + "' style='height:30px'>" + x[0] + " (" + x[1] + ") <b>" + x[2] + "</b></span>";
      }).join("") + "</span></td>";
      return "<td><span class='fdr fdr-" + c[2] + (c[3] ? " is-path" : "") + "' aria-label='" + c[0] + (c[1] === "H" ? " home" : " away") + ", difficulty " + c[2] + (c[3] ? ", sold in path 1" : "") + "'>" + c[0] + " (" + c[1] + ")<b>" + c[2] + "</b></span></td>";
    }
    $("#fdr-table").innerHTML = "<caption class='sr-only'>Squad fixtures by gameweek with difficulty 1 to 5</caption><thead><tr><th scope='col'>Player</th>" +
      gws.map(function (g, i) { return "<th scope='col'>" + g + (i === 3 ? " <span class='badge badge--risk'>BLANK ×2 clubs</span>" : i === 4 ? " <span class='badge'>DOUBLE</span>" : "") + "</th>"; }).join("") +
      "</tr></thead><tbody>" + rows.map(function (r) { return "<tr><th scope='row'>" + r[0] + "</th>" + r[1].map(cell).join("") + "</tr>"; }).join("") + "</tbody>";

    var paths = [
      { id: "p1", rec: true, moves: "GW14 D → Q · GW15 roll · GW16 F → S", hits: "no hits", mean: "+4.6", r: "−9 to +18", beat: 66 },
      { id: "p2", moves: "GW14 roll · GW15 D → Q, F → S", hits: "no hits", mean: "+3.9", r: "−10 to +17", beat: 62 },
      { id: "p3", moves: "GW14 D → Q, H → R", hits: "−4", mean: "+2.2", r: "−14 to +19", beat: 55 },
      { id: "p4", moves: "Hold all 6 GWs", hits: "no hits", mean: "0.0", r: "baseline", beat: null }
    ];
    $("#path-list").innerHTML = paths.map(function (p, i) {
      return "<li class='rank-item" + (p.rec ? " is-rec" : "") + "'><span class='rk'>" + (i + 1) + "</span><div><div class='nm'>" + p.moves +
        (p.rec ? " <span class='badge badge--accent'>Recommended</span>" : "") + "</div><div class='meta'>" + p.hits + "</div></div>" +
        "<div><span class='mean'>" + p.mean + "</span> <span class='xs muted'>vs hold over 6 GWs · " + p.r + "</span></div>" +
        "<div class='hbmini'>" + (p.beat == null ? "<span>holding</span>" : "<span>beats hold " + p.beat + "%</span>") +
        " <button class='btn btn--sm' type='button'>Open in sandbox</button></div></li>";
    }).join("");
  }

  // =================================================================== model trust charts
  function initTrust() {
    // trend
    var gw = [8, 9, 10, 11, 12, 13, 14];
    var champ = [2.41, 2.35, 2.52, 2.30, 2.28, 2.33, 2.25];
    var chall = [2.45, 2.30, 2.44, 2.27, 2.20, 2.29, 2.21];
    var ciLo = [2.24, 2.18, 2.33, 2.12, 2.10, 2.15, 2.08], ciHi = [2.58, 2.52, 2.71, 2.48, 2.46, 2.51, 2.42];
    var W = 380, H = 200, L = 36, R = 10, T = 12, B = 26, y0 = 1.9, y1 = 2.8;
    function X(i) { return L + i * (W - L - R) / (gw.length - 1); }
    function Y(v) { return T + (y1 - v) / (y1 - y0) * (H - T - B); }
    var s = svg("svg", { viewBox: "0 0 " + W + " " + H, "aria-hidden": "true" });
    [2.0, 2.2, 2.4, 2.6, 2.8].forEach(function (v) {
      s.appendChild(svg("line", { "class": "gridline", x1: L, x2: W - R, y1: Y(v), y2: Y(v) }));
      var t = svg("text", { "class": "axis", x: L - 6, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = v.toFixed(1); s.appendChild(t);
    });
    gw.forEach(function (g, i) { var t = svg("text", { "class": "axis", x: X(i), y: H - 8, "text-anchor": "middle" }); t.textContent = "GW" + g; s.appendChild(t); });
    var area = "M" + ciHi.map(function (v, i) { return X(i) + "," + Y(v); }).join("L") + "L" + ciLo.slice().reverse().map(function (v, i) { return X(gw.length - 1 - i) + "," + Y(v); }).join("L") + "Z";
    s.appendChild(svg("path", { "class": "ci", d: area }));
    s.appendChild(svg("polyline", { "class": "s1", points: champ.map(function (v, i) { return X(i) + "," + Y(v); }).join(" ") }));
    var ch = svg("polyline", { "class": "s2", points: chall.map(function (v, i) { return X(i) + "," + Y(v); }).join(" ") });
    s.appendChild(ch);
    champ.forEach(function (v, i) { s.appendChild(svg("circle", { "class": "pt", cx: X(i), cy: Y(v), r: 3.5 })); });
    $("#trend-chart").appendChild(s);
    $("#toggle-challenger").addEventListener("change", function (e) { ch.style.opacity = e.target.checked ? "1" : "0"; });

    // calibration
    var CAL = {
      cs: { obs: [0.06, 0.13, 0.27, 0.33, 0.47, 0.52], n: [212, 180, 141, 96, 51, 22], brier: 0.198 },
      p60: { obs: [0.09, 0.18, 0.22, 0.38, 0.41, 0.61], n: [88, 64, 70, 92, 130, 410], brier: 0.141 },
      gi: { obs: [0.04, 0.17, 0.21, 0.40, 0.42, 0.63], n: [390, 210, 120, 66, 30, 12], brier: 0.172 }
    };
    var pred = [0.05, 0.15, 0.25, 0.35, 0.45, 0.55];
    var CW = 300, CH = 240, cl = 34, cb = 28, ct = 10, cr = 10;
    function cx(v) { return cl + v / 0.7 * (CW - cl - cr); }
    function cy(v) { return ct + (0.7 - v) / 0.7 * (CH - ct - cb); }
    var cs = svg("svg", { viewBox: "0 0 " + CW + " " + CH, "aria-hidden": "true" });
    [0, 0.2, 0.4, 0.6].forEach(function (v) {
      cs.appendChild(svg("line", { "class": "gridline", x1: cl, x2: CW - cr, y1: cy(v), y2: cy(v) }));
      var t = svg("text", { "class": "axis", x: cl - 6, y: cy(v) + 4, "text-anchor": "end" }); t.textContent = Math.round(v * 100) + "%"; cs.appendChild(t);
      var t2 = svg("text", { "class": "axis", x: cx(v), y: CH - 10, "text-anchor": "middle" }); t2.textContent = Math.round(v * 100) + "%"; cs.appendChild(t2);
    });
    cs.appendChild(svg("line", { "class": "diag", x1: cx(0), y1: cy(0), x2: cx(0.7), y2: cy(0.7) }));
    var pts = pred.map(function (p) { var c = svg("circle", { "class": "pt", cx: cx(p), cy: cy(p), r: 5 }); cs.appendChild(c); return c; });
    var lbls = pred.map(function (p) { var t = svg("text", { "class": "pt-lbl", x: cx(p) + 7, y: cy(p) - 6 }); cs.appendChild(t); return t; });
    $("#calib-chart").appendChild(cs);
    var shownObs = pred.slice();
    function paintCal(ev, animate) {
      var d = CAL[ev];
      d.n.forEach(function (n, i) { lbls[i].textContent = "n=" + n; });
      var from = current("calib", shownObs);
      tween("calib", from, d.obs, animate ? ms("--dur-data") : 0, EASE.standard, function (v) {
        shownObs = v;
        v.forEach(function (o, i) { pts[i].setAttribute("cy", cy(o)); lbls[i].setAttribute("y", cy(o) - 6); });
      });
      $("#brier").textContent = "Brier score: " + d.brier.toFixed(3) + " (lower is better).";
    }
    paintCal("cs", false);
    radioGroup($("#calib-event"), function (b) { paintCal(b.getAttribute("data-ev"), true); });

    // scorecard
    var sc = [["GKP", "1.62", "4.1", "0.01", "40"], ["DEF", "1.95", "9.8", "0.06", "180"], ["MID", "2.41", "11.2", "0.14", "210"], ["FWD", "2.66", "12.5", "0.21", "75"]];
    $("#scorecard").innerHTML = "<caption class='sr-only'>Mean absolute error by position, last 7 GWs</caption><thead><tr><th scope='col'>Position</th><th class='num' scope='col'>Points</th><th class='num' scope='col'>Minutes</th><th class='num' scope='col'>Goals</th><th class='num' scope='col'>n</th></tr></thead><tbody>" +
      sc.map(function (r) { return "<tr><th scope='row'>" + r[0] + "</th>" + r.slice(1).map(function (v) { return "<td class='num'>" + v + "</td>"; }).join("") + "</tr>"; }).join("") + "</tbody>";

    // champion vs challenger
    var CC = [
      { id: "c-17", what: "home factor 1.07 → 1.05", diff: -0.06, lo: -0.11, hi: -0.02, verdict: "Wins", cls: "good", icon: "▲", note: "Better on points error, calibration and decisions over 8 held-out GWs. PR #41 awaits your approval." },
      { id: "c-18", what: "bonus scale 1.0 → 1.1", diff: -0.02, lo: -0.08, hi: 0.04, verdict: "Inconclusive", cls: "neutral", icon: "=", note: "Difference is within noise (CI crosses zero). Champion stays." },
      { id: "c-19", what: "recent window 6 → 4 GWs", diff: 0.05, lo: 0.01, hi: 0.10, verdict: "Loses", cls: "bad", icon: "▼", note: "Higher error on held-out GWs. Discarded." }
    ];
    function cpos(v) { return 50 + v / 0.2 * 50; }
    $("#cc-cards").innerHTML = CC.map(function (c) {
      return "<div class='nm-well' style='padding:12px 14px'><div class='row' style='justify-content:space-between'><strong class='sm'>" + c.id + " · " + c.what + "</strong>" +
        "<span class='verdict badge badge--" + c.cls + "'>" + c.icon + " " + c.verdict + "</span></div>" +
        "<div class='ci-row'><span class='xs muted'>Points MAE diff</span><div class='ci-track' role='img' aria-label='Difference " + c.diff + ", 90 percent interval " + c.lo + " to " + c.hi + "'><div class='zero'></div>" +
        "<div class='ci-bar' style='left:" + cpos(c.lo) + "%;width:" + (cpos(c.hi) - cpos(c.lo)) + "%'></div><div class='ci-pt' style='left:" + cpos(c.diff) + "%'></div></div>" +
        "<span class='xs num text-2'>" + (c.diff > 0 ? "+" : "") + c.diff.toFixed(2) + " [" + c.lo.toFixed(2) + ", " + c.hi.toFixed(2) + "]</span></div>" +
        "<div class='range-labels xs' style='padding:0 96px 0 132px'><span>← challenger better</span><span>worse →</span></div>" +
        "<p class='xs text-2'>" + c.note + "</p></div>";
    }).join("");
  }

  // =================================================================== boot
  updateMotionState();
  initSwap();
  initRank();
  initDist();
  initCompare();
  initPlan();
  initTrust();
})();
