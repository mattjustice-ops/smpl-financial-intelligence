/**
 * Validation Engine + Board validated stamp.
 *
 * Board (exec): one-line stamp → in-Board Validation view (same skins/topbar).
 * Validation Engine (owner): Ties, cash spine, Evidence Pack, Monthly Align, mapping.
 * Cite-to-calc: owner mode only (?owner=1, Validation view, or Ctrl+Shift+V).
 * Not SOC 2 certified.
 */
(function (global) {
  "use strict";

  var STRIP_ID = "smpl-trust-strip";
  var STAMP_ID = "smpl-validated-stamp";
  var DRAWER_ID = "smpl-cite-drawer";
  var FIDELITY_KEY = "smpl_last_evidence_pack";
  var FIDELITY_BY_PERIOD_KEY = "smpl_evidence_packs_by_period";
  var OWNER_KEY = "smpl_owner_mode";
  var PUB_KEY = "smpl_publication_rev";

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isValidationEnginePage() {
    if (global.SMPL_VALIDATION_ENGINE === true) return true;
    var path = (global.location && global.location.pathname) || "";
    return path.indexOf("/validation") >= 0;
  }

  function isOwnerMode() {
    if (global.SMPL_OWNER_MODE === true) return true;
    try {
      if (global.sessionStorage && global.sessionStorage.getItem(OWNER_KEY) === "1") return true;
    } catch (e) {
      /* ignore */
    }
    var q = (global.location && global.location.search) || "";
    return /[?&]owner=1(?:&|$)/.test(q);
  }

  function setOwnerMode(on) {
    global.SMPL_OWNER_MODE = !!on;
    try {
      if (on) global.sessionStorage.setItem(OWNER_KEY, "1");
      else global.sessionStorage.removeItem(OWNER_KEY);
    } catch (e) {
      /* ignore */
    }
  }

  function validationHref() {
    var period = closeMonth();
    return "/app/board?view=validation&period=" + encodeURIComponent(period);
  }

  function reportingHref() {
    return "/reporting-engine";
  }

  function publicationLabel() {
    var period = closeMonth() || "";
    var status = global.SMPL_VALIDATION_STATUS || {};
    var same = !status.as_of_period || status.as_of_period === period;
    var allow = same ? status.validation_allow || {} : {};
    var align = same ? status.monthly_align || {} : {};
    // Same flag the Close Engine checklist uses for Month Finalized.
    // A status loaded for another month must not mark this one Final.
    var final = same && !!(status.allowed || allow.allowed || align.allow);
    return period ? period + (final ? " Final" : " Prelim") : "";
  }

  function openValidationView() {
    // Prefer leaving the Board iframe for the top-chrome Validation Engine route.
    try {
      if (global.top && global.top !== global && global.top.location) {
        var period = closeMonth();
        global.top.location.href =
          "/app/board?view=validation&period=" + encodeURIComponent(period);
        return;
      }
    } catch (e) {
      /* cross-origin — fall through */
    }
    if (typeof global.show === "function" && document.getElementById("slideArea")) {
      global.show("validation", null);
      try {
        var u = new URL(global.location.href);
        u.searchParams.set("view", "validation");
        u.searchParams.set("period", closeMonth());
        global.history.replaceState({}, "", u.pathname + "?" + u.searchParams.toString() + u.hash);
      } catch (err) {
        /* ignore */
      }
      return;
    }
    global.location.href = validationHref();
  }

  function closeMonth() {
    return global.CLOSE_MONTH;
  }

  function apiBase() {
    return (global.SMPL_API_BASE || "/api/v1").replace(/\/$/, "");
  }

  function orgId() {
    return (
      global.SMPL_ORG_ID ||
      (global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.organization_id) ||
      null
    );
  }

  function getTieOut() {
    if (global.SMPLProvenance && typeof global.SMPLProvenance.getLastTieOut === "function") {
      return global.SMPLProvenance.getLastTieOut() || global.SMPL_LAST_TIEOUT || null;
    }
    return global.SMPL_LAST_TIEOUT || null;
  }

  function getCashContinuity() {
    var p = global.SMPL_OUTLOOK_PAYLOAD;
    return (p && p.CASH_CONTINUITY) || null;
  }

  function evidencePeriodKey(period) {
    return String(period || "").slice(0, 7);
  }

  function readEvidenceStore() {
    var store = {};
    try {
      var raw = localStorage.getItem(FIDELITY_BY_PERIOD_KEY);
      if (raw) store = JSON.parse(raw) || {};
      if (!store || typeof store !== "object") store = {};
    } catch (e) {
      store = {};
    }
    // One-time migrate of the legacy single-pack key into the by-period store.
    try {
      var legacy = global.SMPL_LAST_EVIDENCE_PACK || localStorage.getItem(FIDELITY_KEY);
      if (legacy) {
        var pack = typeof legacy === "string" ? JSON.parse(legacy) : legacy;
        var p = evidencePeriodKey(pack && pack.as_of_period);
        if (p && !store[p]) store[p] = pack;
      }
    } catch (e) {
      /* ignore */
    }
    return store;
  }

  function getEvidencePack() {
    var month = evidencePeriodKey(closeMonth());
    if (!month) return null;
    try {
      var mem = global.SMPL_LAST_EVIDENCE_PACK;
      if (mem && typeof mem === "object" && evidencePeriodKey(mem.as_of_period) === month) {
        return mem;
      }
      var store = readEvidenceStore();
      return store[month] || null;
    } catch (e) {
      return null;
    }
  }

  function saveEvidencePack(pack) {
    if (!pack || typeof pack !== "object") return;
    var period = evidencePeriodKey(pack.as_of_period || closeMonth());
    if (!period) return;
    var next = Object.assign({}, pack, { as_of_period: period });
    global.SMPL_LAST_EVIDENCE_PACK = next;
    try {
      var store = readEvidenceStore();
      store[period] = next;
      localStorage.setItem(FIDELITY_BY_PERIOD_KEY, JSON.stringify(store));
      // Legacy key mirrors the pack for the active close month only.
      if (period === evidencePeriodKey(closeMonth())) {
        localStorage.setItem(FIDELITY_KEY, JSON.stringify(next));
      }
    } catch (e) {
      /* quota */
    }
    refreshValidatedStamp();
  }

  function trustSummary() {
    var tie = getTieOut() || {};
    var cc = getCashContinuity() || {};
    var pack = getEvidencePack() || {};
    var allow = global.SMPL_VALIDATION_STATUS && global.SMPL_VALIDATION_STATUS.validation_allow;
    var failN = (tie.failures && tie.failures.length) || 0;
    var softN = (tie.soft && tie.soft.length) || 0;
    var cashFails = closeCashFailures(cc && cc.failures);
    var ccFails = cashFails.length;
    var fidelityIssues =
      (pack.narrative_issues || 0) +
      (pack.post_render_failures || 0) +
      (pack.anchor_failures || 0);
    var clearance = tieClearance(
      (tie.failures || []).map(parseFailString),
      cashFails,
      openMappingRows(),
    );
    var passed = failN === 0 && ccFails === 0;
    var status = passed ? (softN || fidelityIssues ? "warn" : "ok") : "fail";
    var allowed = !!(allow && allow.allowed);
    return {
      status: status,
      closeMonth: tie.closeMonth || cc.as_of || closeMonth(),
      failN: failN,
      softN: softN,
      ccFails: ccFails,
      checksRun: (tie.checksRun && tie.checksRun.length) || 0,
      fidelityIssues: fidelityIssues,
      freezeStatus: pack.freeze_status || (global.SMPL_FREEZE_STATUS || ""),
      passed: passed,
      allowed: allowed,
      allowedBy: allow && allow.allowed_by,
      allowedAt: allow && allow.allowed_at,
      youN: clearance.you.length,
      calcN: clearance.calc.length,
      mappingOpen: (global.SMPL_VALIDATION_STATUS && global.SMPL_VALIDATION_STATUS.mapping_material_open_count) || 0,
      readyForBoard: !!(
        global.SMPL_VALIDATION_STATUS &&
        global.SMPL_VALIDATION_STATUS.monthly_align &&
        global.SMPL_VALIDATION_STATUS.monthly_align.ready_for_board
      ),
    };
  }

  function statusColor(status) {
    if (status === "ok") return "var(--teal, #5fa878)";
    if (status === "warn") return "#c48a3a";
    return "var(--red, #b8705f)";
  }

  function statusLabel(s) {
    if (s.status === "ok") return "Ties pass";
    if (s.status === "warn") return "Ties pass · advisories";
    if (s.youN && s.calcN) return s.youN + " for you · " + s.calcN + " in the calculation";
    if (s.youN) return s.youN + " for you to clear";
    if (s.calcN) return "In the calculation";
    return s.failN + " open";
  }

  function ensureValidatedStamp() {
    if (isValidationEnginePage()) return null;
    var el = document.getElementById(STAMP_ID);
    if (el) return el;
    var top = document.querySelector(".topbar-right");
    if (!top) return null;
    // Remove legacy trust strip if present
    var legacy = document.getElementById(STRIP_ID);
    if (legacy && legacy.parentNode) legacy.parentNode.removeChild(legacy);
    el = document.createElement("a");
    el.id = STAMP_ID;
    el.className = "smpl-validated-stamp";
    el.href = reportingHref();
    el.setAttribute("aria-label", "Open Reporting Engine");
    el.addEventListener("click", function (ev) {
      ev.preventDefault();
      try {
        if (global.top && global.top.location) {
          global.top.location.href = reportingHref();
          return;
        }
      } catch (e) { /* stay in frame */ }
      global.location.href = reportingHref();
    });
    top.insertBefore(el, top.firstChild);
    return el;
  }

  function notePublication() {
    try {
      localStorage.setItem(PUB_KEY, (closeMonth() || "") + ":" + Date.now());
    } catch (e) {
      /* ignore */
    }
  }

  function paintPeriodBadge() {
    var published = publicationLabel();
    var badge = document.getElementById("periodBadge");
    if (badge && published) badge.textContent = published;
    return published;
  }

  function refreshValidatedStamp() {
    var published = paintPeriodBadge();
    if (isValidationEnginePage()) {
      var existing = document.getElementById(STAMP_ID);
      if (existing && existing.parentNode) existing.parentNode.removeChild(existing);
      return;
    }
    var el = ensureValidatedStamp();
    if (!el) return;
    var s = trustSummary();
    var ready = s.readyForBoard || s.allowed;
    var clr = ready ? statusColor("ok") : statusColor(s.status === "fail" ? "fail" : "warn");
    el.style.borderColor = clr;
    el.style.color = clr;
    el.href = reportingHref();
    if (ready) {
      el.innerHTML =
        '<span class="smpl-trust-dot" style="background:' +
        clr +
        '"></span><strong>' +
        esc(published) +
        "</strong>" +
        '<span class="smpl-trust-meta">' +
        (s.allowedBy ? "by " + esc(s.allowedBy) : "Reporting Engine") +
        "</span>";
    } else {
      el.innerHTML =
        '<span class="smpl-trust-dot" style="background:' +
        clr +
        '"></span><strong>' +
        esc(published) +
        '</strong><span class="smpl-trust-meta">Reporting Engine</span>';
    }
  }

  /** @deprecated Board Continuity tab removed — use Validation Engine. */
  function refreshTrustStrip() {
    refreshValidatedStamp();
  }

  function openContinuityTab() {
    openValidationView();
  }

  function parseFailString(f) {
    if (f && typeof f === "object") return f;
    var s = String(f || "");
    var m = s.match(
      /^\[([^\]]+)\]\s+(\S+)\s+(.+?):\s+expected=([-\d.]+)\s+actual=([-\d.]+)\s+diff=([-\d.]+)/,
    );
    if (m) {
      return {
        rule: m[1],
        period: m[2],
        metric: m[3],
        expected: Number(m[4]),
        actual: Number(m[5]),
        diff: Number(m[6]),
        message: s,
      };
    }
    return { rule: "?", period: "", metric: "", message: s };
  }

  function openMappingRows() {
    var status = global.SMPL_VALIDATION_STATUS || {};
    var queue = status.mapping_queue || [];
    return queue.filter(function (row) {
      return row && row.status === "open";
    });
  }

  function signedMoney(n) {
    if (n == null || n === "") return "—";
    var v = Number(n);
    if (!isFinite(v)) return "—";
    var body = "$" + Math.abs(Math.round(v)).toLocaleString();
    return v < 0 ? "−" + body : body;
  }

  function tieHoldSide(source, rule, metric) {
    if (source === "cash") return rule === "C3" || rule === "C4" || rule === "C5" ? "actual" : "expected";
    if (rule === "C3" || rule === "C4" || rule === "F1" || rule === "F2" || rule === "F3" || rule === "F4a" || rule === "F4b") {
      return "actual";
    }
    if (rule === "A5" && metric && metric.indexOf("SRC") === 0) return "actual";
    return "expected";
  }

  function tieItemGuide(source, rule, metric, openCount) {
    var calcHow =
      "This is in the calculation. The statements are built from the books. There is no amount on this step to edit.";
    var mapHow =
      "Map the open accounts. They are not on a statement line yet, so the calculated statements are missing them.";
    var viaMap = openCount > 0;
    function calc(title, holdLabel, otherLabel) {
      return { yours: false, go: null, title: title, holdLabel: holdLabel, otherLabel: otherLabel, how: calcHow };
    }
    function mapped(title, holdLabel, otherLabel) {
      if (viaMap) {
        return { yours: true, go: "mapping", title: title, holdLabel: holdLabel, otherLabel: otherLabel, how: mapHow };
      }
      return calc(title, holdLabel, otherLabel);
    }
    if (source === "cash" && rule === "C5") {
      return calc("The forecast does not open on this close's cash", "Last closed cash", "Forecast opening cash");
    }
    if (source === "cash" && rule === "C6") {
      return calc("A forecast month does not keep its own cash movement", "Opened on this close", "The forecast's own month");
    }
    if (source === "cash" && rule === "C7") {
      return calc("A forecast ARR month does not add up", "Beginning plus the movements", "Ending ARR on the forecast");
    }
    if (source === "cash" && rule === "C4") {
      return {
        yours: true,
        go: "both",
        title: "The cash bridge does not add up to ending cash",
        holdLabel: "Ending cash",
        otherLabel: "Bridge total",
        how:
          "Named GL cash lines must explain ending cash — do not plug Other operating. Complete the tied-out GL (AP rollforward for vendor cash; payroll/commission registers that reconcile to the GL) and map unbucketed accounts into payroll / commission / vendor / interest / tax. Then Build the statements on Table Update.",
      };
    }
    if (source === "cash") {
      var cashTitle = {
        C1: "Cash-flow ending cash and the balance sheet do not match",
        C2: "The cash-flow total does not match the balance-sheet movement",
        C3: "The cash bridge ending cash does not match the statement",
      };
      return calc(cashTitle[rule] || "The cash calculation does not foot", "Cash-flow statement", "The other cash total");
    }
    if (rule === "A1" || rule === "A2" || rule === "A3") {
      return {
        yours: true,
        go: "import",
        title: "The ARR waterfall does not add up",
        holdLabel: "Beginning plus the movements",
        otherLabel: "Ending ARR on the file",
        how: "Replace the billing waterfall on Import. Ending ARR has to equal beginning ARR plus the movements.",
      };
    }
    if (rule === "A4" || rule === "A5") {
      return {
        yours: true,
        go: "import",
        title: "The billing waterfall and the imported ARR do not match",
        holdLabel: "ARR waterfall",
        otherLabel: "Imported ARR",
        how: "Replace the billing import. The close uses one waterfall, and the imported ARR has to match it.",
      };
    }
    if (rule === "A7") {
      return calc("Deferred revenue does not carry into the next month", "Last month's ending", "This month's beginning");
    }
    if (rule === "A8" || rule === "A9") {
      return {
        yours: true,
        go: "import",
        title:
          rule === "A8"
            ? "The deferred revenue schedule does not add up"
            : "The deferred revenue schedule does not match the balance sheet",
        holdLabel: rule === "A8" ? "Beginning plus billings less revenue" : "Balance sheet",
        otherLabel: "Schedule ending",
        how: "Check the billing schedule on Import: one row per invoice, at the amount billed on the GL, and no cash collected. Then Build the statements.",
      };
    }
    if (rule === "A6" || rule === "B3a" || rule === "B3b" || rule === "C4" || (rule && rule.charAt(0) === "F")) {
      return calc("The forecast does not match this close", "This close", "Forecast");
    }
    if (rule === "B1") return mapped("Cash does not carry into the next month", "Ending cash", "Next month's beginning cash");
    if (rule === "B5") {
      return mapped(
        "Operating cash does not equal the lines on the cash-flow statement",
        "Sum of the operating lines",
        "Operating cash on the statement",
      );
    }
    if (rule === "C1") return mapped("Gross profit does not equal revenue minus cost", "Revenue minus cost", "Gross profit");
    if (rule === "C2") {
      return mapped(
        "EBITDA does not equal gross profit minus operating expenses",
        "Gross profit minus operating expenses",
        "EBITDA",
      );
    }
    if (rule === "C3") {
      return {
        yours: true,
        go: viaMap ? "both" : "import",
        title: "An imported amount does not match the calculated statement",
        holdLabel: "Statement",
        otherLabel: "Imported file",
        how: viaMap
          ? "The statement is calculated from the books. Map the open accounts, or replace the import that brought the other amount."
          : "The statement is calculated from the books. Replace the import that brought the other amount.",
      };
    }
    if (rule === "D1") {
      return {
        yours: true,
        go: "import",
        title: "The headcount file is not consistent",
        holdLabel: "Department columns",
        otherLabel: "The same file",
        how: "Replace the workforce import. Each department column has to cover the same months.",
      };
    }
    return mapped("A figure does not match the calculated statement", "Calculated statement", "The other figure");
  }

  function closeCashFailures(fails) {
    return (fails || []).filter(function (row) {
      return String((row && row.scenario) || "") !== "Budget";
    });
  }

  function tieClearance(clientFails, cashFails, openRows) {
    var openCount = (openRows || []).length;
    var groups = {};
    function add(source, row) {
      var rule = row.rule || row.code || "?";
      var metric = row.metric || row.label || "";
      var guide = tieItemGuide(source, rule, metric, openCount);
      if (source === "cash" && rule === "C5" && row.right == null) {
        guide = {
          yours: false,
          go: null,
          title: "This close has no cash yet",
          holdLabel: "Last closed cash",
          otherLabel: "Forecast opening cash",
          how: "The close month has no cash in the general ledger. A missing balance is not zero, so it is not compared with the forecast opening.",
        };
      }
      var key = (guide.yours ? "you:" : "calc:") + guide.title;
      if (!groups[key]) {
        groups[key] = {
          yours: guide.yours,
          go: guide.go,
          title: guide.title,
          how: guide.how,
          holdLabel: guide.holdLabel,
          otherLabel: guide.otherLabel,
          rows: [],
        };
      }
      var side = tieHoldSide(source, rule, metric);
      var first = row.expected;
      var second = row.actual;
      if (source === "cash") {
        first = row.left;
        second = row.right;
      }
      groups[key].rows.push({
        when: [row.scenario, row.period].filter(Boolean).join(" "),
        hold: side === "actual" ? second : first,
        other: side === "actual" ? first : second,
      });
    }
    (clientFails || []).forEach(function (row) {
      add("client", row);
    });
    closeCashFailures(cashFails).forEach(function (row) {
      add("cash", row);
    });
    var you = [];
    var calc = [];
    Object.keys(groups).forEach(function (key) {
      (groups[key].yours ? you : calc).push(groups[key]);
    });
    return { you: you, calc: calc };
  }

  function cashChipRows(cc) {
    var fails = (cc && cc.failures) || [];
    var byCode = {};
    fails.forEach(function (f) {
      var code = f.code || f.rule || "?";
      byCode[code] = (byCode[code] || 0) + 1;
    });
    return [
      { code: "C1", label: "CFS ↔ BS cash" },
      { code: "C2", label: "CFS ↔ IS+BS spine" },
      { code: "C3", label: "Bridge ↔ CFS" },
      { code: "C4", label: "Bridge foots" },
      { code: "C5", label: "Forecast opens on close" },
    ].map(function (c) {
      var n = byCode[c.code] || 0;
      return { code: c.code, label: c.label, ok: n === 0, count: n };
    });
  }

  function row(label, value) {
    return (
      '<div class="smpl-cont-row"><span>' +
      esc(label) +
      "</span><strong>" +
      esc(value) +
      "</strong></div>"
    );
  }

  function renderTiesPanel(area) {
    if (!area) return;
    if (global.SMPLProvenance && typeof global.SMPLProvenance.runTieOut === "function") {
      try {
        global.SMPLProvenance.runTieOut();
      } catch (e) {
        /* non-fatal */
      }
    }
    var s = trustSummary();
    var tie = getTieOut() || {};
    var cc = getCashContinuity() || {};
    var fails = (tie.failures || []).map(parseFailString);
    var clearance = tieClearance(fails, closeCashFailures(cc && cc.failures), openMappingRows());
    var openRows = openMappingRows();

    function tieCards(groups) {
      return groups
        .map(function (g) {
          var lines = g.rows
            .slice(0, 8)
            .map(function (r) {
              return (
                "<div style='margin-top:6px'>" +
                esc(r.when || "") +
                " · " +
                esc(g.holdLabel) +
                " <code>" +
                esc(signedMoney(r.hold)) +
                "</code> · " +
                esc(g.otherLabel) +
                " <code>" +
                esc(signedMoney(r.other)) +
                "</code>" +
                (r.hold != null && r.other != null && isFinite(Number(r.hold)) && isFinite(Number(r.other))
                  ? " · Difference " + esc(signedMoney(Number(r.hold) - Number(r.other)))
                  : "") +
                "</div>"
              );
            })
            .join("");
          var more = g.rows.length > 8 ? "<div style='margin-top:6px'>" + (g.rows.length - 8) + " more months</div>" : "";
          var accts =
            g.go === "mapping" || g.go === "both"
              ? "<div style='margin-top:8px'>" +
                openRows
                  .map(function (q) {
                    return esc((q.account_number || q.account_id || "") + " " + (q.name || "") + " · " + signedMoney(q.amount));
                  })
                  .join("<br>") +
                "</div>"
              : "";
          var buttons = [];
          if (g.go === "mapping" || g.go === "both") buttons.push({ go: "mapping", label: "Map the accounts" });
          if (g.go === "import" || g.go === "both") buttons.push({ go: "import", label: "Replace the import" });
          var btn = buttons.length
            ? "<div style='margin-top:10px;display:flex;gap:8px;flex-wrap:wrap'>" +
              buttons
                .map(function (b) {
                  return (
                    '<button type="button" class="ai-global-btn" data-go="' +
                    esc(b.go) +
                    '" data-how="' +
                    esc(g.how) +
                    '">' +
                    esc(b.label) +
                    "</button>"
                  );
                })
                .join("") +
              "</div>"
            : "";
          return (
            '<div class="card" style="margin-top:14px"><div class="card-title">' +
            esc(g.title) +
            "</div><div class='slide-sub' style='margin-top:0'>" +
            esc(g.how) +
            "</div>" +
            lines +
            more +
            accts +
            btn +
            "</div>"
          );
        })
        .join("");
    }

    var residual = cc && cc.bridge_residual;
    var residualHtml = "";
    if (residual && residual.how_to_clear && residual.how_to_clear.length) {
      var miss = (residual.missing_cash_true || [])
        .map(function (m) {
          return "<code>" + esc(m) + "</code>";
        })
        .join(", ");
      var unb = (residual.unbucketed_gl || [])
        .slice(0, 12)
        .map(function (r) {
          return (
            esc((r.account_number || "") + " " + (r.account_name || "")) +
            " · " +
            esc(signedMoney(r.amount)) +
            (r.suggested_line ? " → " + esc(r.suggested_line) : "")
          );
        })
        .join("<br>");
      residualHtml =
        '<div class="card" style="margin-top:14px"><div class="card-title">How to clear the cash bridge</div>' +
        '<div class="slide-sub" style="margin-top:0">Residual <code>' +
        esc(signedMoney(residual.residual)) +
        "</code> — named lines only; do not plug Other operating.</div>" +
        (residual.how_to_clear || [])
          .map(function (line) {
            return "<div style='margin-top:6px'>" + esc(line) + "</div>";
          })
          .join("") +
        (miss ? "<div style='margin-top:8px'>Missing cash-true files: " + miss + "</div>" : "") +
        (unb ? "<div style='margin-top:8px'><strong>Unbucketed GL</strong><br>" + unb + "</div>" : "") +
        "</div>";
    }

    var youHtml = clearance.you.length
      ? tieCards(clearance.you) + residualHtml
      : residualHtml ||
        '<div class="smpl-cont-ok" style="margin-top:14px">Nothing for you to change on this close.</div>';
    var calcHtml = clearance.calc.length
      ? '<div class="slide-sub" style="margin-top:16px">In the calculation. Allow waits. Mapping and Import do not clear these.</div>' +
        tieCards(clearance.calc)
      : "";
    var cashOk = closeCashFailures(cc && cc.failures).length === 0;

    area.innerHTML =
      '<div class="card-title" style="margin-bottom:12px">Tie-out</div>' +
      '<div class="slide-sub" style="margin-top:0">' +
      (clearance.you.length
        ? "The statement is the number that has to hold. Each item below names the step that changes the other number."
        : clearance.calc.length
          ? "The statement is calculated from the books. Nothing on this step edits it."
          : "The calculated statements tie.") +
      "</div>" +
      '<div class="smpl-cont-banner" style="border-color:' +
      statusColor(s.status) +
      '"><div style="font-weight:600;color:' +
      statusColor(s.status) +
      '">' +
      esc(statusLabel(s)) +
      " · " +
      esc(s.closeMonth) +
      "</div>" +
      '<div style="font-size:11px;color:var(--text3);margin-top:4px">' +
      (cashOk ? "Cash spine ties." : "Cash is in the items below.") +
      "</div></div>" +
      '<div class="card-title" style="margin-top:14px">What you clear</div>' +
      youHtml +
      calcHtml;
  }

  function money(n) {
    var v = Number(n) || 0;
    return "$" + Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 });
  }

  function veState(area) {
    if (!area._veState) area._veState = { panel: "import", status: null, books: null };
    return area._veState;
  }

  function commentaryOpenCount() {
    var payload = global.SMPL_OUTLOOK_PAYLOAD;
    var book = payload && payload.COMMENTARY;
    var loaded = !!(book && book.comparisons && book.comparisons.length);
    if (!loaded || typeof global.boardStatementReviewOpenCount !== "function") return null;
    return global.boardStatementReviewOpenCount();
  }

  /** The forecast and budget picked in the header. A rebuild on this screen keeps them. */
  function pickedPlans() {
    var plans = global.SMPLOutlook && typeof global.SMPLOutlook.planParams === "function" ? global.SMPLOutlook.planParams() : {};
    return Object.keys(plans)
      .map(function (key) { return "&" + key + "=" + encodeURIComponent(plans[key]); })
      .join("");
  }

  function refreshCalculatedOutlook(opts) {
    var oid = orgId();
    if (!oid || !global.SMPLOutlook || typeof global.SMPLOutlook.applyOutlook !== "function") return Promise.resolve(null);
    var compile = opts && opts.compile ? "&compile=true" : "";
    var asOf = opts && opts.asOfPeriod ? String(opts.asOfPeriod) : "";
    var asOfQ = /^\d{4}-\d{2}$/.test(asOf) ? "&as_of_period=" + encodeURIComponent(asOf) : "";
    return fetch(apiBase() + "/reporting/outlook?organization_id=" + encodeURIComponent(oid) + compile + asOfQ + pickedPlans(), {
      credentials: "include",
      cache: "no-store",
    })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data) return null;
        var hooks = {};
        if (global.SMPL_DEMO_TS_DATA) hooks.TS_DATA = global.SMPL_DEMO_TS_DATA;
        global.SMPLOutlook.applyOutlook(data, hooks);
        if (global.SMPLBoardLive && typeof global.SMPLBoardLive.syncBoardFromOutlook === "function") {
          global.SMPLBoardLive.syncBoardFromOutlook(data);
        }
        return data;
      })
      .catch(function () { return null; });
  }

  function loadCloseBooks(area) {
    var oid = orgId();
    if (!oid || !area) return Promise.resolve(null);
    return fetch("/api/workspace/summary?organization_id=" + encodeURIComponent(oid), {
      credentials: "include",
      cache: "no-store",
    })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        var st = veState(area);
        st.books = data || null;
        if (st.panel === "import") paintValidationPanel(area);
        return data;
      })
      .catch(function () { return null; });
  }

  var IMPORT_DOMAINS = [
    { id: "erp_gl", label: "ERP / General ledger", description: "Actual GL, income statement, balance sheet, cash flow", entity_types: ["gl_actuals", "forecast_gl_detail", "forecast_income_statement", "forecast_balance_sheet", "forecast_cash_flow_statement"], typical_systems: ["Campfire", "Rillet", "NetSuite", "QuickBooks", "Xero", "Sage"] },
    { id: "crm", label: "CRM / Pipeline", description: "Opportunities, closed-won, bookings", entity_types: ["opportunities", "forecast_opportunities", "forecast_bookings_summary", "forecast_marketing_pipeline"], typical_systems: ["Salesforce", "HubSpot"] },
    { id: "billing_arr", label: "Billing / ARR", description: "MRR waterfall, subscriptions, invoices, deferred revenue", entity_types: ["mrr_waterfall", "forecast_mrr_waterfall", "subscriptions", "invoices", "payments", "forecast_deferred_revenue_waterfall", "forecast_revenue_schedule", "customers"], typical_systems: ["Campfire", "Rillet", "Tabs", "Stripe", "Chargebee", "Maxio", "Salesforce CPQ"] },
    { id: "cash", label: "Cash / Treasury", description: "Collections and cash-true bridge inputs (vendor payments, payroll, commission payouts)", entity_types: ["forecast_cash_collections", "forecast_working_capital_metrics"], typical_systems: ["Treasury system", "Bank CSV via API", "AP payments", "Payroll"] },
    { id: "workforce", label: "Workforce / HRIS", description: "Headcount plan and workforce feeds", entity_types: ["headcount_plan", "forecast_headcount_plan", "workforce_employees", "workforce_open_requisitions", "workforce_hiring_ramp_assumptions", "workforce_compensation_bands", "workforce_department_allocation_rules"], typical_systems: ["BambooHR", "Workday", "ADP"] },
  ];

  function importDomains(books) {
    var live = books && books.load_domains && books.load_domains.domains;
    if (live && live.length) return live;
    return IMPORT_DOMAINS.map(function (d) {
      return {
        id: d.id, label: d.label, description: d.description, entity_types: d.entity_types, typical_systems: d.typical_systems,
        status: "not_loaded", rows_imported: 0, rows_rejected: 0, source_system: null,
      };
    });
  }

  var SYSTEM_DATASETS = {
    Campfire: ["General ledger", "Customers", "Invoices", "Subscriptions", "Payments"],
    Rillet: ["General ledger", "Customers", "Invoices", "Subscriptions", "Payments"],
    Tabs: ["Customers", "Contract items", "Invoices", "Payments", "Revenue by item"],
    NetSuite: ["General ledger", "Invoices", "Customers", "Vendors", "Bills", "Fixed assets"],
    QuickBooks: ["General ledger", "Invoices", "Customers", "Vendors", "Bills"],
    Xero: ["General ledger", "Invoices", "Customers", "Vendors", "Bills"],
    Sage: ["General ledger", "Invoices", "Vendors", "Bills"],
    Salesforce: ["Opportunities"],
    HubSpot: ["Opportunities"],
    Stripe: ["Invoices", "Customers", "Subscriptions", "Payments"],
    Chargebee: ["Invoices", "Customers", "Subscriptions", "Payments"],
    Maxio: ["Invoices", "Customers", "Subscriptions", "Payments"],
    "Salesforce CPQ": ["Contracts", "Subscriptions"],
    "Treasury system": ["Bank transactions"],
    "Bank CSV via API": ["Bank transactions"],
    BambooHR: ["Employees", "Open requisitions"],
    Workday: ["Employees", "Open requisitions"],
    ADP: ["Employees"],
  };

  function importSystems(domains) {
    var seen = {};
    var systems = [];
    (domains || []).forEach(function (domain) {
      (domain.typical_systems || []).forEach(function (name) {
        if (!name || seen[name]) return;
        seen[name] = true;
        systems.push(name);
      });
    });
    return systems;
  }

  function datasetOptionHtml(system, selected) {
    var list = SYSTEM_DATASETS[system] || [];
    if (!system) return '<option value="">Choose a dataset</option>';
    if (!list.length) return '<option value="">No datasets mapped</option>';
    return ['<option value="">Choose a dataset</option>'].concat(list.map(function (name) {
      return '<option value="' + esc(name) + '"' + (name === selected ? " selected" : "") + ">" + esc(name) + "</option>";
    })).join("");
  }

  function importStatusLabel(status) {
    if (status === "loaded") return "Loaded";
    if (status === "partial") return "Partial — row errors";
    if (status === "failed") return "Failed";
    if (status === "in_progress") return "In progress";
    if (!status || status === "not_loaded") return "Not loaded";
    return String(status);
  }

  function importStatusClass(status) {
    if (status === "loaded") return "ve-ok";
    if (status === "failed") return "ve-bad";
    if (status === "not_loaded") return "ve-check-meta";
    return "ve-warn";
  }

  var DATASET_DOMAIN = {
    "General ledger": "erp_gl",
    Vendors: "erp_gl",
    Bills: "erp_gl",
    "Fixed assets": "erp_gl",
    Invoices: "billing_arr",
    Customers: "billing_arr",
    Subscriptions: "billing_arr",
    "Contract items": "billing_arr",
    "Revenue by item": "billing_arr",
    Payments: "billing_arr",
    Contracts: "billing_arr",
    Opportunities: "crm",
    "Bank transactions": "cash",
    Employees: "workforce",
    "Open requisitions": "workforce",
  };

  var CALCULATED_LINES = {
    erp_gl: [
      { name: "Income statement", note: "Built from the journals. A statement file from the system is the tie-out." },
      { name: "Balance sheet", note: "Built from the journals." },
      { name: "Cash flow", note: "Built from the journals." },
    ],
    crm: [
      { name: "Bookings", note: "Closed-won opportunities, using the company's event labels." },
      {
        name: "Pipeline waterfall",
        note: "Prior ending plus created, minus won, lost, and slipped — from opportunities (forecast for lost/slipped).",
      },
    ],
    billing_arr: [
      { name: "ARR waterfall", note: "Compiled from customer ARR movements, or from opportunity events." },
      {
        name: "Customer ARR history",
        note: "Logo-level movements for commentary. Uses the customer's upload when present; otherwise compiled from opportunities and subscriptions.",
      },
      {
        name: "Close flux events",
        note: "Vendor and department activity for OpEx and CoR commentary. Uses the customer's upload when present; otherwise compiled from GL detail.",
      },
      {
        name: "Close insight packs",
        note: "Facts for commentary: behavior mix, ARR vs revenue, billings/cash, forecast miss, GTM, retention.",
      },
      { name: "Deferred revenue waterfall", note: "Prior deferred revenue, plus billings, minus revenue recognized." },
    ],
    cash: [
      { name: "Cash collections", note: "Invoices whose collection month is this close." },
      { name: "Operating cash bridge", note: "Collections and the ledger's cash costs, ending on statement cash." },
      { name: "Working capital", note: "Fills in after the imports." },
    ],
  };

  function closeMonthLabel(books) {
    var fromBooks = books && books.load_domains && books.load_domains.as_of_period;
    if (fromBooks) return String(fromBooks);
    if (global.CLOSE_MONTH) return String(global.CLOSE_MONTH);
    return "";
  }

  function selectedPeriod(st, books) {
    var chosen = st && st.importPeriod;
    if (chosen && /^\d{4}-\d{2}$/.test(chosen)) return chosen;
    return closeMonthLabel(books) || (global.CLOSE_MONTH ? String(global.CLOSE_MONTH) : "");
  }

  function loadDisplayName(system, dataset, month) {
    return system + " · " + dataset + (month ? " · " + month : "");
  }

  function rememberSessionLoad(st, system, dataset, month) {
    var name = loadDisplayName(system, dataset, month);
    st.sessionLoads = (st.sessionLoads || []).filter(function (row) { return row.name !== name; });
    st.sessionLoads.push({
      name: name,
      system: system,
      dataset: dataset,
      domainId: DATASET_DOMAIN[dataset] || "",
      month: month,
      applied: 0,
      rejected: 0,
      result: "Ready to load",
    });
    return name;
  }

  function domainForLoad(dataset) {
    if (DATASET_DOMAIN[dataset]) return DATASET_DOMAIN[dataset];
    var name = String(dataset || "").toLowerCase();
    if (name.indexOf("gl") >= 0 || name.indexOf("ledger") >= 0) return "erp_gl";
    if (name.indexOf("opportunit") >= 0 || name.indexOf("pipeline") >= 0 || name.indexOf("booking") >= 0) return "crm";
    if (name.indexOf("headcount") >= 0 || name.indexOf("employee") >= 0 || name.indexOf("requisit") >= 0 || name.indexOf("workforce") >= 0) return "workforce";
    if (name.indexOf("cash") >= 0 || name.indexOf("collection") >= 0) return "cash";
    if (name.indexOf("mrr") >= 0 || name.indexOf("invoice") >= 0 || name.indexOf("subscription") >= 0 || name.indexOf("payment") >= 0 || name.indexOf("customer") >= 0) return "billing_arr";
    return "erp_gl";
  }

  function withDomain(row) {
    return {
      name: row.name,
      system: row.system,
      dataset: row.dataset,
      month: row.month,
      applied: row.applied || 0,
      rejected: row.rejected || 0,
      result: row.result || "Loaded",
      domainId: row.domainId || domainForLoad(row.dataset),
    };
  }

  function loadsForMonth(st, month) {
    var byName = {};
    (st && st.sessionLoads || []).forEach(function (row) {
      if (month && row.month !== month) return;
      byName[row.name] = withDomain(row);
    });
    (st && st.periodLoads || []).forEach(function (row) {
      if (month && row.month !== month) return;
      byName[row.name] = withDomain(row);
    });
    return Object.keys(byName).map(function (key) { return byName[key]; });
  }

  function rollCloseMonth(area, month) {
    var st = veState(area);
    var oid = orgId();
    if (!oid) {
      st.importNote = { ok: false, text: "No organization is loaded." };
      paintValidationPanel(area);
      return;
    }
    if (String(global.CLOSE_MONTH || "") === month) {
      paintValidationPanel(area);
      return;
    }
    st.importBusy = true;
    st.importNote = { ok: "wait", text: "Rolling the close to " + month + "…" };
    paintValidationPanel(area);
    fetch(apiBase() + "/close-workflow/period?organization_id=" + encodeURIComponent(oid), {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ as_of_period: month }),
    })
      .then(function (res) {
        return res.json().then(function (payload) { return { ok: res.ok, payload: payload }; });
      })
      .then(function (result) {
        if (!result.ok) {
          st.importBusy = false;
          var detail = result.payload && result.payload.detail;
          st.importNote = { ok: false, text: typeof detail === "string" && detail ? detail : "The close month could not be changed." };
          paintValidationPanel(area);
          return;
        }
        global.CLOSE_MONTH = month;
        global.SMPL_CLOSE_MONTH = month;
        return fetch(apiBase() + "/reporting/outlook?organization_id=" + encodeURIComponent(oid) + pickedPlans(), {
          credentials: "include",
          cache: "no-store",
        }).then(function (res) {
          return res.json().then(function (data) { return { ok: res.ok, data: data }; });
        }).then(function (books) {
          st.importBusy = false;
          var hooks = {};
          if (global.SMPL_DEMO_TS_DATA) hooks.TS_DATA = global.SMPL_DEMO_TS_DATA;
          var applied = books.ok && global.SMPLOutlook && global.SMPLOutlook.applyOutlook(books.data, hooks);
          if (!applied) {
            st.importNote = { ok: false, text: "The close is " + month + ", and the books for that month did not load." };
            paintValidationPanel(area);
            return;
          }
          if (global.SMPLBoardLive && typeof global.SMPLBoardLive.syncBoardFromOutlook === "function") {
            global.SMPLBoardLive.syncBoardFromOutlook(books.data);
          }
          var statusDone = global.SMPLContinuity && typeof global.SMPLContinuity.fetchValidationStatus === "function"
            ? global.SMPLContinuity.fetchValidationStatus()
            : Promise.resolve(null);
          return Promise.resolve(statusDone).then(function () {
            st.importNote = { ok: true, text: "The close is " + month + "." };
            st.loadsKey = "";
            return loadCloseBooks(area);
          });
        });
      })
      .catch(function (err) {
        st.importBusy = false;
        st.importNote = { ok: false, text: String((err && err.message) || err) };
        paintValidationPanel(area);
      });
  }

  function refreshPeriodLoads(area) {
    var st = veState(area);
    var oid = orgId();
    var month = selectedPeriod(st, st.books);
    var key = (oid || "") + "|" + month;
    if (!oid || !/^\d{4}-\d{2}$/.test(month)) return;
    if (st.loadsKey === key) return;
    st.loadsKey = key;
    fetch("/api/ingest/loads?organization_id=" + encodeURIComponent(oid) + "&as_of_period=" + encodeURIComponent(month), {
      credentials: "include",
      cache: "no-store",
    })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (payload) {
        if (st.loadsKey !== key) return;
        st.periodLoads = (payload && payload.loads) || [];
        var watch = st.importWatch;
        if (watch && watch.month === month) {
          var stillWatching = [];
          watch.names.forEach(function (name) {
            if (!fileWasSaved(savedLoadForFile(st.periodLoads, name))) stillWatching.push(name);
          });
          if (!stillWatching.length) {
            st.importWatch = null;
            st.importNote = { ok: true, text: "Loaded " + watch.total + " CSVs for " + month + "." };
          }
        }
        if (st.panel === "import") paintValidationPanel(area);
      })
      .catch(function () {
        if (st.loadsKey === key) st.loadsKey = "";
      });
  }

  function loadBtn(action, name, label, system, dataset, month) {
    return '<button type="button" class="ai-global-btn" style="padding:3px 8px;font-size:11px" data-load-action="' +
      esc(action) + '" data-load-name="' + esc(name) + '" data-load-system="' + esc(system || "") +
      '" data-load-dataset="' + esc(dataset || "") + '" data-load-month="' + esc(month || "") + '">' + esc(label) + "</button>";
  }

  function renderDomainDetail(domain, loads, month) {
    var mine = (loads || []).filter(function (row) {
      return row.domainId === domain.id && (!month || row.month === month);
    });
    var importRows = mine.map(function (row) {
      var resultClass = row.rejected ? "partial" : (row.result === "Ready to load" ? "in_progress" : "loaded");
      return "<tr><td>" + esc(row.name) + "</td><td>Direct import</td><td>" + esc(String(row.applied)) +
        "</td><td>" + esc(String(row.rejected)) + "</td><td class=\"" + importStatusClass(resultClass) + "\">" +
        esc(row.result || "Loaded") + "</td><td>" + loadBtn("replace-name", row.name, "Replace", row.system, row.dataset, row.month) + " " +
        loadBtn("remove-name", row.name, "Remove", row.system, row.dataset, row.month) + "</td></tr>";
    }).join("");
    if (!importRows) {
      importRows = '<tr><td colspan="6" class="ve-check-meta">No direct import for ' + esc(month || "this period") + '. Replace and Remove sit on the name once a dataset is loaded. A rejected row stays on that name.</td></tr>';
    }
    return '<div class="ve-load-section"><div class="ve-load-section-title">' + esc(domain.label) + "</div>" +
      '<div class="ve-check-meta">Direct imports. Each name has its own applied, rejected, and result.</div>' +
      '<table class="ve-map ve-map-loads"><colgroup>' +
      '<col class="ve-load-name"><col class="ve-load-kind"><col class="ve-load-num"><col class="ve-load-num">' +
      '<col class="ve-load-result"><col class="ve-load-actions"></colgroup>' +
      "<thead><tr><th>Name</th><th>Kind</th><th>Applied</th><th>Rejected</th><th>Result</th><th></th></tr></thead><tbody>" +
      importRows + "</tbody></table></div>";
  }

  function renderReplaceSystemButtons(loads, month) {
    var systems = [];
    var seen = {};
    (loads || []).forEach(function (row) {
      if (!row.system || seen[row.system]) return;
      if (month && row.month && row.month !== month) return;
      seen[row.system] = true;
      systems.push(row.system);
    });
    if (!systems.length) return "";
    return systems.map(function (system) {
      var label = "Replace " + system + (month ? " for " + month : " for this month");
      return '<div style="margin-top:12px">' + loadBtn("replace-system", system, label, system) +
        '<div class="ve-check-meta" style="margin-top:4px">Deletes every ' + esc(system) + " name this pull wrote, then loads again. Replacing one name leaves the others.</div></div>";
    }).join("");
  }

  function calculatedNum(v) {
    if (v == null || v === "") return null;
    var n = Number(v);
    return Number.isNaN(n) ? null : n;
  }

  function calculatedNear(a, b) {
    return a != null && b != null && Math.abs(a - b) < 1;
  }

  function calculatedActual() {
    var ts = global.SMPLOutlook && global.SMPLOutlook.getOutlookTsData && global.SMPLOutlook.getOutlookTsData();
    if (!ts) ts = global.SMPL_TS_DATA;
    return ts && ts.Actual;
  }

  function calculatedStatus(result, cls) {
    return { result: result, cls: cls || "ve-check-meta" };
  }

  function calculatedTie(checks) {
    var ran = false;
    for (var i = 0; i < checks.length; i++) {
      var pair = checks[i];
      if (pair[0] == null || pair[1] == null) continue;
      ran = true;
      if (!calculatedNear(pair[0], pair[1])) return calculatedStatus("Does not tie", "ve-bad");
    }
    return ran ? calculatedStatus("Ties", "ve-ok") : null;
  }

  function calculatedLineStatus(line, month) {
    var actual = calculatedActual();
    var isRow = actual && actual.is && actual.is[month];
    var bs = actual && actual.bs && actual.bs[month];
    var cfs = actual && actual.cfs && actual.cfs[month];
    var bridge = global.SMPL_CASH_BRIDGE && global.SMPL_CASH_BRIDGE.Actual && global.SMPL_CASH_BRIDGE.Actual[month];
    if (line.name === "Income statement") {
      if (!isRow || (isRow.revenue == null && isRow.net_income == null)) return calculatedStatus("No journals for this month");
      var tied = calculatedTie([
        [calculatedNum(isRow.revenue) != null && calculatedNum(isRow.cogs) != null ? calculatedNum(isRow.revenue) - calculatedNum(isRow.cogs) : null, calculatedNum(isRow.gross_profit)],
        [calculatedNum(isRow.gross_profit) != null && calculatedNum(isRow.sm) != null && calculatedNum(isRow.rd) != null && calculatedNum(isRow.ga) != null ? calculatedNum(isRow.gross_profit) - calculatedNum(isRow.sm) - calculatedNum(isRow.rd) - calculatedNum(isRow.ga) : null, calculatedNum(isRow.ebitda)],
      ]);
      return tied || calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Balance sheet") {
      if (!bs || bs.cash == null) return calculatedStatus("No journals for this month");
      var assets = calculatedNum(bs.total_assets);
      var le = calculatedNum(bs.total_le);
      if (le == null && calculatedNum(bs.total_liabilities) != null && calculatedNum(bs.equity) != null) le = calculatedNum(bs.total_liabilities) + calculatedNum(bs.equity);
      var bsTie = calculatedTie([[assets, le]]);
      return bsTie || calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Cash flow") {
      if (!cfs || (cfs.ending_cash == null && cfs.end_cash == null)) return calculatedStatus("No journals for this month");
      var begin = calculatedNum(cfs.beginning_cash != null ? cfs.beginning_cash : cfs.beg_cash);
      var net = calculatedNum(cfs.net_change);
      var end = calculatedNum(cfs.ending_cash != null ? cfs.ending_cash : cfs.end_cash);
      var cfTie = calculatedTie([
        [begin != null && net != null ? begin + net : null, end],
        [end, bs ? calculatedNum(bs.cash) : null],
      ]);
      return cfTie || calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Bookings") {
      var booked = global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.BOOKINGS;
      var bookedAmount = booked ? booked[month] : null;
      if (bookedAmount == null || bookedAmount === "") return calculatedStatus("No bookings for this month");
      return calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Pipeline waterfall") {
      var sd = global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.SD;
      var pipe = sd && sd.pipeline && sd.pipeline[month];
      if (!pipe) return calculatedStatus("No pipeline waterfall for this month");
      var pBegin = calculatedNum(pipe.beginning);
      var pCreated = calculatedNum(pipe.created);
      var pWon = calculatedNum(pipe.won);
      var pLost = calculatedNum(pipe.lost);
      var pSlipped = calculatedNum(pipe.slipped);
      var pEnd = calculatedNum(pipe.ending);
      var pipeSum =
        pBegin != null && pCreated != null && pWon != null && pLost != null && pSlipped != null
          ? pBegin + pCreated - pWon - pLost - pSlipped
          : null;
      var pipeTie = calculatedTie([[pipeSum, pEnd]]);
      return pipeTie || calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "ARR waterfall") {
      var wf = global.SMPLOutlook && global.SMPLOutlook.getOutlookWfTable && global.SMPLOutlook.getOutlookWfTable();
      var idx = -1;
      if (wf && wf.periods && wf.periods.length) idx = wf.periods.indexOf(month);
      if (idx < 0) idx = parseInt(String(month).slice(5), 10) - 1;
      var ending = wf && wf.Ending && idx >= 0 ? wf.Ending[idx] : null;
      var beginning = wf && wf.Beginning && idx >= 0 ? wf.Beginning[idx] : null;
      if (ending == null && beginning == null) return calculatedStatus("No ARR waterfall for this month");
      var parts = ["New Business", "Expansion", "Contraction", "Churn", "Reactivation"];
      var sum = beginning;
      var complete = beginning != null && ending != null;
      parts.forEach(function (key) {
        var v = wf[key] && idx >= 0 ? calculatedNum(wf[key][idx]) : null;
        if (v == null) complete = false;
        else if (sum != null) sum += v;
      });
      // Within-month identity is not enough — prior ending must equal this beginning (A1).
      var checks = [];
      if (complete) checks.push([sum, calculatedNum(ending)]);
      if (idx > 0 && beginning != null && wf.Ending) {
        var priorEnd = calculatedNum(wf.Ending[idx - 1]);
        if (priorEnd != null) checks.push([priorEnd, calculatedNum(beginning)]);
      }
      var arrTie = checks.length ? calculatedTie(checks) : null;
      return arrTie || calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Customer ARR history") {
      var grainBook = global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.CUSTOMER_ARR_HISTORY;
      var grain = grainBook && grainBook[month];
      if (!grain || !grain.rows) return calculatedStatus("No customer grain for this month");
      if (grain.source === "customer") return calculatedStatus("Loaded (customer)", "ve-ok");
      if (grain.source === "compiled") return calculatedStatus("Built", "ve-ok");
      return calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Close flux events") {
      var fluxBook = global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.CLOSE_FLUX_EVENTS;
      var flux = fluxBook && fluxBook[month];
      if (!flux || !flux.rows) return calculatedStatus("No flux events for this month");
      if (flux.source === "customer") return calculatedStatus("Loaded (customer)", "ve-ok");
      if (flux.source === "compiled") return calculatedStatus("Built", "ve-ok");
      return calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Close insight packs") {
      var insightBook = global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.CLOSE_INSIGHTS;
      var packs = insightBook && insightBook[month];
      if (!packs || typeof packs !== "object") return calculatedStatus("No insight packs for this month");
      var packKeys = ["customer_behavior", "arr_vs_revenue_deferred", "billings_cash", "forecast_miss", "gtm_capacity", "retention"];
      var present = 0;
      packKeys.forEach(function (key) {
        if (packs[key] && typeof packs[key] === "object" && Object.keys(packs[key]).length) present += 1;
      });
      if (!present) return calculatedStatus("No insight packs for this month");
      return calculatedStatus("Built (" + present + " packs)", "ve-ok");
    }
    if (line.name === "Deferred revenue waterfall") {
      var deferredBook = global.SMPL_OUTLOOK_PAYLOAD && global.SMPL_OUTLOOK_PAYLOAD.DEFERRED_REVENUE;
      var deferred = deferredBook && deferredBook[month];
      if (!deferred) return calculatedStatus("No invoices for this month");
      var drBegin = calculatedNum(deferred.beginning);
      var drBill = calculatedNum(deferred.billings);
      var drRev = calculatedNum(deferred.recognized);
      var drEnd = calculatedNum(deferred.ending);
      var drTie = calculatedTie([[drBegin != null && drBill != null && drRev != null ? drBegin + drBill - drRev : null, drEnd]]);
      return drTie || calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Working capital") {
      if (!bs || bs.ar == null || bs.ap == null) return calculatedStatus("No journals for this month");
      return calculatedStatus("Built", "ve-ok");
    }
    if (line.name === "Cash collections" || line.name === "Operating cash bridge") {
      if (!bridge || bridge.collections == null) return calculatedStatus("No collections for this month");
      return calculatedStatus("Built", "ve-ok");
    }
    return calculatedStatus("Not run");
  }

  function calculatedRows() {
    var rows = [];
    Object.keys(CALCULATED_LINES).forEach(function (key) {
      (CALCULATED_LINES[key] || []).forEach(function (line) { rows.push(line); });
    });
    return rows;
  }

  function calculatedDisplayStatus(st, line, month, index) {
    var build = st && st.tableBuild;
    // Active build: reveal rows progressively. Otherwise read live outlook so
    // refresh keeps Built/Ties instead of resetting to Not built.
    if (build && build.month === month && build.phase === "running") {
      if (index >= (build.revealed || 0)) return calculatedStatus("Building", "ve-warn");
      return calculatedLineStatus(line, month);
    }
    return calculatedLineStatus(line, month);
  }

  function ensureCalculatedOutlook(area) {
    var st = veState(area);
    if (st._outlookLoading) return st._outlookLoading;
    if (calculatedActual()) return Promise.resolve(true);
    var month = selectedPeriod(st, st.books) || closeMonth();
    st._outlookLoading = refreshCalculatedOutlook({ compile: false, asOfPeriod: month }).then(function (data) {
      st._outlookLoading = null;
      return !!data;
    });
    return st._outlookLoading;
  }

  function renderCalculatedGroup(st) {
    var month = selectedPeriod(st, st && st.books);
    var rows = calculatedRows();
    var body = rows.map(function (line, index) {
      var status = calculatedDisplayStatus(st, line, month, index);
      return "<tr><td>" + esc(line.name) + "</td><td class=\"" + status.cls + "\">" + esc(status.result) + "</td><td class=\"ve-check-meta\">" + esc(line.note) + "</td></tr>";
    }).join("");
    return '<div style="margin-top:14px"><div class="card-title" style="font-size:13px">Calculated</div>' +
      '<div class="ve-check-meta">Run this after mapping. CSV uploads and API loads use this same step. It rebuilds the statements from the loaded accounts and the maps.</div>' +
      '<div style="margin-top:8px"><button type="button" class="ai-global-btn" id="veBuildStatements"' + (st && st.importBusy ? " disabled" : "") + ">Build the statements</button></div>" +
      '<table class="ve-map" style="margin-top:8px"><thead><tr><th>Name</th><th>Result</th><th></th></tr></thead><tbody>' +
      body + "</tbody></table></div>";
  }

  function renderTablesHtml(st) {
    var note = st && st.importNote;
    return '<div class="card-title" style="margin-bottom:12px">Table Update</div>' +
      '<div class="slide-sub" style="margin-top:0">Build the statements after the accounts are mapped. Import does not build them.</div>' +
      (note
        ? '<div class="card" style="margin-bottom:12px"><strong class="' + (note.ok === true ? "ve-ok" : note.ok === false ? "ve-bad" : "ve-warn") + '">' + esc(note.text) + "</strong></div>"
        : "") +
      renderCalculatedGroup(st);
  }

  function freezePackState(st) {
    var s = (st && st.status) || {};
    var rebuild = s.freeze_rebuild || {};
    var apiBusy = rebuild.status === "queued" || rebuild.status === "running";
    var failed = rebuild.status === "failed";
    // freezeBusy is optimistic only until the API answers. Once status is idle /
    // failed / COMPLETE, drop it so the poll cannot stick on Building forever.
    if (st && st.freezeBusy && (apiBusy === false) && (rebuild.status || s.freeze_status)) {
      if (rebuild.status === "idle" || failed || s.freeze_status === "COMPLETE") {
        st.freezeBusy = false;
        st.hydrateBusy = false;
      }
    }
    var rebuildBusy = apiBusy || !!(st && st.freezeBusy);
    var ready = s.freeze_status === "COMPLETE" && !rebuildBusy && !failed;
    var stale = s.freeze_status === "STALE";
    var label = rebuildBusy
      ? "Building"
      : failed
        ? "Failed"
        : ready
          ? "Ready"
          : stale
            ? "Stale — needs update"
            : "Not built";
    var month = monthTitle(closeMonth());
    var serverLine = rebuild.message || (failed && rebuild.error) || "";
    var detail = rebuildBusy && serverLine
      ? serverLine
      : (st && st.freezeNote) ||
      serverLine ||
      (rebuildBusy
        ? "Freeze pack is building in the background. You can keep mapping and tying out — this step shows Ready when it finishes."
        : ready
          ? "Dataset is ready for commentary and MD&A."
          : stale
            ? "Books changed after the last pack. Start hydrate from Import or Update dataset."
            : "Mark Import done or click Update dataset to build the pack.");
    var freezeWhen = rebuildBusy
      ? s.freeze_status === "COMPLETE" || s.freeze_status === "STALE"
        ? "Updating freeze pack for " + month + "…"
        : "Building freeze pack for " + month + "…"
      : failed
        ? "Freeze pack for " + month + " failed"
        : ready || stale
          ? month + " · Built " + datasetBuilt(s.freeze_built_at)
          : "No dataset for " + month + " yet";
    return {
      rebuild: rebuild,
      rebuildBusy: rebuildBusy,
      failed: failed,
      ready: ready,
      stale: stale,
      label: label,
      detail: String(detail || ""),
      freezeWhen: freezeWhen,
    };
  }

  function renderFreezeHtml(st) {
    var s = (st && st.status) || {};
    var packState = freezePackState(st);
    var allowOk = !!(s.validation_allow && s.validation_allow.allowed);
    var pack = getEvidencePack() || {};
    var busy = packState.rebuildBusy;
    var statusClass = packState.ready
      ? "ve-ok"
      : packState.failed || packState.stale
        ? "ve-bad"
        : busy
          ? "ve-warn"
          : "ve-warn";
    var month = monthTitle(closeMonth());
    return '<div class="card-title" style="margin-bottom:12px">Freeze pack</div>' +
      '<div class="slide-sub" style="margin-top:0">This is the dataset the commentary and the deck read. Prefer starting hydrate from Import when loads are finished. Update dataset stamps a ready pack. Stop freeze pack ends the run and leaves that pack. Start freeze pack runs it again when you are ready.</div>' +
      '<div class="card"><div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">' +
      '<strong class="' + statusClass + '">' + esc(packState.label) + "</strong>" +
      "<strong>" + esc(packState.freezeWhen) + "</strong>" +
      '<button type="button" class="ai-global-btn ve-allow-btn" id="veRefreezeBtn"' +
      (allowOk ? " disabled" : "") + ">" +
      (busy ? "Stop freeze pack" : st && st.freezeHeld ? "Start freeze pack" : packState.ready ? "Update dataset" : "Build dataset") +
      "</button></div>" +
      (allowOk ? '<p class="ve-foot" style="margin-top:8px">This month is finalized. Unclose it on Approval before updating the dataset.</p>' : "") +
      (packState.detail ? '<p class="ve-foot" style="margin-top:8px">' + esc(packState.detail) + "</p>" : "") +
      "</div>" +
      '<div class="card" style="margin-top:14px"><div class="card-title">AI fidelity (Evidence Pack)</div>' +
      '<div class="smpl-cont-grid">' +
      row("Last export", pack.export_kind || "—") +
      row("Freeze", pack.freeze_status || s.freeze_status || "—") +
      row("Post-render", pack.post_render_ok === false ? "soft-warn" : pack.post_render_ok ? "pass" : "—") +
      row("Anchors", pack.anchor_failures != null ? String(pack.anchor_failures) + " miss" : "—") +
      row("Narrative", pack.narrative_issues != null ? String(pack.narrative_issues) : "—") +
      row(
        "Summary",
        pack.summary ||
          "No Evidence Pack for " + month + " yet — export MD&A Deck or Variance for this close."
      ) +
      "</div>" +
      '<div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">' +
      '<button type="button" class="ai-global-btn" onclick="if(window.SMPLProvenance)SMPLProvenance.downloadTieOutReport()">Download tie-out HTML</button>' +
      (pack.html
        ? '<button type="button" class="ai-global-btn" onclick="window.SMPLContinuity.downloadStoredEvidenceHtml()">Download Evidence Pack</button>'
        : "") +
      "</div></div>";
  }

  function renderPlanBlock(title) {
    return '<div style="margin-top:14px"><div class="card-title" style="font-size:13px">' + esc(title) + "</div>" +
      '<div class="ve-check-meta">The version the close is using. Other versions sit under it.</div>' +
      '<table class="ve-map"><thead><tr><th>Name</th><th>Role</th><th>Result</th><th></th></tr></thead><tbody>' +
      '<tr><td class="ve-check-meta">No version in the warehouse</td><td>Active</td><td class="ve-check-meta">Not loaded</td><td class="ve-check-meta">Use this version and Remove sit on each other name.</td></tr>' +
      "</tbody></table></div>";
  }

  function describeLoad(ok, payload) {
    if (!ok || (payload && (payload.header_error || payload.integrity_error))) {
      var detail = payload && (payload.detail || (payload.header_error && payload.header_error.message) || payload.integrity_error);
      return { ok: false, text: typeof detail === "string" && detail ? detail : "The reply did not come back." };
    }
    var batch = (payload && payload.batch) || {};
    var receipt = (payload && payload.load_receipt) || {};
    var applied = receipt.rows_applied != null ? receipt.rows_applied : (batch.rows_imported || 0);
    var rejected = receipt.rows_rejected != null ? receipt.rows_rejected : (batch.rows_rejected || 0);
    var status = String(receipt.status || batch.status || "");
    var succeeded = status !== "failed" && status !== "partial" && !rejected;
    var dest = payload && payload.destination && payload.destination.destination_table;
    var live = payload && (payload.reporting_live || payload.destination_live);
    var periods = live && live.periods;
    var text = (succeeded ? "Load succeeded" : "Load finished with row errors") + " — " + applied + " applied";
    if (rejected) text += ", " + rejected + " rejected";
    if (payload && (payload.entity_type || payload.csv_kind)) text += " · " + (payload.entity_type || payload.csv_kind);
    if (dest) text += ". Wrote " + dest;
    if (payload && payload.destination && payload.destination.reporting_reads_this_table === false) {
      text += ". Reporting does not read that table. The file name has to match a template";
    }
    if (periods && periods.length) text += ". Periods in table: " + periods.join(", ");
    text += ".";
    var warnings = payload && payload.warnings;
    if (warnings && warnings.length) text += " " + warnings.slice(0, 3).join(" ");
    return { ok: succeeded, text: text };
  }

  function postCsvFile(oid, month, file) {
    var fd = new FormData();
    fd.append("organization_id", oid);
    fd.append("as_of_period", month);
    fd.append("file", file);
    return fetch("/api/ingest/csv", { method: "POST", credentials: "include", body: fd }).then(function (res) {
      return res.text().then(function (raw) {
        var payload = {};
        if (raw) {
          try {
            payload = JSON.parse(raw);
          } catch (err) {
            payload = { detail: "The reply did not come back." };
          }
        }
        return { ok: res.ok, payload: payload };
      });
    });
  }

  function savedLoadForFile(loads, fileName) {
    var target = String(fileName || "").replace(/^.*[\\/]/, "").toLowerCase();
    var match = null;
    (loads || []).forEach(function (row) {
      var dataset = String((row && row.dataset) || "").replace(/^.*[\\/]/, "").toLowerCase();
      if (dataset === target) match = row;
    });
    return match;
  }

  function fetchSavedLoads(oid, month) {
    if (!oid || !/^\d{4}-\d{2}$/.test(month || "")) return Promise.resolve([]);
    return fetch("/api/ingest/loads?organization_id=" + encodeURIComponent(oid) + "&as_of_period=" + encodeURIComponent(month), {
      credentials: "include",
      cache: "no-store",
    }).then(function (res) {
      return res.ok ? res.json() : {};
    }).then(function (payload) {
      return (payload && payload.loads) || [];
    }).catch(function () {
      return [];
    });
  }

  function fileWasSaved(receipt) {
    return !!(receipt && receipt.result !== "Failed");
  }

  function replyIsUnconfirmed(text) {
    var value = String(text || "");
    return value === "Load failed." || value === "The reply did not come back." || value === "Failed to fetch";
  }

  function watchSavedFiles(area) {
    var st = veState(area);
    var watch = st.importWatch;
    if (!watch) return;
    fetchSavedLoads(orgId(), watch.month).then(function (loads) {
      if (st.importWatch !== watch) return;
      var still = [];
      watch.names.forEach(function (name) {
        if (!fileWasSaved(savedLoadForFile(loads, name))) still.push(name);
      });
      if (!still.length) {
        st.importWatch = null;
        st.periodLoads = loads;
        st.loadsKey = "";
        st.importNote = { ok: true, text: "Loaded " + watch.total + " CSVs for " + watch.month + "." };
        paintValidationPanel(area);
        return;
      }
      watch.names = still;
      watch.attempt = (watch.attempt || 0) + 1;
      st.importNote = { ok: "wait", text: "Saving " + still[0] + "." };
      paintValidationPanel(area);
      if (watch.attempt < 20) setTimeout(function () { watchSavedFiles(area); }, 3000);
    });
  }

  function deckStatus(st) {
    var deck = st && st.slideDeck;
    if (!deck) return "Checking the stored deck…";
    if (deck.error) return "The stored deck could not be read.";
    if (!deck.loaded) return "No board deck stored for this company yet.";
    var slides = deck.slide_count === 1 ? "1 slide" : String(deck.slide_count || 0) + " slides";
    return deck.filename + " · " + slides + " · active";
  }

  function loadSlideDeck(area) {
    var st = veState(area);
    var oid = orgId();
    if (!oid) {
      st.slideDeck = { loaded: false };
      return Promise.resolve(st.slideDeck);
    }
    return fetch(apiBase() + "/board-platform/slide-template?organization_id=" + encodeURIComponent(oid), {
      credentials: "include",
    })
      .then(function (res) {
        if (!res.ok) return { loaded: false, error: true };
        return res.json();
      })
      .then(function (data) {
        st.slideDeck = data && data.error ? data : (data && typeof data.loaded === "boolean" ? data : { loaded: false, error: true });
        return st.slideDeck;
      })
      .catch(function () {
        st.slideDeck = { loaded: false };
        return st.slideDeck;
      });
  }

  function renderImportHtml(books, st) {
    var ledger = books && books.close_ledger;
    var sources = (ledger && ledger.ingest_by_source) || {};
    var batches = (ledger && ledger.recent_batches) || [];
    var domains = importDomains(books);
    var systems = importSystems(domains);
    var sourceSystem = (st && st.importSource) || "";
    var dataset = (st && st.importDataset) || "";
    var note = st && st.importNote;
    var month = selectedPeriod(st, books);
    var systemOpts = ['<option value="">Choose a system</option>'].concat(systems.map(function (name) {
      return '<option value="' + esc(name) + '"' + (name === sourceSystem ? " selected" : "") + ">" + esc(name) + "</option>";
    })).join("");
    var sourceRows = Object.keys(sources).map(function (key) {
      var row = sources[key] || {};
      return "<tr><td>" + esc(key) + "</td><td>" + esc(String(row.batches || 0)) +
        "</td><td>" + esc(String(row.rows_imported || 0)) + "</td><td>" + esc(String(row.rows_rejected || 0)) + "</td></tr>";
    }).join("");
    var batchRows = batches.slice(0, 8).map(function (b) {
      var batchStatus = b.status || "—";
      var batchClass = batchStatus === "complete" || batchStatus === "loaded" ? "ve-ok" : (batchStatus === "failed" ? "ve-bad" : "ve-warn");
      return "<tr><td>" + esc(b.filename || b.entity_type || b.source || "—") + "</td><td>" + esc(b.source || "—") +
        "</td><td class=\"" + batchClass + "\">" + esc(importStatusLabel(batchStatus === "complete" ? "loaded" : batchStatus)) +
        "</td><td>" + esc(String(b.rows_imported || 0)) + "</td><td>" + esc(String(b.rows_rejected || 0)) + "</td></tr>";
    }).join("");
    var shown = loadsForMonth(st, month);
    var csvCount = shown.filter(function (row) { return row.system === "CSV"; }).length;
    return (
      '<div class="card-title" style="margin-bottom:12px">Import</div>' +
      '<div class="slide-sub" style="margin-top:0">The period is the close month for the rest of the platform. Load status and Remove use that period. A load stays on the month it was loaded for, and removing it leaves the close month where it is.</div>' +
      (st && st.tieNote
        ? '<div class="card" style="margin-bottom:12px">' + esc(st.tieNote) + "</div>"
        : "") +
      (note
        ? '<div class="card" style="margin-bottom:12px"><strong class="' + (note.ok === true ? "ve-ok" : note.ok === false ? "ve-bad" : "ve-warn") + '">' + esc(note.text) + "</strong></div>"
        : "") +
      '<div class="card"><div class="card-title">Import from a system</div>' +
      '<div class="ve-check-meta">Choose the system, then the dataset that system owns for this customer. One dataset is one load.</div>' +
      (sourceSystem === "Campfire" || sourceSystem === "Rillet"
        ? '<div class="ve-check-meta" style="margin-top:8px">' + esc(sourceSystem) + " loads into the " + esc(sourceSystem) + " company. Open that company to review the general ledger, including accruals. Remove deletes that name there.</div>"
        : sourceSystem === "Tabs"
        ? '<div class="ve-check-meta" style="margin-top:8px">Tabs loads into the Tabs company. Contract items and revenue by item keep the customer and the item, and are checked against the ARR and revenue reports in Tabs. Tabs is not a general ledger. Remove deletes that name only.</div>'
        : "") +
      '<div style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;margin-top:10px">' +
      '<label class="ve-check-meta">Period<input id="vePushPeriod" type="month" class="ve-map-sel" style="display:block;margin-top:4px" value="' + esc(month) + '"></label>' +
      '<label class="ve-check-meta">System<select id="vePushSource" class="ve-map-sel" style="display:block;margin-top:4px;min-width:220px">' + systemOpts + "</select></label>" +
      '<label class="ve-check-meta">Dataset<select id="vePushDataset" class="ve-map-sel" style="display:block;margin-top:4px;min-width:220px">' + datasetOptionHtml(sourceSystem, dataset) + "</select></label>" +
      '<button type="button" class="ai-global-btn" id="vePushBtn"' + (st && st.importBusy ? " disabled" : "") + ">Import this dataset</button></div></div>" +
      '<div class="card" style="margin-top:12px"><div class="card-title">Upload a template</div>' +
      '<div class="ve-check-meta">Select one or more CSVs. Each file is its own load for the period above. Use the exact template name, for example Actual_MRR_Waterfall.csv. A renamed file lands in a table reporting does not read.</div>' +
      '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:10px">' +
      '<input type="file" id="veImportFile" accept=".csv,text/csv" multiple />' +
      '<button type="button" class="ai-global-btn" id="veImportBtn"' + (st && st.importBusy ? " disabled" : "") + '>Upload and import</button></div>' +
      '<div class="ve-check-meta" style="margin-top:8px">' +
      (csvCount
        ? "This period: " + esc(String(csvCount)) + (csvCount === 1 ? " CSV load." : " CSV loads.")
        : "No CSV for this period yet.") +
      "</div></div>" +
      '<div class="card" style="margin-top:12px"><div class="card-title">Load status' + (month ? " · " + esc(month) : "") + "</div>" +
      domains.map(function (d) { return renderDomainDetail(d, shown, month); }).join("") +
      renderPlanBlock("Budget") +
      renderPlanBlock("Forecast") +
      renderReplaceSystemButtons(shown, month) +
      "</div>" +
      '<div class="card" style="margin-top:12px"><div class="card-title">Board deck</div>' +
      '<div class="ve-check-meta">Load the PowerPoint template this company uses. The close stores one active deck.</div>' +
      '<div class="ve-check-meta" style="margin-top:8px">' + esc(deckStatus(st)) + "</div>" +
      (st && st.deckNote
        ? '<div class="ve-check-meta" style="margin-top:8px"><strong class="' + (st.deckNote.ok === true ? "ve-ok" : st.deckNote.ok === false ? "ve-bad" : "ve-warn") + '">' + esc(st.deckNote.text) + "</strong></div>"
        : "") +
      '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:10px">' +
      '<input type="file" id="veDeckFile" accept=".pptx,application/vnd.openxmlformats-officedocument.presentationml.presentation" />' +
      '<button type="button" class="ai-global-btn" id="veDeckBtn"' + (st && st.deckBusy ? " disabled" : "") + ">Store this deck</button></div></div>" +
      '<div class="card" style="margin-top:12px"><div class="card-title">Done loading</div>' +
      '<div class="ve-check-meta">When every source for this close is in, start the freeze pack in the background. You can keep mapping and tying out while it builds. Step 5 shows Ready when it finishes.</div>' +
      (st && st.hydrateNote
        ? '<div class="ve-check-meta" style="margin-top:8px"><strong class="' +
          (st.hydrateNote.ok === true ? "ve-ok" : st.hydrateNote.ok === false ? "ve-bad" : "ve-warn") +
          '">' +
          esc(st.hydrateNote.text) +
          "</strong></div>"
        : "") +
      '<div style="margin-top:10px"><button type="button" class="ai-global-btn" id="veHydrateBtn"' +
      (st && (st.importBusy || st.hydrateBusy) ? " disabled" : "") +
      ">" +
      (st && freezePackState(st).rebuildBusy
        ? "Stop freeze pack"
        : st && st.hydrateBusy
          ? "Starting freeze pack…"
          : "Done loading — start freeze pack") +
      "</button></div></div>" +
      '<div class="card" style="margin-top:12px"><div class="card-title">This period</div>' +
      (ledger
        ? (sourceRows
          ? '<table class="ve-map"><thead><tr><th>Source</th><th>Batches</th><th>Imported</th><th>Rejected</th></tr></thead><tbody>' + sourceRows + "</tbody></table>"
          : '<div class="ve-check-meta">No batches yet this period.</div>')
        : '<div class="ve-check-meta">Loading imports…</div>') +
      "</div>" +
      (batchRows
        ? '<div class="card" style="margin-top:12px"><div class="card-title">Recent loads</div><table class="ve-map"><thead><tr><th>File</th><th>Source</th><th>Result</th><th>Imported</th><th>Rejected</th></tr></thead><tbody>' + batchRows + "</tbody></table></div>"
        : "")
    );
  }

  function renderLedgerHtml(books) {
    var ledger = books && books.close_ledger;
    var batches = (ledger && ledger.recent_batches) || [];
    var errors = (ledger && ledger.recent_row_errors) || [];
    var batchRows = batches.slice(0, 12).map(function (b) {
      return "<tr><td>" + esc(b.filename || b.entity_type || "—") + "</td><td>" + esc(b.source || "—") +
        "</td><td>" + esc(b.status || "—") + "</td><td>" + esc(String(b.rows_imported || 0)) +
        "</td><td>" + esc(String(b.rows_rejected || 0)) + "</td></tr>";
    }).join("");
    var errorRows = errors.slice(0, 8).map(function (row) {
      return "<tr><td>" + esc(row.source || "—") + "</td><td>" + esc(row.entity_type || "—") +
        "</td><td>" + esc(row.message || row.error_code || "—") + "</td></tr>";
    }).join("");
    return (
      '<div class="card" style="margin-top:12px"><div class="card-title">Close ledger</div>' +
      (ledger
        ? (batchRows
          ? '<table class="ve-map"><thead><tr><th>Load</th><th>Source</th><th>Status</th><th>Imported</th><th>Rejected</th></tr></thead><tbody>' + batchRows + "</tbody></table>"
          : '<div class="ve-check-meta">No loads recorded for this period.</div>') +
          (errorRows
            ? '<div class="card-title" style="margin-top:12px">Row errors</div><table class="ve-map"><thead><tr><th>Source</th><th>Entity</th><th>Message</th></tr></thead><tbody>' + errorRows + "</tbody></table>"
            : "")
        : '<div class="ve-check-meta">Loading the close ledger…</div>') +
      "</div>"
    );
  }

  var COMMENTARY_COMPARISONS = { mom: "MoM", qoq: "QoQ", yoy: "YoY", ytd: "YTD", budget: "vs Budget", forecast: "vs Forecast" };

  function commentaryBook() {
    var payload = global.SMPL_OUTLOOK_PAYLOAD;
    var book = payload && payload.COMMENTARY;
    if (book && book.comparisons && book.comparisons.length) return book;
    return null;
  }

  function commentaryReviewMap() {
    var status = closeStatus(global.SMPL_VALIDATION_STATUS);
    var saved = (status && status.commentary && status.commentary.reviews) || {};
    var out = {};
    Object.keys(saved).forEach(function (key) {
      var record = saved[key];
      if (record === true || (record && record.reviewed)) out[key] = true;
    });
    return out;
  }

  function commentarySections() {
    var book = commentaryBook();
    if (!book) return null;
    var reviews = commentaryReviewMap();
    var sections = [];
    (book.comparisons || []).forEach(function (item) {
      if (item.available === false) return;
      (item.statements || []).forEach(function (statement) {
        var required = 0;
        var reviewed = 0;
        var openLabels = [];
        []
          .concat(statement.lines || [])
          .concat(statement.departments || [])
          .concat(statement.accounts || [])
          .forEach(function (row) {
            if (!row.review_required) return;
            required += 1;
            if (reviews[row.key]) reviewed += 1;
            else openLabels.push(row.label || row.id || "Line");
          });
        if (!required) return;
        sections.push({
          comparison: COMMENTARY_COMPARISONS[item.id] || item.label || item.id,
          section: statement.title || statement.id,
          required: required,
          reviewed: reviewed,
          openLabels: openLabels,
        });
      });
    });
    return sections;
  }

  function commentaryChecked() {
    var sections = commentarySections();
    if (!sections) return false;
    return sections.every(function (section) { return section.reviewed >= section.required; });
  }

  function renderCommentaryHtml() {
    var open = commentaryOpenCount();
    var sections = commentarySections();
    if (open == null || !sections) {
      return (
        '<div class="card-title" style="margin-bottom:12px">Commentary reviewed</div>' +
        '<div class="slide-sub" style="margin-top:0">The line review stays in Reporting, and it reads this freeze. This step checks off once every required section has been reviewed.</div>' +
        '<div class="card"><div class="ve-check-meta">Variance commentary for this month is not loaded yet.</div></div>'
      );
    }
    var openSections = sections.filter(function (section) { return section.reviewed < section.required; }).length;
    var checked = commentaryChecked();
    var rows = sections.map(function (section) {
      var done = section.reviewed >= section.required;
      var waiting = section.openLabels.slice(0, 3).join(", ");
      if (section.openLabels.length > 3) waiting += " +" + (section.openLabels.length - 3) + " more";
      return (
        "<tr><td>" + esc(section.comparison) + "</td><td>" + esc(section.section) + "</td><td>" +
        esc(String(section.reviewed)) + " of " + esc(String(section.required)) + "</td><td class=\"" +
        (done ? "ve-ok" : "ve-bad") + "\">" +
        (done ? "✓ Reviewed" : "Not reviewed" + (waiting ? " — " + esc(waiting) : "")) +
        "</td></tr>"
      );
    }).join("");
    return (
      '<div class="card-title" style="margin-bottom:12px">Commentary reviewed</div>' +
      '<div class="slide-sub" style="margin-top:0">The line review stays in Reporting, and it reads this freeze. Each required section is listed here. The step is checked off only when every one of them has been reviewed.</div>' +
      '<div class="card"><ul class="ve-checklist">' +
      '<li><span class="ve-check ' + (checked ? "ve-ok" : "ve-bad") + '">' + (checked ? "✓" : "!") +
      '</span><div><strong>' + (checked ? "Checked off" : "Not checked off") + '</strong><div class="ve-check-meta">' +
      (checked
        ? "Every required section has been reviewed."
        : openSections + (openSections === 1 ? " section still needs a review." : " sections still need a review.")) +
      "</div></div></li></ul>" +
      (rows
        ? '<table class="ve-map" style="margin-top:12px"><thead><tr><th>Comparison</th><th>Section</th><th>Reviewed</th><th>Status</th></tr></thead><tbody>' + rows + "</tbody></table>"
        : '<div class="ve-check-meta" style="margin-top:12px">No section requires a review this month.</div>') +
      "</div>"
    );
  }

  function renderStatusHtml(status, period) {
    var s = closeStatus(status) || {};
    var allow = s.validation_allow || {};
    var align = s.monthly_align || {};
    var ready = !!align.ready_for_board;
    return (
      '<div class="card-title" style="margin-bottom:12px">Close status</div>' +
      '<div class="slide-sub" style="margin-top:0">Freeze pack + last Allow. Leadership Board reads this as a one-line stamp.</div>' +
      '<div class="card"><div class="card-title">Stamps</div><div class="smpl-cont-grid">' +
      row("As-of", s.as_of_period || period) +
      row("Freeze", s.freeze_status || "—") +
      row("Built", datasetBuilt(s.freeze_built_at)) +
      '<div class="smpl-cont-row"><span>Allow</span><strong class="' +
      (allow.allowed ? "ve-ok" : "ve-warn") +
      '">' +
      (allow.allowed ? "Allowed by " + esc(allow.allowed_by || "owner") : "Not yet Allowed") +
      "</strong></div>" +
      row("Mapping open", String(s.mapping_material_open_count || 0) + " material") +
      '<div class="smpl-cont-row"><span>Board ready</span><strong class="' +
      (ready ? "ve-ok" : "ve-warn") +
      '">' +
      (ready ? "Yes — outcomes stamp green" : "No — finish Approval") +
      "</strong></div>" +
      "</div></div>" +
      '<p class="ve-foot">Not SOC 2 certified. Hard ID for production actuals is import/close; this Engine is where owners verify and Allow.</p>'
    );
  }

  function renderMappingHtml(status, tieNote) {
    var s = status || {};
    var queue = s.mapping_queue || [];
    var lines = s.management_lines || [];
    var rows = queue
      .map(function (q) {
        var open = q.status === "open";
        var selected = open ? q.statement_hint || q.mapped_to || "ga" : q.mapped_to;
        var opts = lines
          .map(function (l) {
            return (
              '<option value="' +
              esc(l) +
              '"' +
              (selected === l ? " selected" : "") +
              ">" +
              esc(l) +
              "</option>"
            );
          })
          .join("");
        var action = open
          ? '<select class="ve-map-sel" data-acct="' +
            esc(q.account_id) +
            '">' +
            opts +
            "</select> " +
            '<button type="button" class="ai-global-btn ve-map-btn" data-acct="' +
            esc(q.account_id) +
            '" data-name="' +
            esc(q.name) +
            '" data-acct-num="' +
            esc(q.account_number || q.account_id) +
            '" data-amount="' +
            esc(String(q.amount || 0)) +
            '">Map</button>'
          : '<button type="button" class="ai-global-btn ve-unmap-btn" data-acct="' +
            esc(q.account_id) +
            '" data-name="' +
            esc(q.name) +
            '" data-acct-num="' +
            esc(q.account_number || q.account_id) +
            '" data-mapped-to="' +
            esc(q.mapped_to || "") +
            '">Undo map</button>';
        return (
          "<tr>" +
          "<td><code>" +
          esc(q.account_number || q.account_id) +
          "</code></td>" +
          "<td>" +
          esc(q.name) +
          "</td>" +
          "<td>" +
          money(q.amount) +
          "</td>" +
          "<td>" +
          esc(q.status) +
          (q.mapped_to ? " → " + esc(q.mapped_to) : "") +
          (open && q.statement_hint ? ' <span class="ve-check-meta">(hint: ' + esc(q.statement_hint) + ")</span>" : "") +
          "</td>" +
          "<td>" +
          action +
          "</td></tr>"
        );
      })
      .join("");
    return (
      '<div class="card-title" style="margin-bottom:12px">Mapping</div>' +
      '<div class="slide-sub" style="margin-top:0">Accounts the statements cannot place, and accounts that need a cash-bridge bucket when ending cash does not foot. Map each one (payroll, commission, vendor, interest, tax, other_operating, or exclude). Table Update rebuilds from the map. ERP books often will not balance on their own.</div>' +
      (tieNote ? '<div class="card" style="margin-bottom:12px">' + esc(tieNote) + "</div>" : "") +
      (s.cash_bridge_residual_open
        ? '<div class="card" style="margin-bottom:12px"><div class="card-title">Cash bridge residual</div><div class="slide-sub" style="margin-top:0">Named cash lines miss ending cash by <code>' +
          esc(signedMoney(s.cash_bridge_residual)) +
          "</code>. Map the review accounts below (or complete the GL cash spine), then Build on Table Update. Do not plug Other operating.</div></div>"
        : "") +
      mappingCheckHtml(status) +
      '<div class="card"><div class="card-title">Unmapped / needs review</div>' +
      '<table class="ve-map"><thead><tr><th>Acct</th><th>Name</th><th>Amount</th><th>Status</th><th>Action</th></tr></thead><tbody>' +
      rows +
      "</tbody></table></div>" +
      (s.import_hard_id_blocked
        ? '<p class="ve-bad" style="margin-top:12px;font-size:12px">Import/close hard-ID: material open items will block close lock until mapped.</p>'
        : "")
    );
  }

  function mappingAccountsMapped(status) {
    if (!status) return null;
    var align = status.monthly_align || {};
    var openN = Number(status.mapping_material_open_count);
    if (!isFinite(openN) || openN < 0) openN = 0;
    var residualOpen = !!status.cash_bridge_residual_open;
    var ok = align.mapping_clear != null ? !!align.mapping_clear : openN === 0 && !residualOpen;
    return { ok: ok, openN: openN, residualOpen: residualOpen, residual: status.cash_bridge_residual };
  }

  function mappingCheckHtml(status) {
    var mapped = mappingAccountsMapped(status);
    if (!mapped) return "";
    var detail = mapped.ok
      ? "Every account is mapped."
      : mapped.residualOpen && mapped.openN === 0
        ? "Cash bridge residual " + signedMoney(mapped.residual) + " still needs a map or complete GL cash detail."
      : mapped.openN === 1
        ? "1 account still needs a map."
        : mapped.openN > 1
          ? mapped.openN + " accounts still need a map."
          : "Accounts still need a map.";
    return (
      '<div class="card" style="margin-bottom:12px"><ul class="ve-checklist">' +
      '<li><span class="ve-check ' +
      (mapped.ok ? "ve-ok" : "ve-bad") +
      '">' +
      (mapped.ok ? "✓" : "!") +
      '</span><div><strong>Accounts Mapped</strong><div class="ve-check-meta">' +
      detail +
      "</div></div></li></ul></div>"
    );
  }

  function monthTitle(period) {
    var names = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
    var text = String(period || "");
    var month = parseInt(text.slice(5), 10);
    if (!names[month - 1] || text.length < 7) return text;
    return names[month - 1] + " " + text.slice(0, 4);
  }

  function closeStatus(status) {
    if (!status) return null;
    var period = closeMonth();
    if (status.as_of_period && period && status.as_of_period !== period) return null;
    return status;
  }

  function validationHost() {
    var body = document.getElementById("veBoardBody");
    if (body && body.parentNode && body.parentNode._veState) return body.parentNode;
    var slide = document.getElementById("slideArea");
    if (slide && slide._veState) return slide;
    return null;
  }

  function datasetBuilt(stamp) {
    var parsed = new Date(stamp);
    if (!stamp || isNaN(parsed.getTime())) return "—";
    var shifted = new Date(parsed.getTime() - 8 * 60 * 60 * 1000);
    var names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    var hour = shifted.getUTCHours();
    var minute = shifted.getUTCMinutes();
    var clockHour = hour % 12;
    if (clockHour === 0) clockHour = 12;
    var minutes = minute < 10 ? "0" + minute : String(minute);
    return (
      names[shifted.getUTCMonth()] +
      " " +
      shifted.getUTCDate() +
      ", " +
      shifted.getUTCFullYear() +
      ", " +
      clockHour +
      ":" +
      minutes +
      " " +
      (hour >= 12 ? "PM" : "AM")
    );
  }

  function renderAlignHtml(status, ve) {
    var s = closeStatus(status) || {};
    ve = ve || {};
    var align = s.monthly_align || {};
    var ts = trustSummary();
    var tiesOk = ts.passed;
    var mapOk = !!align.mapping_clear;
    var allowOk = !!align.allow;
    var commentaryOpen =
      typeof global.boardStatementReviewOpenCount === "function" ? global.boardStatementReviewOpenCount() : 0;
    var commentaryOk = commentaryOpen === 0;
    var freezeOk = s.freeze_status === "COMPLETE" || s.freeze_status === "STALE";
    var month = monthTitle(closeMonth());
    var freezeWhen = freezeOk ? month + " · Built " + datasetBuilt(s.freeze_built_at) : "No dataset for " + month + " yet";
    var canAllow =
      tiesOk &&
      mapOk &&
      commentaryOk &&
      (s.freeze_status === "COMPLETE" || s.freeze_status === "STALE") &&
      !allowOk;
    var reviewer = (s.validation_allow && s.validation_allow.allowed_by) || "";
    var finalizedAt = s.validation_allow && s.validation_allow.allowed_at;
    var finalizedWhen = finalizedAt ? datasetBuilt(finalizedAt) : "";
    var finalizedDetail = allowOk
      ? "Finalized by " + (reviewer || "the reviewer") + (finalizedWhen && finalizedWhen !== "—" ? " · " + finalizedWhen : "")
      : "Not finalized";
    var closePlans = s.close_plans;
    if (closePlans) finalizedDetail += " · " + (closePlans.forecast_name || "No forecast") + " · " + (closePlans.budget_name || "No budget");
    return (
      '<div class="card-title" style="margin-bottom:12px">' +
      (global.SMPL_REPORTING_ENGINE ? "Finalize" : "Approval") +
      "</div>" +
      '<div class="slide-sub" style="margin-top:0">' +
      (global.SMPL_REPORTING_ENGINE
        ? "The reporting stamp stays Prelim until this month is finalized. After that it reads Final."
        : "The last step. Ties, mapping, the commentary review, and the freeze have to be finished. The final reviewer then records the month as finalized.") +
      "</div>" +
      '<div class="card"><ul class="ve-checklist">' +
      '<li><span class="ve-check ' +
      (tiesOk ? "ve-ok" : "ve-bad") +
      '">' +
      (tiesOk ? "✓" : "!") +
      "</span><div><strong>Ties</strong><div class=\"ve-check-meta\">" +
      esc(statusLabel(ts)) +
      (global.SMPL_REPORTING_ENGINE
        ? ""
        : ts.youN
          ? " — clear these on Tie-out"
          : ts.calcN
            ? " — in the calculation, not edited here"
            : "") +
      "</div></div></li>" +
      '<li><span class="ve-check ' +
      (mapOk ? "ve-ok" : "ve-bad") +
      '">' +
      (mapOk ? "✓" : "!") +
      '</span><div><strong>Mapping queue</strong><div class="ve-check-meta">' +
      (mapOk ? "Clear" : (s.mapping_material_open_count || 0) + " material open") +
      "</div></div></li>" +
      '<li><span class="ve-check ' +
      (commentaryOk ? "ve-ok" : "ve-bad") +
      '">' +
      (commentaryOk ? "✓" : "!") +
      '</span><div><strong>Commentary</strong><div class="ve-check-meta">' +
      (commentaryOk ? "Reviewed" : commentaryOpen + " lines still need a check") +
      "</div></div></li>" +
      '<li><span class="ve-check ' +
      (freezeOk ? "ve-ok" : "ve-bad") +
      '">' +
      (freezeOk ? "✓" : "!") +
      '</span><div style="flex:1;min-width:0"><div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><strong>Freeze</strong><span class="ve-check-meta" style="margin:0">' +
      esc(freezeWhen) +
      "</span>" +
      (global.SMPL_REPORTING_ENGINE
        ? '<button type="button" class="ai-global-btn ve-allow-btn" id="veRefreezeBtn"' +
          (allowOk ? " disabled" : "") +
          ">" +
          (freezePackState(ve).rebuildBusy ? "Stop freeze pack" : ve.freezeHeld ? "Start freeze pack" : "Update dataset") +
          "</button>"
        : '<span class="ve-check-meta" style="margin:0">Update the dataset on Freeze pack.</span>') +
      "</div></div></li>" +
      '<li><span class="ve-check ' +
      ((ts.fidelityIssues || 0) === 0 ? "ve-ok" : "ve-warn") +
      '">' +
      ((ts.fidelityIssues || 0) === 0 ? "✓" : "~") +
      '</span><div><strong>Deck fidelity</strong><div class="ve-check-meta">Evidence Pack / post-render — soft-warn OK; review before the month is finalized</div></div></li>' +
      '<li><span class="ve-check ' +
      (allowOk ? "ve-ok" : "ve-warn") +
      '">' +
      (allowOk ? "✓" : "○") +
      '</span><div><strong>Month Finalized</strong><div class="ve-check-meta">' +
      esc(finalizedDetail) +
      "</div></div></li>" +
      "</ul>" +
      '<div style="margin-top:16px;display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap">' +
      '<label class="ve-check-meta" style="display:flex;flex-direction:column;gap:4px">Final reviewer' +
      '<input type="text" class="ve-allow-by" id="veAllowBy" placeholder="Name" value="' +
      esc(allowOk ? reviewer : "") +
      '" /></label>' +
      '<button type="button" class="ai-global-btn ve-allow-btn" id="veAllowBtn"' +
      (canAllow ? "" : " disabled") +
      ">Finalize month</button>" +
      (allowOk
        ? '<button type="button" class="ai-global-btn ve-allow-btn" id="veUncloseBtn">Unclose month</button>'
        : "") +
      "</div>" +
      '<p class="ve-foot" style="margin-top:8px">' +
      (allowOk
        ? "This month is finalized. Unclose it before updating the dataset."
        : "Finalize this month. The dataset is updated on Freeze pack. Line reviews are cleared there because the amounts change. The wording stays.") +
      "</p>" +
      (ve.freezeNote ? '<p class="ve-foot" style="margin-top:8px">' + esc(ve.freezeNote) + "</p>" : "") +
      (!canAllow && !allowOk
        ? '<p class="ve-foot" style="margin-top:8px">' +
          esc(
            (ts.youN
              ? "Clear the Tie-out items. Each one names the step that changes it. "
              : ts.calcN
                ? "A calculation gap is holding this. Import and Mapping do not change it. "
                : "") +
              (!mapOk ? "Map the open accounts. " : "") +
              (!commentaryOk ? "Finish the commentary review. " : "") +
              (!freezeOk ? "The freeze has to be built. " : "") +
              "Then finalize the month.",
          ) +
          "</p>"
        : "") +
      "</div>"
    );
  }

  function paintValidationPanel(area) {
    var st = veState(area);
    var body = area.querySelector("#veBoardBody");
    if (!body) return;
    if (st.panel === "status") st.panel = "align";
    var commentaryBtn = area.querySelector('#veBoardNav button[data-panel="commentary"]');
    if (commentaryBtn) {
      commentaryBtn.textContent = commentaryChecked() ? "6 · Commentary reviewed ✓" : "6 · Commentary reviewed";
    }
    var mappingBtn = area.querySelector('#veBoardNav button[data-panel="mapping"]');
    if (mappingBtn) {
      var mapped = mappingAccountsMapped(st.status);
      mappingBtn.textContent = mapped && mapped.ok ? "2 · Mapping ✓" : "2 · Mapping";
    }
    var freezeNav = area.querySelector('#veBoardNav button[data-panel="freeze"]');
    if (freezeNav) {
      var packNav = freezePackState(st);
      freezeNav.textContent = packNav.ready
        ? "5 · Freeze pack ✓"
        : packNav.rebuildBusy
          ? "5 · Freeze pack…"
          : "5 · Freeze pack";
    }
    if (st.panel === "import") {
      body.innerHTML = renderImportHtml(st.books, st);
      var hydrateBtn = body.querySelector("#veHydrateBtn");
      if (hydrateBtn) {
        hydrateBtn.onclick = function () {
          if (st.importBusy) return;
          if (freezePackState(st).rebuildBusy) {
            st.hydrateNote = {
              ok: "wait",
              text: "Stopping the freeze pack. It stays stopped until you start it again.",
            };
            paintValidationPanel(area);
            st.freezeHeld = true;
            postFreezeStop()
              .then(function (next) {
                st.hydrateBusy = false;
                st.freezeHeld = true;
                st.status = next || st.status;
                st.hydrateNote = {
                  ok: true,
                  text: "Freeze pack stopped. The last finished pack is unchanged. Start it again when the books are loaded.",
                };
                paintValidationPanel(area);
              })
              .catch(function (err) {
                st.hydrateNote = { ok: false, text: String((err && err.message) || err) };
                paintValidationPanel(area);
              });
            return;
          }
          if (st.hydrateBusy) return;
          st.hydrateBusy = true;
          st.hydrateNote = {
            ok: "wait",
            text: "Starting freeze pack hydrate. Step 5 will show Building, then Ready.",
          };
          paintValidationPanel(area);
          postRefreeze({ force: true, wait: false })
            .then(function (next) {
              st.hydrateBusy = false;
              st.status = next || st.status;
              var pack = freezePackState(st);
              var rebuild = (next && next.freeze_rebuild) || {};
              var joined = !!rebuild.joined;
              st.hydrateNote = {
                ok: pack.ready ? true : "wait",
                text: pack.ready
                  ? "Freeze pack is Ready."
                  : joined || pack.rebuildBusy
                    ? joined
                      ? "Freeze pack was already building — joined that run. Continue the close; Step 5 shows progress."
                      : "Freeze pack is building in the background. Continue the close — Step 5 shows progress."
                    : pack.detail || "Freeze pack kickoff finished.",
              };
              paintValidationPanel(area);
              if (pack.rebuildBusy) watchFreezeRebuild(area);
            })
            .catch(function (err) {
              st.hydrateBusy = false;
              st.hydrateNote = { ok: false, text: String((err && err.message) || err) };
              paintValidationPanel(area);
            });
        };
      }
      var importBtn = body.querySelector("#veImportBtn");
      if (importBtn) {
        importBtn.onclick = function () {
          var input = body.querySelector("#veImportFile");
          var files = input && input.files ? Array.prototype.slice.call(input.files) : [];
          var oid = orgId();
          if (st.importBusy) return;
          if (!files.length) {
            st.importNote = { ok: false, text: "Choose a CSV first." };
            paintValidationPanel(area);
            return;
          }
          if (!oid) {
            st.importNote = { ok: false, text: "No organization is loaded." };
            paintValidationPanel(area);
            return;
          }
          var month = selectedPeriod(st, st.books);
          if (!/^\d{4}-\d{2}$/.test(month)) {
            st.importNote = { ok: false, text: "Choose a period first." };
            paintValidationPanel(area);
            return;
          }
          st.importBusy = true;
          var index = 0;
          var loaded = [];
          var failed = [];
          var rowErrors = [];
          function remember(file, result) {
            var payload = result.payload || {};
            if (!(result.ok && payload.load_name)) return;
            st.sessionLoads = (st.sessionLoads || []).filter(function (row) { return row.name !== payload.load_name; });
            st.sessionLoads.push({
              name: payload.load_name,
              system: "CSV",
              dataset: file.name,
              domainId: domainForLoad(file.name),
              month: month,
              applied: payload.rows_upserted || 0,
              rejected: (payload.validation_errors || []).length,
              result: (payload.validation_errors || []).length ? "Loaded with row errors" : "Loaded",
            });
          }
          function rememberReceipt(fileName, receipt) {
            st.sessionLoads = (st.sessionLoads || []).filter(function (row) { return row.name !== receipt.name; });
            st.sessionLoads.push({
              name: receipt.name,
              system: receipt.system || "CSV",
              dataset: fileName,
              domainId: domainForLoad(fileName),
              month: month,
              applied: receipt.applied || 0,
              rejected: receipt.rejected || 0,
              result: receipt.result || "Loaded",
            });
          }
          function absorbSaved(loads) {
            var still = [];
            failed.forEach(function (row) {
              var receipt = savedLoadForFile(loads, row.name);
              if (!fileWasSaved(receipt)) {
                still.push(row);
                return;
              }
              loaded.push({
                name: row.name,
                note: {
                  ok: !receipt.rejected,
                  text: receipt.rejected
                    ? "Loaded " + row.name + " for " + month + " with row errors."
                    : "Loaded " + row.name + " for " + month + ".",
                },
              });
              if (receipt.rejected && rowErrors.indexOf(row.name) < 0) rowErrors.push(row.name);
              rememberReceipt(row.name, receipt);
            });
            failed = still;
          }
          function publish() {
            st.importBusy = false;
            st.importWatch = null;
            var unconfirmed = failed.filter(function (row) { return replyIsUnconfirmed(row.text); });
            var confirmed = failed.filter(function (row) { return !replyIsUnconfirmed(row.text); });
            if (files.length === 1 && !failed.length) {
              st.importNote = loaded.length ? loaded[0].note : { ok: true, text: "Loaded 1 CSV for " + month + "." };
            } else if (!failed.length && !rowErrors.length) {
              st.importNote = { ok: true, text: "Loaded " + loaded.length + " CSVs for " + month + "." };
            } else if (!failed.length) {
              st.importNote = { ok: false, text: "Loaded " + loaded.length + " CSVs for " + month + ". Row errors in " + rowErrors.join(", ") + "." };
            } else if (!confirmed.length) {
              st.importNote = { ok: "wait", text: "Saving " + unconfirmed[0].name + "." };
              st.importWatch = { month: month, names: unconfirmed.map(function (row) { return row.name; }), total: files.length, attempt: 0 };
            } else {
              st.importNote = {
                ok: false,
                text: "Loaded " + loaded.length + " of " + files.length + " for " + month + ". " + confirmed.map(function (row) { return row.name + ": " + row.text; }).join(" "),
              };
            }
            st.loadsKey = "";
            paintValidationPanel(area);
            if (st.importWatch) watchSavedFiles(area);
            return loadCloseBooks(area);
          }
          function finish() {
            st.importNote = { ok: "wait", text: "Checking the saved files." };
            paintValidationPanel(area);
            fetchSavedLoads(oid, month).then(function (loads) {
              st.periodLoads = loads;
              absorbSaved(loads);
              return publish();
            });
          }
          function step() {
            if (index >= files.length) return finish();
            var file = files[index];
            st.importNote = {
              ok: "wait",
              text: files.length === 1 ? "Importing " + file.name + "…" : "Importing " + (index + 1) + " of " + files.length + ": " + file.name + "…",
            };
            paintValidationPanel(area);
            if (!/\.csv$/i.test(file.name)) {
              failed.push({ name: file.name, text: "Choose a CSV." });
              index += 1;
              step();
              return;
            }
            postCsvFile(oid, month, file)
              .then(function (result) {
                var note = describeLoad(result.ok, result.payload);
                if (result.ok && result.payload && result.payload.load_name) {
                  remember(file, result);
                  loaded.push({ name: file.name, note: note });
                  if (!note.ok) rowErrors.push(file.name);
                } else {
                  failed.push({ name: file.name, text: note.text });
                }
                index += 1;
                step();
              })
              .catch(function (err) {
                failed.push({ name: file.name, text: String((err && err.message) || err) });
                index += 1;
                step();
              });
          }
          step();
        };
      }
      var periodEl = body.querySelector("#vePushPeriod");
      if (periodEl) {
        periodEl.onchange = function () {
          var month = periodEl.value || "";
          st.importPeriod = month;
          st.periodLoads = [];
          st.loadsKey = "";
          if (!/^\d{4}-\d{2}$/.test(month)) {
            paintValidationPanel(area);
            return;
          }
          rollCloseMonth(area, month);
        };
      }
      var sourceEl = body.querySelector("#vePushSource");
      var datasetEl = body.querySelector("#vePushDataset");
      if (sourceEl) {
        sourceEl.onchange = function () {
          st.importSource = sourceEl.value || "";
          var allowed = SYSTEM_DATASETS[st.importSource] || [];
          if (allowed.indexOf(st.importDataset) < 0) st.importDataset = "";
          if (datasetEl) datasetEl.innerHTML = datasetOptionHtml(st.importSource, st.importDataset || "");
        };
      }
      if (datasetEl) {
        datasetEl.onchange = function () {
          st.importDataset = datasetEl.value || "";
        };
      }
      var pushBtn = body.querySelector("#vePushBtn");
      if (pushBtn) {
        pushBtn.onclick = function () {
          var sourceSystem = sourceEl && sourceEl.value;
          var dataset = datasetEl && datasetEl.value;
          st.importSource = sourceSystem || "";
          st.importDataset = dataset || "";
          if (st.importBusy) return;
          if (!sourceSystem) {
            st.importNote = { ok: false, text: "Choose a system first." };
            paintValidationPanel(area);
            return;
          }
          if (!dataset) {
            st.importNote = { ok: false, text: "Choose a dataset for " + sourceSystem + "." };
            paintValidationPanel(area);
            return;
          }
          var periodEl = body.querySelector("#vePushPeriod");
          var month = (periodEl && periodEl.value) || selectedPeriod(st, st.books);
          if (!/^\d{4}-\d{2}$/.test(month)) {
            st.importNote = { ok: false, text: "Choose a period first." };
            paintValidationPanel(area);
            return;
          }
          st.importPeriod = month;
          if (sourceSystem === "Campfire" || sourceSystem === "Rillet" || sourceSystem === "Tabs") {
            var sandboxLabel = sourceSystem;
            st.importBusy = true;
            st.importNote = { ok: "wait", text: "Reading " + dataset + " for " + month + " from " + sourceSystem + "…" };
            paintValidationPanel(area);
            fetch(apiBase() + "/integrations/" + sourceSystem.toLowerCase() + "/import", {
              method: "POST",
              credentials: "include",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ dataset: dataset, as_of_period: month }),
            })
              .then(function (res) {
                return res.json().then(function (payload) { return { ok: res.ok, payload: payload }; });
              })
              .then(function (result) {
                st.importBusy = false;
                var payload = result.payload || {};
                if (!result.ok) {
                  var detail = payload.detail;
                  st.importNote = { ok: false, text: typeof detail === "string" && detail ? detail : sourceSystem + " import failed." };
                  paintValidationPanel(area);
                  return;
                }
                var name = payload.load_name || loadDisplayName(sourceSystem, dataset, month);
                st.sessionLoads = (st.sessionLoads || []).filter(function (row) { return row.name !== name; });
                st.sessionLoads.push({
                  name: name,
                  system: sourceSystem,
                  dataset: dataset,
                  domainId: DATASET_DOMAIN[dataset] || "",
                  month: month,
                  applied: payload.applied || 0,
                  rejected: payload.rejected || 0,
                  result: payload.rejected ? "Loaded with row errors" : "Loaded",
                });
                st.importNote = { ok: !payload.rejected, text: payload.message || (name + " loaded into " + sandboxLabel + ".") };
                st.loadsKey = "";
                paintValidationPanel(area);
              })
              .catch(function (err) {
                st.importBusy = false;
                st.importNote = { ok: false, text: String((err && err.message) || err) };
                paintValidationPanel(area);
              });
            return;
          }
          var named = rememberSessionLoad(st, sourceSystem, dataset, month);
          st.importNote = {
            ok: true,
            text: named + " is the load for this import. Applied, rejected, and the result stay on that name.",
          };
          paintValidationPanel(area);
        };
      }
      Array.prototype.forEach.call(body.querySelectorAll("button[data-load-action]"), function (btn) {
        btn.onclick = function () {
          var action = btn.getAttribute("data-load-action");
          var name = btn.getAttribute("data-load-name") || "";
          var system = btn.getAttribute("data-load-system") || "";
          var dataset = btn.getAttribute("data-load-dataset") || "";
          var month = btn.getAttribute("data-load-month") || selectedPeriod(st, st.books);
          var listed = loadsForMonth(st, month);
          function dropName(target) {
            st.sessionLoads = (st.sessionLoads || []).filter(function (item) { return item.name !== target; });
            st.periodLoads = (st.periodLoads || []).filter(function (item) { return item.name !== target; });
          }
          function removeOne(row) {
            var removeOrg = orgId();
            return fetch("/api/ingest/loads/remove?organization_id=" + encodeURIComponent(removeOrg), {
              method: "POST",
              credentials: "include",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ system: row.system, dataset: row.dataset, as_of_period: row.month }),
            }).then(function (res) {
              return res.json().then(function (payload) { return { ok: res.ok, payload: payload }; });
            });
          }
          if (action === "remove-name" || action === "replace-name") {
            if (!dataset || !/^\d{4}-\d{2}$/.test(month)) {
              st.importNote = { ok: false, text: "That load has no period." };
              paintValidationPanel(area);
              return;
            }
            st.importBusy = true;
            st.importNote = { ok: "wait", text: (action === "replace-name" ? "Replacing " : "Removing ") + name + "…" };
            paintValidationPanel(area);
            removeOne({ system: system, dataset: dataset, month: month }).then(function (result) {
              st.importBusy = false;
              var payload = result.payload || {};
              if (!result.ok) {
                var detail = payload.detail;
                st.importNote = { ok: false, text: typeof detail === "string" && detail ? detail : "That load could not be removed." };
                paintValidationPanel(area);
                return;
              }
              dropName(name);
              st.loadsKey = "";
              if (action === "replace-name") {
                st.importSource = system;
                st.importDataset = dataset;
                st.importNote = { ok: true, text: (payload.message || ("Removed " + name + ".")) + " Choose the new file for that name." };
              } else {
                st.importNote = { ok: true, text: payload.message || ("Removed " + name + ".") };
              }
              paintValidationPanel(area);
            }).catch(function (err) {
              st.importBusy = false;
              st.importNote = { ok: false, text: String((err && err.message) || err) };
              paintValidationPanel(area);
            });
            return;
          }
          if (action === "replace-system") {
            var rows = listed.filter(function (item) { return item.system === system; });
            if (!rows.length) {
              st.importNote = { ok: true, text: "No stored load for " + system + " in this period." };
              paintValidationPanel(area);
              return;
            }
            st.importBusy = true;
            st.importNote = { ok: "wait", text: "Removing " + system + " for " + month + "…" };
            paintValidationPanel(area);
            var chain = Promise.resolve();
            var failed = "";
            rows.forEach(function (item) {
              chain = chain.then(function () {
                if (failed) return null;
                return removeOne(item).then(function (result) {
                  if (!result.ok) {
                    var detail = result.payload && result.payload.detail;
                    failed = typeof detail === "string" && detail ? detail : "That load could not be removed.";
                    return;
                  }
                  dropName(item.name);
                });
              });
            });
            chain.then(function () {
              st.importBusy = false;
              st.importSource = system;
              st.loadsKey = "";
              st.importNote = failed
                ? { ok: false, text: failed }
                : { ok: true, text: "Removed the " + system + " loads for " + month + ". The close month stays where it is." };
              paintValidationPanel(area);
            }).catch(function (err) {
              st.importBusy = false;
              st.importNote = { ok: false, text: String((err && err.message) || err) };
              paintValidationPanel(area);
            });
          }
        };
      });
      refreshPeriodLoads(area);
      var deckBtn = body.querySelector("#veDeckBtn");
      if (deckBtn) {
        deckBtn.onclick = function () {
          var input = body.querySelector("#veDeckFile");
          var file = input && input.files && input.files[0];
          var oid = orgId();
          if (st.deckBusy) return;
          if (!file) {
            st.deckNote = { ok: false, text: "Choose a PowerPoint template first." };
            paintValidationPanel(area);
            return;
          }
          if (!oid) {
            st.deckNote = { ok: false, text: "No organization is loaded." };
            paintValidationPanel(area);
            return;
          }
          st.deckBusy = true;
          st.deckNote = { ok: "wait", text: "Storing " + file.name + "…" };
          paintValidationPanel(area);
          var fd = new FormData();
          fd.append("organization_id", oid);
          fd.append("file", file);
          fetch(apiBase() + "/board-platform/slide-template", { method: "POST", credentials: "include", body: fd })
            .then(function (res) {
              return res.json().then(function (payload) { return { ok: res.ok, payload: payload }; });
            })
            .then(function (result) {
              st.deckBusy = false;
              if (!result.ok) {
                var detail = result.payload && result.payload.detail;
                st.deckNote = { ok: false, text: typeof detail === "string" && detail ? detail : "That deck could not be stored." };
                paintValidationPanel(area);
                return;
              }
              st.slideDeck = result.payload;
              st.deckNote = { ok: true, text: "Stored " + (result.payload.filename || file.name) + "." };
              paintValidationPanel(area);
            })
            .catch(function (err) {
              st.deckBusy = false;
              st.deckNote = { ok: false, text: String((err && err.message) || err) };
              paintValidationPanel(area);
            });
        };
      }
      if (!st.slideDeck && !st.deckBusy && !st.slideDeckLoading) {
        st.slideDeckLoading = true;
        loadSlideDeck(area).then(function () {
          st.slideDeckLoading = false;
          if (st.panel === "import") paintValidationPanel(area);
        });
      }
      return;
    }
    if (st.panel === "commentary") {
      body.innerHTML = renderCommentaryHtml();
      return;
    }
    if (st.panel === "tables") {
      body.innerHTML = renderTablesHtml(st);
      if (!st._tablesOutlookPainted) {
        ensureCalculatedOutlook(area).then(function (ok) {
          if (!ok || st.panel !== "tables") return;
          st._tablesOutlookPainted = true;
          if (!st.importNote && calculatedActual()) {
            var month = selectedPeriod(st, st.books) || closeMonth();
            st.importNote = {
              ok: true,
              text: "Showing last built results for " + month + ". Rebuild only if imports or maps changed.",
            };
          }
          paintValidationPanel(area);
        });
      }
      var buildBtn = body.querySelector("#veBuildStatements");
      if (buildBtn) {
        buildBtn.onclick = function () {
          if (st.importBusy) return;
          var buildMonth = selectedPeriod(st, st.books);
          if (!/^\d{4}-\d{2}$/.test(buildMonth)) {
            st.importNote = { ok: false, text: "Choose a period first." };
            paintValidationPanel(area);
            return;
          }
          var rows = calculatedRows();
          st.buildToken = (st.buildToken || 0) + 1;
          var token = st.buildToken;
          st.importBusy = true;
          st._tablesOutlookPainted = true;
          st.tableBuild = { month: buildMonth, phase: "running", revealed: 0 };
          st.importNote = { ok: "wait", text: "Building the statements for " + buildMonth + "…" };
          paintValidationPanel(area);
          refreshCalculatedOutlook({ compile: true, asOfPeriod: buildMonth }).then(function (data) {
            if (st.buildToken !== token) return;
            if (!data) {
              st.importBusy = false;
              st.tableBuild = null;
              st.importNote = { ok: false, text: "The statements did not build." };
              paintValidationPanel(area);
              return;
            }
            function reveal() {
              if (st.buildToken !== token) return;
              var build = st.tableBuild;
              if (!build || build.month !== buildMonth) return;
              build.revealed = (build.revealed || 0) + 1;
              var finished = rows[build.revealed - 1];
              if (build.revealed >= rows.length) {
                build.phase = "done";
                st.importBusy = false;
                var actual = calculatedActual();
                var isRow = actual && actual.is && actual.is[buildMonth];
                var bsRow = actual && actual.bs && actual.bs[buildMonth];
                var cfsRow = actual && actual.cfs && actual.cfs[buildMonth];
                var hasJournals = !!(
                  (isRow && (isRow.revenue != null || isRow.net_income != null)) ||
                  (bsRow && bsRow.cash != null) ||
                  (cfsRow && (cfsRow.ending_cash != null || cfsRow.end_cash != null))
                );
                st.importNote = hasJournals
                  ? { ok: true, text: "Statements built for " + buildMonth + "." }
                  : { ok: false, text: buildMonth + " has no journals in the general ledger. The statements were not built for this month." };
              } else {
                st.importNote = {
                  ok: "wait",
                  text: "Built " + build.revealed + " of " + rows.length + (finished ? " · " + finished.name : "") + ".",
                };
              }
              if (st.panel === "tables") paintValidationPanel(area);
              if (build.phase !== "done") global.setTimeout(reveal, 180);
            }
            reveal();
          });
        };
      }
      return;
    }
    if (st.panel === "ties") {
      renderTiesPanel(body);
      Array.prototype.forEach.call(body.querySelectorAll("button[data-go]"), function (btn) {
        btn.onclick = function () {
          st.panel = btn.getAttribute("data-go");
          st.tieNote = btn.getAttribute("data-how") || "";
          var nav = area.querySelector("#veBoardNav");
          if (nav) {
            Array.prototype.forEach.call(nav.querySelectorAll("button[data-panel]"), function (b) {
              b.classList.toggle("on", b.getAttribute("data-panel") === st.panel);
            });
          }
          paintValidationPanel(area);
        };
      });
      return;
    }
    if (st.panel === "mapping" || st.panel === "reporting") {
      body.innerHTML =
        renderMappingHtml(st.status, st.tieNote) + (st.panel === "reporting" ? renderAlignHtml(st.status, st) : "");
      Array.prototype.forEach.call(body.querySelectorAll(".ve-map-btn"), function (btn) {
        btn.onclick = function () {
          var id = btn.getAttribute("data-acct");
          var sel = body.querySelector('select.ve-map-sel[data-acct="' + id + '"]');
          var line = sel && sel.value;
          if (!line) return;
          var acctNum = btn.getAttribute("data-acct-num") || id;
          var name = btn.getAttribute("data-name") || id;
          var amount = money(btn.getAttribute("data-amount"));
          var ok = global.confirm(
            "Map this GL account?\n\n" +
              "Account: " +
              acctNum +
              " — " +
              name +
              "\nAmount: " +
              amount +
              "\nManagement line: " +
              line +
              "\n\nThis changes how the account rolls into Board statements. You can Undo map afterward."
          );
          if (!ok) return;
          btn.disabled = true;
          postMapAccount(id, line, "FP&A Owner")
            .then(function (next) {
              st.status = next;
              paintValidationPanel(area);
            })
            .catch(function (err) {
              alert(String(err.message || err));
              btn.disabled = false;
            });
        };
      });
      Array.prototype.forEach.call(body.querySelectorAll(".ve-unmap-btn"), function (btn) {
        btn.onclick = function () {
          var id = btn.getAttribute("data-acct");
          var acctNum = btn.getAttribute("data-acct-num") || id;
          var name = btn.getAttribute("data-name") || id;
          var mappedTo = btn.getAttribute("data-mapped-to") || "";
          var ok = global.confirm(
            "Undo this mapping and re-open the queue item?\n\n" +
              "Account: " +
              acctNum +
              " — " +
              name +
              (mappedTo ? "\nCurrently mapped to: " + mappedTo : "")
          );
          if (!ok) return;
          btn.disabled = true;
          postUnmapAccount(id, "FP&A Owner")
            .then(function (next) {
              st.status = next;
              paintValidationPanel(area);
            })
            .catch(function (err) {
              alert(String(err.message || err));
              btn.disabled = false;
            });
        };
      });
      if (st.panel !== "reporting") return;
    }
    if (st.panel === "freeze" || st.panel === "align" || st.panel === "reporting") {
      if (st.panel === "freeze") body.innerHTML = renderFreezeHtml(st);
      if (st.panel === "align") body.innerHTML = renderAlignHtml(st.status, st);
      var refreezeBtn = body.querySelector("#veRefreezeBtn");
      if (refreezeBtn) {
        refreezeBtn.onclick = function () {
          var stopping = freezePackState(st).rebuildBusy || !!st.freezeBusy;
          if (stopping) {
            st.freezeNote = "Stopping the dataset. It stays stopped until you start it again.";
            paintValidationPanel(area);
            var watch = st._freezeWatch;
            if (watch) {
              clearInterval(watch);
              st._freezeWatch = null;
            }
            st.freezeHeld = true;
            postFreezeStop()
              .then(function (next) {
                st.status = next;
                st.freezeBusy = false;
                st.hydrateBusy = false;
                st.freezeHeld = true;
                st.freezeNote = "Stopped. The last finished pack is unchanged. Start freeze pack when the books are loaded.";
                paintValidationPanel(area);
              })
              .catch(function (err) {
                st.freezeNote = String((err && err.message) || err);
                paintValidationPanel(area);
              });
            return;
          }
          var startingHeld = !!st.freezeHeld;
          st.freezeHeld = false;
          st.freezeBusy = true;
          st.freezeNote = startingHeld ? "Starting the freeze pack." : "Starting dataset update…";
          paintValidationPanel(area);
          var beforeBuilt = st.status && st.status.freeze_built_at;
          postRefreeze(startingHeld ? { force: true } : undefined)
            .then(function (next) {
              st.status = next;
              var pack = freezePackState(st);
              if (pack.rebuildBusy) {
                st.freezeBusy = true;
                st.freezeNote = pack.detail;
                paintValidationPanel(area);
                watchFreezeRebuild(area);
                return;
              }
              st.freezeBusy = false;
              st.freezeNote = pack.ready
                ? "Dataset ready. " + (next && next.freeze_rebuild && next.freeze_rebuild.stamped
                    ? "Stamped the current pack — no rebuild needed."
                    : "Line reviews were cleared because the amounts changed. The wording stays.")
                : pack.detail;
              paintValidationPanel(area);
            })
            .catch(function (err) {
              st.freezeBusy = false;
              st.freezeNote = String((err && err.message) || err);
              paintValidationPanel(area);
              fetchValidationStatus().then(function (next) {
                if (!next || (next.as_of_period && next.as_of_period !== closeMonth())) return;
                st.status = next;
                if (next.freeze_built_at && next.freeze_built_at !== beforeBuilt) {
                  st.freezeNote = "Dataset updated from the current books. Line reviews were cleared because the amounts changed. The wording stays.";
                }
                paintValidationPanel(area);
              });
            });
        };
      }
      var allowBtn = body.querySelector("#veAllowBtn");
      if (allowBtn) {
        allowBtn.onclick = function () {
          var who = ((body.querySelector("#veAllowBy") || {}).value || "").trim();
          if (!who) {
            alert("Enter the final reviewer.");
            return;
          }
          allowBtn.disabled = true;
          postAllow(who, "Finalize month")
            .then(function (next) {
              st.status = next;
              paintValidationPanel(area);
              refreshValidatedStamp();
            })
            .catch(function (err) {
              var msg = String(err.message || err);
              if (msg.indexOf("commentary_review_open") >= 0) {
                msg = "Commentary still has lines that need a check.";
              }
              alert(msg);
              allowBtn.disabled = false;
            });
        };
      }
      var uncloseBtn = body.querySelector("#veUncloseBtn");
      if (uncloseBtn) {
        uncloseBtn.onclick = function () {
          var who = ((body.querySelector("#veAllowBy") || {}).value || "").trim() || "owner";
          uncloseBtn.disabled = true;
          postUnclose(who)
            .then(function (next) {
              st.status = next;
              paintValidationPanel(area);
              refreshValidatedStamp();
            })
            .catch(function (err) {
              alert(String((err && err.message) || err));
              uncloseBtn.disabled = false;
            });
        };
      }
      // Resume below after panel wiring.
    }
    // Hard refresh lands on Import — still rejoin an in-flight hydrate.
    if (freezePackState(st).rebuildBusy) {
      st.freezeBusy = true;
      if (!st.freezeNote) st.freezeNote = freezePackState(st).detail;
      watchFreezeRebuild(area);
    }
  }

  /** Mapping and Finalize for the Reporting Engine. The month story sits above this. */
  function renderReportingClose(area) {
    if (!area) return;
    global.SMPL_VALIDATION_ENGINE = true;
    setOwnerMode(true);
    var st = veState(area);
    st.panel = "reporting";
    area.innerHTML = '<div id="veBoardBody"></div>';
    paintValidationPanel(area);
    fetchValidationStatus({ seedDemoQueue: true }).then(function (s) {
      st.status = s || global.SMPL_VALIDATION_STATUS;
      paintValidationPanel(area);
      return syncMappingFromGl();
    }).then(function (next) {
      if (!next) return;
      st.status = next;
      paintValidationPanel(area);
    });
  }

  /** Full Validation Engine inside Board chrome (owner workshop). */
  function renderValidationEngine(area) {
    if (!area) return;
    if (global.SMPL_REPORTING_ENGINE) {
      renderReportingClose(area);
      return;
    }
    global.SMPL_VALIDATION_ENGINE = true;
    setOwnerMode(true);
    var st = veState(area);
    if (st.panel === "status") st.panel = "align";
    area.innerHTML =
      '<div class="slide" style="padding:20px 24px 32px">' +
      '<div class="slide-title">' +
      (global.SMPL_REPORTING_ENGINE ? "Finalize" : "Close Engine") +
      "</div>" +
      '<div class="slide-sub">' +
      (global.SMPL_REPORTING_ENGINE
        ? "Map this month’s new accounts, finish the commentary checks, then finalize. The Board Platform reads Prelim until then, and Final after."
        : "Import the month, map the accounts, update the tables, tie it out, freeze the pack, review the commentary, then approve.") +
      "</div>" +
      '<div class="subnav" id="veBoardNav">' +
      '<button type="button" class="snav-btn' + (st.panel === "import" ? " on" : "") + '" data-panel="import">1 · Import</button>' +
      '<button type="button" class="snav-btn' + (st.panel === "mapping" ? " on" : "") + '" data-panel="mapping">2 · Mapping</button>' +
      '<button type="button" class="snav-btn' + (st.panel === "tables" ? " on" : "") + '" data-panel="tables">3 · Table Update</button>' +
      '<button type="button" class="snav-btn' + (st.panel === "ties" ? " on" : "") + '" data-panel="ties">4 · Tie-out</button>' +
      '<button type="button" class="snav-btn' + (st.panel === "freeze" ? " on" : "") + '" data-panel="freeze">5 · Freeze pack</button>' +
      '<button type="button" class="snav-btn' + (st.panel === "commentary" ? " on" : "") + '" data-panel="commentary">6 · Commentary reviewed</button>' +
      '<button type="button" class="snav-btn' + (st.panel === "align" ? " on" : "") + '" data-panel="align">7 · Approval</button>' +
      "</div>" +
      '<div id="veBoardBody" style="margin-top:8px"></div>' +
      "</div>";
    var nav = area.querySelector("#veBoardNav");
    if (nav) {
      nav.addEventListener("click", function (ev) {
        var btn = ev.target.closest("button[data-panel]");
        if (!btn) return;
        st.panel = btn.getAttribute("data-panel");
        Array.prototype.forEach.call(nav.querySelectorAll("button[data-panel]"), function (b) {
          b.classList.toggle("on", b === btn);
        });
        paintValidationPanel(area);
        if (st.panel === "mapping") {
          syncMappingFromGl().then(function (next) {
            if (!next) return;
            st.status = next;
            paintValidationPanel(area);
          });
        }
      });
    }
    paintValidationPanel(area);
    fetchValidationStatus({ seedDemoQueue: true }).then(function (s) {
      st.status = s || global.SMPL_VALIDATION_STATUS;
      paintValidationPanel(area);
    });
    loadCloseBooks(area);
    // Soft-load statements so Table Update keeps Built/Ties after refresh.
    ensureCalculatedOutlook(area);
  }

  /** Legacy Continuity tab renderer — opens full Validation Engine panels. */
  function renderContinuity(area) {
    renderValidationEngine(area);
  }

  function ensureDrawer() {
    var el = document.getElementById(DRAWER_ID);
    if (el) return el;
    el = document.createElement("aside");
    el.id = DRAWER_ID;
    el.className = "smpl-cite-drawer";
    el.setAttribute("aria-hidden", "true");
    el.innerHTML =
      '<div class="smpl-cite-head"><strong>Cite to source</strong>' +
      '<button type="button" class="smpl-cite-close" aria-label="Close">&times;</button></div>' +
      '<div class="smpl-cite-body" id="smpl-cite-body"></div>';
    document.body.appendChild(el);
    el.querySelector(".smpl-cite-close").onclick = closeCiteDrawer;
    return el;
  }

  function closeCiteDrawer() {
    var el = document.getElementById(DRAWER_ID);
    if (!el) return;
    el.classList.remove("open");
    el.setAttribute("aria-hidden", "true");
  }

  function openCiteDrawer(detail) {
    if (!isOwnerMode() && !isValidationEnginePage()) return;
    ensureDrawer();
    var body = document.getElementById("smpl-cite-body");
    var el = document.getElementById(DRAWER_ID);
    if (!body || !el) return;
    var rec = detail.record || {};
    body.innerHTML =
      '<div class="smpl-cite-value">' +
      esc(detail.displayValue || rec.value || "—") +
      "</div>" +
      '<div class="smpl-cont-grid">' +
      row("Metric", detail.metric || rec.field || "—") +
      row("Period", detail.period || rec.period || closeMonth()) +
      row("Scenario", detail.scenario || rec.series_kind || "Actual") +
      row("Source type", rec.source_type || "—") +
      row("Table.column", rec.table && rec.column ? rec.table + "." + rec.column : rec.path || "—") +
      row("Formula", rec.formula || rec.formula_id || "—") +
      row("Org", rec.org_id || "—") +
      row("Loaded at", rec.loaded_at || "—") +
      row("Final", rec.is_final == null ? "—" : String(rec.is_final)) +
      "</div>" +
      '<p class="smpl-cite-note">Owner cite-to-calc. AI narrates from _sources — it does not invent the dollars.</p>';
    el.classList.add("open");
    el.setAttribute("aria-hidden", "false");
  }

  function resolveRecord(metric, period) {
    if (global.SMPLProvenance && typeof global.SMPLProvenance.resolveRecord === "function") {
      return global.SMPLProvenance.resolveRecord(metric, period) || {};
    }
    return {};
  }

  function onCiteClick(ev) {
    if (!isOwnerMode() && !isValidationEnginePage()) return;
    var t = ev.target;
    if (!t || !t.closest) return;
    var val = t.closest("[data-source], [data-metric].kpi-val, .kpi-val[data-metric]");
    if (!val) {
      var kpi = t.closest(".kpi");
      if (kpi) val = kpi.querySelector(".kpi-val[data-source], .kpi-val[data-metric]");
    }
    if (!val) return;
    if (t.closest("button, a, .nav-btn")) return;
    var metric = val.getAttribute("data-metric");
    if (!metric) return;
    ev.preventDefault();
    ev.stopPropagation();
    var period = val.getAttribute("data-period") || closeMonth();
    openCiteDrawer({
      metric: metric,
      period: period,
      displayValue: (val.textContent || "").trim(),
      sourceTag: val.getAttribute("data-source") || "",
      record: resolveRecord(metric, period),
      scenario: "Actual",
    });
  }

  function downloadStoredEvidenceHtml() {
    var pack = getEvidencePack();
    if (!pack || !pack.html) return;
    var blob = new Blob([pack.html], { type: "text/html;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = "smpl_evidence_pack_" + (pack.as_of_period || closeMonth()) + ".html";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 2000);
  }

  var _statusEpoch = 0;

  function syncMappingFromGl() {
    var oid = orgId();
    var period = closeMonth();
    if (!oid || !/^\d{4}-\d{2}$/.test(String(period || ""))) return Promise.resolve(null);
    var url =
      apiBase() +
      "/validation-engine/mapping/sync-from-gl?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(period);
    return fetch(url, { method: "POST", credentials: "include", cache: "no-store" })
      .then(function (r) {
        return r.ok ? r.json() : null;
      })
      .then(function (data) {
        if (data) {
          global.SMPL_VALIDATION_STATUS = data;
          refreshValidatedStamp();
        }
        return data;
      })
      .catch(function () {
        return null;
      });
  }

  function fetchValidationStatus(opts) {
    opts = opts || {};
    var oid = orgId();
    var period = closeMonth();
    if (!oid) {
      // The iframe often boots before the parent hands over the company.
      // Asking once and giving up left Board and Reporting on Prelim.
      if (opts._orgWait) return Promise.resolve(null);
      var wait =
        global.SMPLOutlook && typeof global.SMPLOutlook.resolveOrgId === "function"
          ? global.SMPLOutlook.resolveOrgId({ waitForParent: true, parentWaitMs: 4000 })
          : Promise.resolve(null);
      return Promise.resolve(wait).then(function (id) {
        if (id) global.SMPL_ORG_ID = id;
        return fetchValidationStatus({
          seedDemoQueue: !!opts.seedDemoQueue,
          syncFromGl: !!opts.syncFromGl,
          _orgWait: true,
        });
      });
    }
    if (!/^\d{4}-\d{2}$/.test(String(period || ""))) return Promise.resolve(null);
    var url =
      apiBase() +
      "/validation-engine/status?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(period) +
      (opts.seedDemoQueue ? "&seed_demo_queue=true" : "") +
      (opts.syncFromGl ? "&sync_from_gl=true" : "&sync_from_gl=false");
    var requested = period;
    var token = ++_statusEpoch;
    return fetch(url, { credentials: "include", cache: "no-store" })
      .then(function (r) {
        return r.ok ? r.json() : null;
      })
      .then(function (data) {
        if (token !== _statusEpoch || closeMonth() !== requested) return data;
        if (data) {
          global.SMPL_VALIDATION_STATUS = data;
          refreshValidatedStamp();
          var host = validationHost();
          if (global.SMPL_VALIDATION_ENGINE && host && host._veState && (!data.as_of_period || data.as_of_period === closeMonth())) {
            host._veState.status = data;
            paintValidationPanel(host);
          }
        }
        return data;
      })
      .catch(function () {
        return null;
      });
  }

  var FREEZE_POLL_MS = 3000;
  var FREEZE_POLL_MAX_MS = 30 * 60 * 1000;

  function delayMs(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  function pollFreezeRebuild(beforeBuilt) {
    var started = Date.now();
    function once() {
      if (Date.now() - started > FREEZE_POLL_MAX_MS) {
        return Promise.reject(
          new Error(
            "Dataset update is still running after 30 minutes. Check status again or contact ops."
          )
        );
      }
      return fetchValidationStatus().then(function (next) {
        if (!next) {
          return delayMs(FREEZE_POLL_MS).then(once);
        }
        var rebuild = next.freeze_rebuild || {};
        if (rebuild.status === "failed") {
          return Promise.reject(
            new Error(rebuild.error || "The dataset could not be updated.")
          );
        }
        var built = next.freeze_built_at;
        var advanced = !!(built && built !== beforeBuilt);
        if (
          advanced &&
          (next.freeze_status === "COMPLETE" || next.freeze_status === "STALE")
        ) {
          refreshValidatedStamp();
          notePublication();
          return next;
        }
        if (rebuild.status === "idle") {
          if (Date.now() - started < 15000) {
            return delayMs(FREEZE_POLL_MS).then(once);
          }
          return Promise.reject(
            new Error(
              "The dataset update finished without a new pack. Try Update dataset again."
            )
          );
        }
        return delayMs(FREEZE_POLL_MS).then(once);
      });
    }
    return once();
  }

  function watchFreezeRebuild(area) {
    var st = veState(area);
    if (st._freezeWatch) return;
    // Completion is a new COMPLETE pack, not only freeze_rebuild=idle — sticky
    // "running" flags were leaving Step 5 on Building until a hard refresh.
    var beforeBuilt = st.status && st.status.freeze_built_at;
    st._freezeWatch = setInterval(function () {
      fetchValidationStatus().then(function (next) {
        if (!next || (next.as_of_period && next.as_of_period !== closeMonth())) return;
        st.status = next;
        var rebuild = next.freeze_rebuild || {};
        var advanced = !!(next.freeze_built_at && next.freeze_built_at !== beforeBuilt);
        var packLanded =
          advanced &&
          (next.freeze_status === "COMPLETE" || next.freeze_status === "STALE");
        var apiBusy =
          !packLanded &&
          (rebuild.status === "queued" || rebuild.status === "running");
        if (!apiBusy) {
          clearInterval(st._freezeWatch);
          st._freezeWatch = null;
          st.freezeBusy = false;
          st.hydrateBusy = false;
        } else {
          st.freezeBusy = true;
        }
        var pack = freezePackState(st);
        if (!apiBusy) {
          if (pack.ready || packLanded) {
            st.freezeNote = "Dataset is Ready.";
            st.hydrateNote = { ok: true, text: "Freeze pack is Ready." };
          } else if (pack.failed) {
            st.freezeNote = pack.detail;
            st.hydrateNote = { ok: false, text: pack.detail };
          }
        } else {
          st.freezeNote = pack.detail;
        }
        // Always repaint Freeze/Import; also refresh the nav label elsewhere.
        if (st.panel === "freeze" || st.panel === "import") {
          paintValidationPanel(area);
        } else {
          var freezeNavBtn = area.querySelector('#veBoardNav button[data-panel="freeze"]');
          if (freezeNavBtn) {
            freezeNavBtn.textContent =
              pack.ready || packLanded
                ? "5 · Freeze pack ✓"
                : pack.rebuildBusy
                  ? "5 · Freeze pack…"
                  : "5 · Freeze pack";
          }
        }
      });
    }, FREEZE_POLL_MS);
  }

  function postFreezeStop() {
    var oid = orgId();
    if (!oid) return Promise.reject(new Error("No organization is loaded."));
    var url =
      apiBase() +
      "/validation-engine/freeze/stop?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(closeMonth());
    return fetch(url, { method: "POST", credentials: "include", cache: "no-store" }).then(function (response) {
      return response.text().then(function (raw) {
        var body = {};
        if (raw) {
          try {
            body = JSON.parse(raw);
          } catch (err) {
            throw new Error(String(raw).replace(/\s+/g, " ").slice(0, 180));
          }
        }
        if (!response.ok) {
          var detail = body && body.detail;
          throw new Error(typeof detail === "string" && detail ? detail : "The dataset could not be stopped.");
        }
        global.SMPL_VALIDATION_STATUS = body;
        return body;
      });
    });
  }

  function postRefreeze(opts) {
    opts = opts || {};
    var oid = orgId();
    if (!oid) return Promise.reject(new Error("No organization is loaded."));
    var current = closeStatus(global.SMPL_VALIDATION_STATUS);
    if (current && (current.allowed || (current.monthly_align && current.monthly_align.allow))) {
      return Promise.reject(new Error("This month is finalized. Unclose it before updating the dataset."));
    }
    var beforeBuilt = current && current.freeze_built_at;
    var url =
      apiBase() +
      "/validation-engine/freeze?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(closeMonth()) +
      (opts.force ? "&force=true" : "");
    return fetch(url, { method: "POST", credentials: "include", cache: "no-store" }).then(function (response) {
      return response.text().then(function (raw) {
        var body = {};
        if (raw) {
          try {
            body = JSON.parse(raw);
          } catch (err) {
            throw new Error(String(raw).replace(/\s+/g, " ").slice(0, 180));
          }
        }
        if (!response.ok) {
          var detail = body && body.detail;
          throw new Error(typeof detail === "string" && detail ? detail : "The dataset could not be updated.");
        }
        global.SMPL_VALIDATION_STATUS = body;
        var rebuild = body.freeze_rebuild || {};
        // Fresh COMPLETE pack was stamped — no wait.
        if (
          response.status === 200 ||
          rebuild.stamped ||
          (rebuild.status === "idle" &&
            body.freeze_status === "COMPLETE" &&
            body.freeze_built_at &&
            body.freeze_built_at === beforeBuilt)
        ) {
          refreshValidatedStamp();
          notePublication();
          return body;
        }
        if (
          response.status === 202 ||
          rebuild.status === "queued" ||
          rebuild.status === "running"
        ) {
          // Import "done loading" kicks off hydrate without blocking the panel.
          if (opts.wait === false) {
            refreshValidatedStamp();
            return body;
          }
          return pollFreezeRebuild(beforeBuilt);
        }
        refreshValidatedStamp();
        notePublication();
        return body;
      });
    });
  }

  function postAllow(allowedBy, notes) {
    var oid = orgId();
    if (!oid) return Promise.reject(new Error("no_org"));
    var month = closeMonth();
    var picked = global.SMPLOutlook && typeof global.SMPLOutlook.planParams === "function" ? global.SMPLOutlook.planParams() : null;
    var plans = picked && {
      forecast_version_id: picked.forecast_version_id || null,
      budget_version_id: picked.budget_version_id || null,
    };
    var url =
      apiBase() +
      "/validation-engine/allow?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(closeMonth());
    return fetch(url, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allowed_by: allowedBy || "owner", notes: notes || null, plans: plans }),
    }).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok && body.detail === "plan_not_loaded") throw new Error("The forecast or budget picked is not loaded. Pick another version, then finalize.");
        if (!r.ok) throw new Error(body.detail || body.message || "allow_failed");
        if (plans && global.SMPLOutlook.holdOwnPicks) global.SMPLOutlook.holdOwnPicks(month);
        global.SMPL_VALIDATION_STATUS = body;
        refreshValidatedStamp();
        notePublication();
        return body;
      });
    });
  }

  function postUnclose(revokedBy) {
    var oid = orgId();
    if (!oid) return Promise.reject(new Error("no_org"));
    var url =
      apiBase() +
      "/validation-engine/revoke-allow?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(closeMonth());
    return fetch(url, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ revoked_by: revokedBy || "owner" }),
    }).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok) throw new Error(body.detail || body.message || "unclose_failed");
        global.SMPL_VALIDATION_STATUS = body;
        refreshValidatedStamp();
        notePublication();
        return body;
      });
    });
  }

  function postMapAccount(accountId, mappedTo, mappedBy) {
    var oid = orgId();
    if (!oid) return Promise.reject(new Error("no_org"));
    var url =
      apiBase() +
      "/validation-engine/mapping/map?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(closeMonth());
    return fetch(url, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account_id: accountId,
        mapped_to: mappedTo,
        mapped_by: mappedBy || "owner",
      }),
    }).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok) throw new Error(body.detail || "map_failed");
        global.SMPL_VALIDATION_STATUS = body;
        refreshValidatedStamp();
        notePublication();
        return body;
      });
    });
  }

  function postUnmapAccount(accountId, unmappedBy) {
    var oid = orgId();
    if (!oid) return Promise.reject(new Error("no_org"));
    var url =
      apiBase() +
      "/validation-engine/mapping/unmap?organization_id=" +
      encodeURIComponent(oid) +
      "&as_of_period=" +
      encodeURIComponent(closeMonth());
    return fetch(url, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account_id: accountId,
        unmapped_by: unmappedBy || "owner",
      }),
    }).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok) throw new Error(body.detail || "unmap_failed");
        global.SMPL_VALIDATION_STATUS = body;
        refreshValidatedStamp();
        notePublication();
        return body;
      });
    });
  }

  function install() {
    if (typeof document === "undefined") return;
    function boot() {
      var q = (global.location && global.location.search) || "";
      if (/[?&]owner=1(?:&|$)/.test(q)) setOwnerMode(true);
      if (!isValidationEnginePage()) ensureValidatedStamp();
      refreshValidatedStamp();
      fetchValidationStatus();
      global.addEventListener("storage", function (ev) {
        if (ev.key === PUB_KEY) fetchValidationStatus();
      });
      global.addEventListener("smpl-close-adopting", function () {
        if (global.SMPL_VALIDATION_STATUS && global.SMPL_VALIDATION_STATUS.as_of_period && global.SMPL_VALIDATION_STATUS.as_of_period !== closeMonth()) {
          global.SMPL_VALIDATION_STATUS = null;
        }
        if (!global.SMPL_VALIDATION_ENGINE) return;
        var host = validationHost();
        if (!host || !host._veState) return;
        if (host._veState.status && host._veState.status.as_of_period && host._veState.status.as_of_period !== closeMonth()) {
          host._veState.status = null;
        }
        paintValidationPanel(host);
      });
      if (isOwnerMode() || isValidationEnginePage()) {
        ensureDrawer();
        document.addEventListener("click", onCiteClick, true);
      }
      document.addEventListener("keydown", function (ev) {
        if (ev.ctrlKey && ev.shiftKey && (ev.key === "V" || ev.key === "v")) {
          setOwnerMode(!isOwnerMode());
          ensureDrawer();
          if (isOwnerMode()) document.addEventListener("click", onCiteClick, true);
          refreshValidatedStamp();
        }
      });
      setInterval(refreshValidatedStamp, 20000);
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", boot);
    } else {
      boot();
    }
  }

  global.SMPLContinuity = {
    renderContinuity: renderContinuity,
    renderValidationEngine: renderValidationEngine,
    renderReportingClose: renderReportingClose,
    renderTiesPanel: renderTiesPanel,
    refreshTrustStrip: refreshTrustStrip,
    refreshValidatedStamp: refreshValidatedStamp,
    openContinuityTab: openContinuityTab,
    openValidationView: openValidationView,
    openCiteDrawer: openCiteDrawer,
    closeCiteDrawer: closeCiteDrawer,
    saveEvidencePack: saveEvidencePack,
    getEvidencePack: getEvidencePack,
    renderFreezeHtml: renderFreezeHtml,
    downloadStoredEvidenceHtml: downloadStoredEvidenceHtml,
    trustSummary: trustSummary,
    fetchValidationStatus: fetchValidationStatus,
    syncMappingFromGl: syncMappingFromGl,
    postAllow: postAllow,
    postUnclose: postUnclose,
    renderAlignHtml: renderAlignHtml,
    postRefreeze: postRefreeze,
    datasetBuilt: datasetBuilt,
    mappingAccountsMapped: mappingAccountsMapped,
    renderMappingHtml: renderMappingHtml,
    postMapAccount: postMapAccount,
    postUnmapAccount: postUnmapAccount,
    tieClearance: tieClearance,
    isOwnerMode: isOwnerMode,
    setOwnerMode: setOwnerMode,
    validationHref: validationHref,
    reportingHref: reportingHref,
    publicationLabel: publicationLabel,
    install: install,
  };

  install();
})(typeof window !== "undefined" ? window : globalThis);
