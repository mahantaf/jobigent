/* Jobigent's site. Plain script, no library, no request, no storage.
   Without it every page shows its finished state. */
(function () {
  "use strict";
  var root = document.documentElement;
  var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var canWatch = "IntersectionObserver" in window;
  root.classList.add("js");

  function $(sel, from) { return (from || document).querySelector(sel); }
  function all(sel, from) { return Array.prototype.slice.call((from || document).querySelectorAll(sel)); }
  function later(fn, wait) { return window.setTimeout(fn, wait); }
  function seen(el, fn, share) {
    if (!el) { return; }
    if (!canWatch) { fn(); return; }
    var w = new IntersectionObserver(function (found) {
      found.forEach(function (f) { if (f.isIntersecting) { w.disconnect(); fn(); } });
    }, { threshold: share || 0.3 });
    w.observe(el);
  }

  /* ---- reveal ---- */
  all(".rv").forEach(function (el) {
    if (still || !canWatch) { el.classList.add("in"); return; }
    seen(el, function () { el.classList.add("in"); }, 0.15);
  });

  /* ---- copy the commands ---- */
  var copySlot = $("#copy"), cmds = $("#cmds");
  if (copySlot && cmds && navigator.clipboard) {
    var cb = document.createElement("button");
    cb.className = "btn"; cb.type = "button"; cb.textContent = "Copy";
    cb.addEventListener("click", function () {
      var text = cmds.textContent.split("\n").map(function (line) { return line.replace(/^\S\s/, ""); }).join("\n");
      navigator.clipboard.writeText(text).then(function () {
        cb.textContent = "Copied"; later(function () { cb.textContent = "Copy"; }, 1600);
      });
    });
    copySlot.appendChild(cb);
  }

  /* ---- the recorded run: terminal and board ---- */
  var board = $("#board"), out = $("#out"), readout = $("#readout");
  if (board && out) { runStage(); }

  function runStage() {
    var POSTINGS = {
      1: ["Kestrel Yard: Backend Engineer, Scheduling", "Apply, fit 92. Every requirement that matters is met by your record."],
      2: ["Kestrel Yard: Engineering Manager, Platform", "Not for you: a manager role."],
      3: ["Kestrel Yard: Software Engineering Intern", "Not for you: an internship."],
      4: ["Kestrel Yard: Backend Engineer", "Not for you: the job is in Berlin."],
      5: ["Kestrel Yard: Field Engineer", "Blocked: the posting says commission only."],
      6: ["Pinecrest Metering: Software Engineer, Evaluation Tooling", "Apply, fit 92. Flagged: it asks for 8+ years."],
      7: ["Pinecrest Metering: Account Executive", "Not for you: not an engineering job."],
      8: ["Pinecrest Metering: Solutions Engineer", "Not for you: a sales role."],
      9: ["Pinecrest Metering: Platform Engineer, Data Plane", "Skip, fit 30. Its core requirement is not in your record."],
      10: ["Saltmarsh Analytics: Software Engineer, Pipelines", "Consider, fit 83. It was 100 until the second reader checked."],
      11: ["Saltmarsh Analytics: Firmware Engineer, Survey Drones", "Not for you: firmware, outside your field."],
      12: ["Saltmarsh Analytics: Office Coordinator", "Not for you: not an engineering job."]
    };
    var gates = {};
    all(".gate", board).forEach(function (g) {
      var cells = all(".cells span", g);
      gates[g.getAttribute("data-gate")] = {
        el: g, cells: cells, tally: $(".tally", g),
        glyphs: cells.map(function (c) { return c.textContent; }),
        kinds: cells.map(function (c) { return c.className; })
      };
    });
    var order = ["stored", "rules", "readers", "verdict"];
    var restText = readout.textContent;
    var lines = out.innerHTML.split("\n");
    var timers = [], playing = false, auto = true;

    function say(n) {
      var p = POSTINGS[n];
      readout.innerHTML = "<b>" + n + "  " + p[0] + "</b><br>" + p[1];
    }
    function pick(n) {
      if (n) { board.setAttribute("data-col", n); } else { board.removeAttribute("data-col"); }
      order.forEach(function (k) {
        gates[k].cells.forEach(function (c, i) { c.classList.toggle("pick", i + 1 === n); });
      });
    }

    /* pointing at a column reads its posting */
    order.forEach(function (k) {
      gates[k].cells.forEach(function (c, i) {
        c.addEventListener("mouseenter", function () { if (!playing) { pick(i + 1); say(i + 1); } });
      });
    });
    board.addEventListener("mouseleave", function () { if (!playing) { pick(0); readout.textContent = restText; } });

    function blank() {
      order.forEach(function (k) {
        var g = gates[k];
        g.el.classList.remove("on"); g.tally.style.visibility = "hidden";
        g.cells.forEach(function (c) { c.className = ""; c.textContent = "·"; });
      });
      pick(0); readout.textContent = " "; out.innerHTML = "";
    }
    function light(k, i) {
      var g = gates[k], c = g.cells[i];
      c.textContent = g.glyphs[i]; c.className = g.kinds[i];
    }
    function sweep(k, gap) {
      var g = gates[k]; g.el.classList.add("on");
      g.cells.forEach(function (c, i) { timers.push(later(function () { light(k, i); }, i * gap)); });
      timers.push(later(function () { g.tally.style.visibility = ""; }, 12 * gap));
    }
    function finish() {
      timers.forEach(window.clearTimeout); timers = [];
      order.forEach(function (k) {
        var g = gates[k]; g.el.classList.add("on"); g.tally.style.visibility = "";
        g.cells.forEach(function (c, i) { light(k, i); });
      });
      out.innerHTML = lines.join("\n"); out.scrollTop = 0;
      pick(0); readout.textContent = restText; playing = false; auto = false;
    }

    function play() {
      timers.forEach(window.clearTimeout); timers = [];
      playing = true; blank();
      var at = 300, shown = [];
      function put(html, caret) {
        out.innerHTML = shown.concat(html === null ? [] : [html]).join("\n") + (caret ? '<span class="caret"></span>' : "");
        out.scrollTop = out.scrollHeight;
      }
      /* type the command */
      var typed = "python -m jobagent.cli run --recorded";
      var head = '<span class="p">&#36;</span> ';
      typed.split("").forEach(function (ch, i) {
        timers.push(later(function () { put(head + "<b>" + typed.slice(0, i + 1) + "</b>", true); }, at + i * 18));
      });
      at += typed.length * 18 + 250;
      timers.push(later(function () { shown.push(lines[0]); }, at - 300));
      /* print the output, and move the board with it */
      lines.slice(1).forEach(function (line) {
        var plain = line.replace(/<[^>]+>/g, "");
        var first = /^\s*(\d+)\s+(apply|consider|skip|blocked)\b/.exec(plain);
        var gap = 40, act = null;
        if (/^poll:/.test(plain)) { act = function () { sweep("stored", 30); }; gap = 450; }
        else if (/^\s+Quillfeather/.test(plain)) { act = function () { sweep("rules", 30); }; gap = 450; }
        else if (/^jobs:/.test(plain)) { act = function () { sweep("readers", 30); }; gap = 500; }
        else if (first) {
          var n = Number(first[1]);
          gap = n === 10 || n === 9 ? 900 : 220;
          act = function () {
            gates.verdict.el.classList.add("on");
            light("verdict", n - 1); pick(n); say(n);
          };
        }
        timers.push(later(function () { shown.push(line); put(null, true); if (act) { act(); } }, at));
        at += gap;
      });
      timers.push(later(function () {
        gates.verdict.tally.style.visibility = "";
        gates.verdict.cells.forEach(function (c, i) { light("verdict", i); });
        put(null, false); pick(0); readout.textContent = restText; playing = false;
      }, at + 500));
      timers.push(later(function () { out.scrollTo({ top: 0, behavior: "smooth" }); }, at + 1000));
    }

    var slot = $("#replay");
    if (slot) {
      var rb = document.createElement("button");
      rb.className = "btn"; rb.type = "button"; rb.textContent = "Replay";
      rb.addEventListener("click", play);
      var sb = document.createElement("button");
      sb.className = "btn"; sb.type = "button"; sb.textContent = "Skip"; sb.style.marginRight = "1.2rem";
      sb.addEventListener("click", finish);
      slot.appendChild(sb); slot.appendChild(rb);
    }
    if (!still) { seen(board, function () { if (auto) { play(); } }, 0.2); }
  }

  /* ---- figure: the fit falls from 100 to 83 ---- */
  var fit = $("#fit");
  if (fit && !still) {
    fit.textContent = "100";
    seen($("#fig-score"), function () {
      var v = 100;
      later(function tick() {
        v -= 1; fit.textContent = String(v);
        if (v > 83) { later(tick, 40 + (100 - v) * 6); }
      }, 1100);
    }, 0.6);
  }

  /* ---- figure: the sentence fails word by word, then passes ---- */
  var sentence = $("#fig-sentence");
  if (sentence && !still) {
    var strikes = all("s", sentence);
    strikes.forEach(function (s) { s.style.color = "inherit"; });
    var bars = document.createElement("style");
    bars.textContent = "#fig-sentence.wait s::after{transform:scaleX(0)}#fig-sentence s::after{transition:transform .35s ease}";
    document.head.appendChild(bars);
    sentence.classList.add("wait");
    all(".why li, .record, .pass, .pass + .mono", sentence).forEach(function (el) {
      el.style.opacity = "0"; el.style.transition = "opacity .5s ease";
    });
    seen(sentence, function () {
      var whys = all(".why li", sentence);
      strikes.forEach(function (s, i) {
        later(function () {
          s.style.color = "";
          if (i === 0) { sentence.classList.remove("wait"); }
          whys[i].style.opacity = "1";
        }, 700 + i * 650);
      });
      all(".record, .pass, .pass + .mono", sentence).forEach(function (el, i) {
        later(function () { el.style.opacity = "1"; }, 700 + strikes.length * 650 + 500 + i * 600);
      });
    }, 0.5);
  }

  /* ---- figure: a change waits for its owner ---- */
  var chain = $("#fig-chain");
  if (chain && !still) {
    var links = all(".chain li", chain);
    links.forEach(function (li) { li.classList.remove("on"); });
    seen(chain, function () {
      links.forEach(function (li, i) { later(function () { li.classList.add("on"); }, 500 + i * 480); });
    }, 0.5);
  }
})();
