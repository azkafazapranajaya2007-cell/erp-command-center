let parChart = null;
let latestSnapshot = null;
let isStaticSandbox = false;

const RBAC_KEYS = {
  CONTROLLER: "ctrl-exec-2026",
  OPERATOR: "op-demo-2026"
};

function getSelectedRole() {
  const sel = document.getElementById("rbac-role-select");
  return sel ? sel.value : "CONTROLLER";
}

function getAuthHeaders(extra) {
  const role = getSelectedRole();
  const base = { "X-API-Key": RBAC_KEYS[role] || RBAC_KEYS.CONTROLLER };
  return Object.assign(base, extra || {});
}

function formatIDR(val) {
  const num = Math.round(Number(val || 0));
  const sign = num < 0 ? "-" : "";
  return sign + "Rp " + Math.abs(num).toLocaleString("en-US");
}

function localizeEngineNote(text) {
  let out = String(text || "");
  const replacements = [
    ["TIDAK TERALOKASI (Anggaran Modal Kerja Habis)", "UNALLOCATED (Working Capital Exhausted)"],
    ["DITAHAN (Zona RED / Margin Negatif - Cegah Pembakaran Kas)", "HELD (RED Zone / Negative Margin — Cash Burn Prevention)"],
    ["OPTIMAL PARSIAL", "PARTIAL OPTIMAL"],
    ["OPTIMAL PENUH", "FULL OPTIMAL"],
    ["Terbatas Anggaran Kas", "Constrained by Working Capital"],
    ["Kritis (peluang rugi", "Critical (loss probability"],
    ["Harga ditahan di", "Price held at"],
    ["butuh persetujuan manajemen untuk naik ke", "requires management sign-off to raise floor to"],
    ["Waspada (peluang rugi", "Warning (loss probability"],
    ["Aman (peluang rugi", "Healthy (loss probability"],
    ["unit -", "units —"]
  ];
  replacements.forEach(function (pair) {
    out = out.split(pair[0]).join(pair[1]);
  });
  return out;
}

function showToast(message, type) {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const toast = document.createElement("div");
  let colorCls = "bg-white text-slate-900 border-slate-300";
  if (type === "success") colorCls = "bg-slate-900 text-white border-slate-800";
  if (type === "error") colorCls = "bg-rose-600 text-white border-rose-700";

  toast.className = "pointer-events-auto px-3.5 py-2.5 rounded border text-xs font-medium shadow-md transition-opacity duration-300 " + colorCls;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(function () {
    toast.style.opacity = "0";
    setTimeout(function () { toast.remove(); }, 300);
  }, 3500);
}

function parseZone(zoneStr) {
  const raw = String(zoneStr || "");
  if (raw.indexOf("GREEN") === 0) {
    return { short: "GREEN", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" };
  }
  if (raw.indexOf("YELLOW") === 0) {
    return { short: "YELLOW", cls: "bg-amber-50 text-amber-700 border-amber-200" };
  }
  return { short: "RED", cls: "bg-rose-50 text-rose-700 border-rose-200" };
}

/* ============================================================================
 * CLIENT-SIDE SANDBOX ENGINE (Active automatically on GitHub Pages static host)
 * ============================================================================ */
const StaticSandbox = (function () {
  let state = null;

  function buildBaseline() {
    return {
      volatilityPct: 6.25,
      sampleCount: 4,
      workingCapital: 12500000,
      netCashflow: 18400000,
      buckets: { needs: 9200000, savings: 5520000, growth: 3680000 },
      skus: [
        { sku: "SKU-001", name: "Arabica Roast Signature 250g", price: 18000, unitCost: 13200, maxDemand: 420 },
        { sku: "SKU-002", name: "Cold Brew Concentrate 1L", price: 32000, unitCost: 19500, maxDemand: 280 },
        { sku: "SKU-003", name: "Drip Filter Box (10 Sachets)", price: 24000, unitCost: 15800, maxDemand: 310 }
      ],
      tickets: [],
      dismissedSkus: {},
      nextTicketId: 101,
      audits: [
        { invoice_number: "INV-2026-898", po_number: "PO-2026-898", billed_unit_price: 17800, effective_status: "MATCHED" },
        { invoice_number: "INV-2026-901", po_number: "PO-2026-901", billed_unit_price: 18200, effective_status: "MATCHED" }
      ],
      events: [
        {
          event_type: "system.sandbox_initialized",
          source_service: "client-control-plane",
          correlation_id: "COR-BOOT-01",
          timestamp: new Date().toISOString()
        }
      ]
    };
  }

  function computeSnapshot() {
    if (!state) state = buildBaseline();
    let remainingBudget = state.workingCapital;
    let budgetUsed = 0;
    let totalNetProfit = 0;
    const allocations = [];
    const monteCarlo = [];

    state.skus.forEach(function (s) {
      const marginPerUnit = s.price - s.unitCost;
      const volFactor = state.volatilityPct / 100.0;
      const worstUnitCost = s.unitCost * (1 + 1.65 * volFactor);
      const worstMargin = s.price - worstUnitCost;

      let zone = "GREEN";
      if (worstMargin < 0 || marginPerUnit <= 1500) {
        zone = "RED";
      } else if (worstMargin < marginPerUnit * 0.45) {
        zone = "YELLOW";
      }

      const existingTicket = state.tickets.find(function (t) { return t.sku_code === s.sku; });
      if (zone === "RED" && !existingTicket && !state.dismissedSkus[s.sku]) {
        const proposedPrice = Math.ceil((s.unitCost * 1.38) / 500) * 500;
        state.tickets.push({
          id: state.nextTicketId++,
          sku_code: s.sku,
          old_price_idr: s.price,
          proposed_price_idr: proposedPrice,
          rationale: "Critical (loss probability > 18.4% under " + state.volatilityPct.toFixed(2) + "% cost volatility). Price held at " + formatIDR(s.price) + " — requires management sign-off to raise floor to " + formatIDR(proposedPrice) + "."
        });
      }

      let allocUnits = 0;
      let note = "FULL OPTIMAL";
      if (zone === "RED") {
        allocUnits = 0;
        note = "HELD (RED Zone / Negative Margin — Cash Burn Prevention)";
      } else {
        const affordable = Math.floor(remainingBudget / s.unitCost);
        allocUnits = Math.min(s.maxDemand, Math.max(0, affordable));
        if (allocUnits < s.maxDemand) {
          note = allocUnits === 0 ? "UNALLOCATED (Working Capital Exhausted)" : "PARTIAL OPTIMAL — Constrained by Working Capital";
        }
      }

      const capUsed = allocUnits * s.unitCost;
      remainingBudget -= capUsed;
      budgetUsed += capUsed;

      const meanProfit = allocUnits * marginPerUnit;
      const var95Profit = zone === "RED"
        ? Math.round(s.maxDemand * worstMargin)
        : Math.round(allocUnits * worstMargin);
      totalNetProfit += meanProfit;

      allocations.push({
        sku: s.sku,
        name: s.name,
        decision_note: note,
        allocated_units: allocUnits,
        max_demand_units: s.maxDemand,
        working_capital_used: capUsed,
        expected_net_profit: meanProfit
      });

      monteCarlo.push({
        sku: s.sku,
        autonomous_zone: zone,
        mean_profit: meanProfit,
        var_95_profit: var95Profit
      });
    });

    return {
      liquidity: {
        authorized_working_capital: state.workingCapital,
        net_cashflow: state.netCashflow,
        bucket_totals: state.buckets
      },
      evaluation: {
        calibrated_volatility_pct: state.volatilityPct,
        volatility_sample_count: state.sampleCount,
        portfolio: {
          budget_limit: state.workingCapital,
          budget_used: budgetUsed,
          total_net_profit: totalNetProfit,
          allocations: allocations
        },
        monte_carlo: monteCarlo
      },
      pending_tickets: state.tickets.slice(),
      recent_audits: state.audits.slice(0, 8),
      event_stream: state.events.slice(0, 15)
    };
  }

  function pushEvent(type, service, corr) {
    state.events.unshift({
      event_type: type,
      source_service: service,
      correlation_id: corr || ("COR-" + Math.floor(1000 + Math.random() * 9000)),
      timestamp: new Date().toISOString()
    });
  }

  return {
    getSnapshot: function () {
      return computeSnapshot();
    },
    triggerPipeline: function () {
      if (!state) state = buildBaseline();
      pushEvent("system.pipeline_triggered", "control-plane (" + getSelectedRole() + ")");
      return computeSnapshot();
    },
    injectInvoice: function (payload) {
      if (!state) state = buildBaseline();
      const variance = Math.abs(Number(payload.price_variance_pct || 0));
      state.sampleCount += 1;
      state.volatilityPct = Number(((state.volatilityPct * (state.sampleCount - 1) + variance) / state.sampleCount).toFixed(2));
      if (variance >= 10) {
        state.skus[0].unitCost = Math.round(state.skus[0].unitCost * (1 + variance / 75));
      }
      state.audits.unshift({
        invoice_number: payload.invoice_number,
        po_number: payload.po_number,
        billed_unit_price: payload.billed_unit_price,
        effective_status: variance > 10 ? "VARIANCE_FLAGGED" : "MATCHED"
      });
      pushEvent("procurement.invoice_approved", "procure-match");
      pushEvent("risk.evaluation_completed", "margin-pulse");
      return computeSnapshot();
    },
    resolveTicket: function (ticketId, decision) {
      if (getSelectedRole() !== "CONTROLLER") {
        throw new Error("403 Forbidden: CONTROLLER role required to resolve RED-zone tickets.");
      }
      const idx = state.tickets.findIndex(function (t) { return String(t.id) === String(ticketId); });
      if (idx === -1) throw new Error("Ticket not found.");
      const ticket = state.tickets[idx];
      state.tickets.splice(idx, 1);

      if (decision === "APPROVE") {
        const sku = state.skus.find(function (s) { return s.sku === ticket.sku_code; });
        if (sku) sku.price = ticket.proposed_price_idr;
        pushEvent("governance.ticket_approved", "controller-rbac");
      } else {
        state.dismissedSkus[ticket.sku_code] = true;
        pushEvent("governance.ticket_rejected", "controller-rbac");
      }
      return computeSnapshot();
    },
    reset: function () {
      if (getSelectedRole() !== "CONTROLLER") {
        throw new Error("403 Forbidden: CONTROLLER role required to reset sandbox.");
      }
      state = buildBaseline();
      pushEvent("system.sandbox_reset", "controller-rbac");
      return computeSnapshot();
    },
    exportReport: function (fmt) {
      const snap = computeSnapshot();
      const allocs = snap.evaluation.portfolio.allocations;
      const mcs = snap.evaluation.monte_carlo;
      if (fmt === "csv") {
        const lines = ["sku,name,zone,allocated_units,working_capital_idr,var_95_profit_idr,expected_net_profit_idr"];
        allocs.forEach(function (a) {
          const mc = mcs.find(function (m) { return m.sku === a.sku; }) || {};
          lines.push([a.sku, '"' + a.name + '"', mc.autonomous_zone, a.allocated_units, a.working_capital_used, mc.var_95_profit, a.expected_net_profit].join(","));
        });
        return lines.join("\n");
      }
      let md = "# Executive Risk & Governance Audit Report\n\n";
      md += "- **Working Capital Limit:** " + formatIDR(snap.liquidity.authorized_working_capital) + "\n";
      md += "- **Projected Monthly Net Profit:** " + formatIDR(snap.evaluation.portfolio.total_net_profit) + "\n";
      md += "- **Calibrated Cost Volatility:** " + snap.evaluation.calibrated_volatility_pct.toFixed(2) + "%\n";
      md += "- **Pending RED-Zone Tickets:** " + snap.pending_tickets.length + "\n\n";
      md += "| SKU | Zone | Allocated Units | VaR 95% | Est. Net Profit |\n| :--- | :--- | ---: | ---: | ---: |\n";
      allocs.forEach(function (a) {
        const mc = mcs.find(function (m) { return m.sku === a.sku; }) || {};
        md += "| " + a.sku + " | " + mc.autonomous_zone + " | " + a.allocated_units + " | " + formatIDR(mc.var_95_profit) + " | " + formatIDR(a.expected_net_profit) + " |\n";
      });
      return md;
    }
  };
})();

function switchTab(tabName) {
  document.querySelectorAll(".tab-panel").forEach(function (el) {
    el.classList.add("hidden");
  });
  const target = document.getElementById("tab-" + tabName);
  if (target) target.classList.remove("hidden");

  document.querySelectorAll(".nav-tab").forEach(function (btn) {
    const active = btn.getAttribute("data-tab") === tabName;
    btn.className = active
      ? "nav-tab w-full flex items-center justify-between px-3 py-2 rounded bg-slate-900 text-white cursor-pointer"
      : "nav-tab w-full flex items-center justify-between px-3 py-2 rounded text-slate-600 hover:bg-slate-100 cursor-pointer";
  });

  const titles = {
    overview: "Operations & Risk Overview",
    governance: "Human-in-the-Loop Approval Queue",
    procurement: "Procurement Audits & Liquidity Buckets"
  };
  const titleEl = document.getElementById("page-title");
  if (titleEl) titleEl.textContent = titles[tabName] || "Overview";
}

function renderChart(mcList) {
  const canvas = document.getElementById("parChart");
  if (!canvas || typeof Chart === "undefined") return;
  const ctx = canvas.getContext("2d");
  const labels = mcList.map(function (m) {
    return m.sku + " (" + parseZone(m.autonomous_zone).short + ")";
  });
  const meanData = mcList.map(function (m) { return m.mean_profit; });
  const var95Data = mcList.map(function (m) { return m.var_95_profit; });

  if (parChart) {
    parChart.data.labels = labels;
    parChart.data.datasets[0].data = meanData;
    parChart.data.datasets[1].data = var95Data;
    parChart.update();
    return;
  }

  parChart = new Chart(ctx, {
    type: "bar",
    data: {
      labels: labels,
      datasets: [
        {
          label: "Mean Monthly Profit",
          data: meanData,
          backgroundColor: "#0F172A",
          borderRadius: 3,
          barPercentage: 0.5
        },
        {
          label: "VaR 95% Worst-Case",
          data: var95Data,
          backgroundColor: "#E11D48",
          borderRadius: 3,
          barPercentage: 0.5
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: "top",
          align: "end",
          labels: { color: "#475569", boxWidth: 10, font: { family: "JetBrains Mono", size: 11 } }
        }
      },
      scales: {
        x: {
          ticks: { color: "#475569", font: { family: "JetBrains Mono", size: 11 } },
          grid: { display: false }
        },
        y: {
          ticks: {
            color: "#64748B",
            font: { family: "JetBrains Mono", size: 10 },
            callback: function (v) { return (v / 1000000).toFixed(1) + "M"; }
          },
          grid: { color: "#E2E8F0" }
        }
      }
    }
  });
}

function renderSnapshot(snapshot) {
  if (!snapshot) return;
  latestSnapshot = snapshot;

  const liq = snapshot.liquidity || {};
  const ev = snapshot.evaluation || {};
  const port = ev.portfolio || {};
  const tickets = snapshot.pending_tickets || [];
  const audits = snapshot.recent_audits || [];
  const events = snapshot.event_stream || [];

  document.getElementById("kpi-capital").textContent = formatIDR(liq.authorized_working_capital);
  document.getElementById("kpi-net-cash").textContent = "Net Cash: " + formatIDR(liq.net_cashflow);

  const profitEl = document.getElementById("kpi-profit");
  const netProfit = Number(port.total_net_profit || 0);
  profitEl.textContent = formatIDR(netProfit);
  profitEl.className = "text-lg font-semibold font-mono tabular-nums mt-0.5 " + (netProfit >= 0 ? "text-emerald-700" : "text-rose-600");

  const pctUsed = port.budget_limit > 0 ? ((port.budget_used / port.budget_limit) * 100).toFixed(1) : "0.0";
  document.getElementById("kpi-budget-used").textContent = "Budget Used: " + pctUsed + "%";

  document.getElementById("kpi-volatility").textContent = Number(ev.calibrated_volatility_pct || 0).toFixed(2) + "%";
  document.getElementById("kpi-samples").textContent = (ev.volatility_sample_count || 0) + " audit samples";

  document.getElementById("kpi-alerts").textContent = String(tickets.length);
  document.getElementById("nav-ticket-badge").textContent = String(tickets.length);

  if (Array.isArray(ev.monte_carlo)) {
    renderChart(ev.monte_carlo);
  }

  const tbody = document.getElementById("sku-table-body");
  tbody.innerHTML = "";
  (port.allocations || []).forEach(function (item) {
    const mc = (ev.monte_carlo || []).find(function (m) { return m.sku === item.sku; }) || {};
    const zone = parseZone(mc.autonomous_zone);
    const varColor = Number(mc.var_95_profit) < 0 ? "text-rose-600" : "text-slate-700";
    const profitColor = item.expected_net_profit >= 0 ? "text-emerald-700" : "text-rose-600";

    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-50/80 transition";
    tr.innerHTML =
      '<td class="py-3 px-4">' +
        '<div class="font-mono font-semibold text-slate-900">' + item.sku + '</div>' +
        '<div class="text-slate-600">' + item.name + '</div>' +
        '<div class="text-[11px] text-slate-400 mt-0.5">' + localizeEngineNote(item.decision_note) + '</div>' +
      '</td>' +
      '<td class="py-3 px-4">' +
        '<span class="font-mono text-[10px] font-semibold px-2 py-0.5 rounded border ' + zone.cls + '">' + zone.short + '</span>' +
      '</td>' +
      '<td class="py-3 px-4 text-right font-mono tabular-nums text-slate-700">' +
        item.allocated_units + ' <span class="text-slate-400">/ ' + item.max_demand_units + '</span>' +
      '</td>' +
      '<td class="py-3 px-4 text-right font-mono tabular-nums text-slate-700">' +
        formatIDR(item.working_capital_used) +
      '</td>' +
      '<td class="py-3 px-4 text-right font-mono tabular-nums ' + varColor + '">' +
        formatIDR(mc.var_95_profit) +
      '</td>' +
      '<td class="py-3 px-4 text-right font-mono tabular-nums font-semibold ' + profitColor + '">' +
        formatIDR(item.expected_net_profit) +
      '</td>';
    tbody.appendChild(tr);
  });

  const qContainer = document.getElementById("ticket-queue");
  qContainer.innerHTML = "";
  if (!tickets.length) {
    qContainer.innerHTML =
      '<div class="bg-white border border-slate-200 rounded-lg p-6 text-center text-xs text-slate-500">' +
        'No pending RED-zone tickets awaiting sign-off. All active SKUs are operating within safe VaR guardrails.' +
      '</div>';
  } else {
    tickets.forEach(function (t) {
      const deltaPct = t.old_price_idr > 0
        ? (((t.proposed_price_idr - t.old_price_idr) / t.old_price_idr) * 100).toFixed(1)
        : "0.0";
      const card = document.createElement("div");
      card.className = "bg-white border border-slate-200 rounded-lg p-4 flex flex-col md:flex-row md:items-center justify-between gap-4";
      card.innerHTML =
        '<div class="space-y-1.5 max-w-2xl">' +
          '<div class="flex items-center gap-2">' +
            '<span class="font-mono font-semibold text-slate-900">TICKET #' + t.id + ' · ' + t.sku_code + '</span>' +
            '<span class="font-mono text-[10px] px-2 py-0.5 rounded bg-rose-50 text-rose-700 border border-rose-200 font-semibold">+' + deltaPct + '% FLOOR ADJUSTMENT</span>' +
          '</div>' +
          '<p class="text-xs text-slate-600">' + localizeEngineNote(t.rationale) + '</p>' +
          '<div class="flex items-center gap-4 pt-1 font-mono text-xs tabular-nums">' +
            '<span class="text-slate-500">Current Price: <strong class="text-slate-900">' + formatIDR(t.old_price_idr) + '</strong></span>' +
            '<span class="text-slate-300">→</span>' +
            '<span class="text-slate-500">Suggested Floor Price: <strong class="text-emerald-700">' + formatIDR(t.proposed_price_idr) + '</strong></span>' +
          '</div>' +
        '</div>' +
        '<div class="flex items-center gap-2 shrink-0">' +
          '<button type="button" data-ticket-id="' + t.id + '" data-decision="REJECT" ' +
            'class="btn-ticket px-3.5 py-2 rounded border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-medium text-xs transition cursor-pointer disabled:opacity-50">' +
            'Reject' +
          '</button>' +
          '<button type="button" data-ticket-id="' + t.id + '" data-decision="APPROVE" ' +
            'class="btn-ticket px-4 py-2 rounded bg-slate-900 hover:bg-slate-800 text-white font-medium text-xs transition cursor-pointer disabled:opacity-50">' +
            'Approve Re-Pricing' +
          '</button>' +
        '</div>';
      qContainer.appendChild(card);
    });
  }

  document.getElementById("event-count").textContent = events.length + " events";
  const feed = document.getElementById("event-feed");
  feed.innerHTML = "";
  if (!events.length) {
    feed.innerHTML = '<div class="p-4 text-slate-400">Event stream is idle. Click "Synchronize Pipeline" or "+ Simulate Invoice" to publish events.</div>';
  } else {
    events.forEach(function (evt) {
      const row = document.createElement("div");
      row.className = "px-4 py-2.5 hover:bg-slate-50 flex items-center justify-between gap-2";
      const parts = String(evt.timestamp || "").split("T");
      const timeStr = parts.length > 1 ? parts[1].slice(0, 8) : "now";
      row.innerHTML =
        '<div class="min-w-0">' +
          '<div class="font-semibold text-slate-800 truncate">' + evt.event_type + '</div>' +
          '<div class="text-[10px] text-slate-400">' + evt.source_service + ' · ' + evt.correlation_id + '</div>' +
        '</div>' +
        '<span class="text-[10px] text-slate-400 shrink-0">' + timeStr + '</span>';
      feed.appendChild(row);
    });
  }

  const auditList = document.getElementById("audit-list");
  if (!audits.length) {
    auditList.innerHTML = '<div class="p-4 text-slate-400">No procurement audit records available.</div>';
  } else {
    auditList.innerHTML = audits.map(function (a) {
      return (
        '<div class="px-4 py-2.5 flex items-center justify-between">' +
          '<div>' +
            '<span class="font-semibold text-slate-900">' + a.invoice_number + '</span>' +
            '<span class="text-slate-400 ml-1.5">' + a.po_number + '</span>' +
          '</div>' +
          '<div class="tabular-nums">' +
            '<span class="text-slate-700">' + formatIDR(a.billed_unit_price) + '</span>' +
            '<span class="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">' + a.effective_status + '</span>' +
          '</div>' +
        '</div>'
      );
    }).join("");
  }

  const buckets = liq.bucket_totals || {};
  const bucketList = document.getElementById("bucket-list");
  bucketList.innerHTML = Object.keys(buckets).map(function (name) {
    return (
      '<div class="flex items-center justify-between py-2 border-b border-slate-100 last:border-0">' +
        '<span class="uppercase text-slate-500">' + name + '</span>' +
        '<span class="font-semibold text-slate-900 tabular-nums">' + formatIDR(buckets[name]) + '</span>' +
      '</div>'
    );
  }).join("");
}

function enableStaticSandboxMode() {
  isStaticSandbox = true;
  const statusEl = document.getElementById("ws-status");
  if (statusEl) {
    statusEl.textContent = "SANDBOX LIVE";
    statusEl.className = "text-emerald-600 font-semibold";
  }
  const busEl = document.getElementById("bus-backend");
  if (busEl) busEl.textContent = "ClientSim";
  renderSnapshot(StaticSandbox.getSnapshot());
}

async function initRuntime() {
  try {
    const res = await fetch("/api/v1/health");
    const contentType = res.headers.get("content-type") || "";
    if (!res.ok || contentType.indexOf("application/json") === -1) {
      throw new Error("No live API backend");
    }
    const h = await res.json();
    const el = document.getElementById("bus-backend");
    if (el && h.event_bus_backend) {
      el.textContent = h.event_bus_backend.replace("StreamBackend", "");
    }
    await fetchState();
    connectWebSocket();
  } catch (_) {
    enableStaticSandboxMode();
  }
}

async function fetchState() {
  if (isStaticSandbox) {
    renderSnapshot(StaticSandbox.getSnapshot());
    return;
  }
  try {
    const res = await fetch("/api/v1/state");
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    renderSnapshot(data);
  } catch (err) {
    showToast("Failed to fetch state: " + err.message, "error");
  }
}

async function downloadAuditReport(fmt) {
  try {
    let text = "";
    if (isStaticSandbox) {
      text = StaticSandbox.exportReport(fmt);
    } else {
      const res = await fetch("/api/v1/reports/audit-export?fmt=" + fmt, {
        headers: getAuthHeaders()
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      text = await res.text();
    }
    const blob = new Blob([text], { type: fmt === "csv" ? "text/csv" : "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "erp_audit_report." + fmt;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("Downloaded erp_audit_report." + fmt, "success");
  } catch (err) {
    showToast("Export failed: " + err.message, "error");
  }
}

document.getElementById("rbac-role-select").addEventListener("change", function () {
  const role = getSelectedRole();
  const badge = document.getElementById("governance-role-badge");
  if (badge) badge.textContent = "Active Role: " + role;
  showToast("Switched RBAC session to " + role, "info");
});

document.getElementById("btn-export-md").addEventListener("click", function () {
  downloadAuditReport("md");
});
document.getElementById("btn-export-csv").addEventListener("click", function () {
  downloadAuditReport("csv");
});

document.getElementById("btn-reset-demo").addEventListener("click", async function () {
  const btn = document.getElementById("btn-reset-demo");
  btn.disabled = true;
  try {
    if (isStaticSandbox) {
      renderSnapshot(StaticSandbox.reset());
    } else {
      const res = await fetch("/api/v1/system/reset-demo", {
        method: "POST",
        headers: getAuthHeaders()
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
      renderSnapshot(data.snapshot);
    }
    showToast("Demo sandbox reset to baseline state.", "success");
  } catch (err) {
    showToast("Reset blocked: " + err.message, "error");
  } finally {
    btn.disabled = false;
  }
});

document.querySelectorAll(".nav-tab").forEach(function (btn) {
  btn.addEventListener("click", function () {
    switchTab(btn.getAttribute("data-tab"));
  });
});

const drawer = document.getElementById("drawer-backdrop");
document.getElementById("btn-open-drawer").addEventListener("click", function () {
  drawer.classList.remove("hidden");
});
document.getElementById("btn-close-drawer").addEventListener("click", function () {
  drawer.classList.add("hidden");
});
drawer.addEventListener("click", function (e) {
  if (e.target === drawer) drawer.classList.add("hidden");
});

document.getElementById("ticket-queue").addEventListener("click", async function (e) {
  const btn = e.target.closest(".btn-ticket");
  if (!btn) return;
  const ticketId = btn.getAttribute("data-ticket-id");
  const decision = btn.getAttribute("data-decision");

  btn.disabled = true;
  const oldLabel = btn.textContent;
  btn.textContent = "Processing...";

  try {
    if (isStaticSandbox) {
      renderSnapshot(StaticSandbox.resolveTicket(ticketId, decision));
    } else {
      const res = await fetch("/api/v1/tickets/" + ticketId + "/resolve", {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          decision: decision,
          reviewer: "Azka",
          notes: "Resolved via Control Plane (" + decision + ")"
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
      renderSnapshot(data.snapshot);
    }
    showToast("Ticket #" + ticketId + " " + (decision === "APPROVE" ? "approved & repriced." : "rejected."), "success");
  } catch (err) {
    btn.disabled = false;
    btn.textContent = oldLabel;
    showToast("RBAC / Ticket error: " + err.message, "error");
  }
});

document.getElementById("btn-sync").addEventListener("click", async function () {
  const btn = document.getElementById("btn-sync");
  const spinner = document.getElementById("sync-spinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");

  try {
    if (isStaticSandbox) {
      renderSnapshot(StaticSandbox.triggerPipeline());
    } else {
      const res = await fetch("/api/v1/pipeline/trigger", {
        method: "POST",
        headers: getAuthHeaders()
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
      await fetchState();
    }
    showToast("Closed-loop pipeline synchronization completed.", "success");
  } catch (err) {
    showToast("Synchronization failed: " + err.message, "error");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
});

document.getElementById("inject-form").addEventListener("submit", async function (e) {
  e.preventDefault();
  const btn = document.getElementById("btn-inject");
  const spinner = document.getElementById("inject-spinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");

  const invVal = document.getElementById("inp-inv").value.trim();
  const payload = {
    invoice_number: invVal,
    po_number: "PO-" + invVal,
    item_code: document.getElementById("inp-item").value.trim(),
    billed_unit_price: Number(document.getElementById("inp-price").value),
    price_variance_pct: Number(document.getElementById("inp-var").value)
  };

  try {
    if (isStaticSandbox) {
      renderSnapshot(StaticSandbox.injectInvoice(payload));
    } else {
      const res = await fetch("/api/v1/events/inject-invoice", {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
      renderSnapshot(data.snapshot);
    }
    drawer.classList.add("hidden");
    showToast("Event " + payload.invoice_number + " dispatched to bus.", "success");
    document.getElementById("inp-inv").value = "INV-2026-" + Math.floor(100 + Math.random() * 899);
  } catch (err) {
    showToast("Failed to dispatch event: " + err.message, "error");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
});

function connectWebSocket() {
  if (isStaticSandbox) return;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(proto + "//" + window.location.host + "/ws/events");
  const statusEl = document.getElementById("ws-status");

  ws.onopen = function () {
    statusEl.textContent = "CONNECTED";
    statusEl.className = "text-emerald-600 font-semibold";
  };

  ws.onmessage = async function (event) {
    try {
      const msg = JSON.parse(event.data);
      if (msg.snapshot) {
        renderSnapshot(msg.snapshot);
      } else {
        await fetchState();
      }
    } catch (_) {}
  };

  ws.onclose = function () {
    statusEl.textContent = "RECONNECTING";
    statusEl.className = "text-amber-600 font-semibold";
    setTimeout(connectWebSocket, 2000);
  };
}

initRuntime();
