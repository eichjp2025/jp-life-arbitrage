/* JP Arbitrage & Well-Being Simulator Frontend (Zero external dependencies) */
const state = {
  meta: null,
  activePersonaId: "uc4_35_crossroads",
  activeTab: "tree",
  gender: "male",
  familyMode: "child1",
  workMode: "remote",
  treeData: null,
  selectedBranchId: null,
  rankData: null,
  addrData: null,
  debounceTimer: null,
};

const $ = (id) => document.getElementById(id);
const fmtMan = (v, signed = false) => {
  const n = Math.round(v);
  const s = Math.abs(n).toLocaleString("ja-JP");
  if (!signed) return `${n < 0 ? "-" : ""}${s}万円`;
  return `${n >= 0 ? "+" : "-"}${s}万円`;
};

function mdBold(str) {
  return String(str).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

async function apiPost(path, payload) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return res.json();
}

function collectParams() {
  const married = state.familyMode !== "single";
  const num_children = state.familyMode === "child2" ? 2 : (state.familyMode === "child1" ? 1 : 0);
  const startAge = Number($("inAge").value) || 35;
  return {
    persona_id: state.activePersonaId,
    start_age: startAge,
    gender: state.gender,
    start_city: $("inStartCity").value || "13113",
    start_assets_man: Number($("inAssets").value) || 0,
    gross_p_man: Number($("inGrossP").value) || 500,
    gross_s_man: married ? (Number($("inGrossS").value) || 0) : 0,
    married,
    plan_marry_age: 0,
    plan_child_age: num_children > 0 ? Math.max(25, Math.min(startAge + 1, 36)) : 0,
    num_children,
    job_type: $("inJobType").value || "standard",
    work_mode: state.workMode,
    allowance_man_m: Number($("inAllowance").value) || 0,
    move_age: Number($("inMoveAge").value) || (startAge + 2),
    cand_a: $("inCandA").value || "40130",
    cand_b: $("inCandB").value || "02203",
    side_inc_man: Number($("inSideInc").value) || 0,
    juken: $("inJuken").checked,
    buy_home: $("inBuyHome").checked,
    mortgage_rate: Number($("inMortgageRate").value) || 1.2,
    rto_age: Number($("inRtoAge").value) || 0,
    parent_support: $("inParentSup").checked,
    car_override: $("inCarOverride").value || "auto",
    invest_return_pct: Math.max(1.0, Number($("inInvRet").value) || 2.0),
    inflation_pct: Math.max(0.0, Number($("inInfRate").value) || 1.5),
    macro_aging_pressure: $("inMacroAging").checked,
    area_filter: $("inAreaFilter").value || "all",
    min_sust: Number($("inMinSust").value) || 0,
    weights: {
      money: Number($("inWM").value),
      time: Number($("inWT").value),
      infra: Number($("inWI").value),
      safety: Number($("inWS").value),
      conn: Number($("inWC").value),
    },
  };
}

function applyPersona(p) {
  state.activePersonaId = p.id;
  state.selectedBranchId = null; // ペルソナ切替時は必ず新ペルソナの総合1位を選択
  document.querySelectorAll(".persona-card").forEach((el) => {
    el.classList.toggle("active", el.dataset.id === p.id);
  });
  $("personaQuestionText").textContent = p.question;

  const pr = p.params;
  $("inAge").value = pr.start_age;
  state.gender = pr.gender;
  setActiveBtn("#genderGroup .seg-btn", pr.gender);
  $("inStartCity").value = pr.start_city;
  $("inGrossP").value = pr.gross_p_man;
  $("outGrossP").textContent = `${pr.gross_p_man}万円`;
  $("inAssets").value = pr.start_assets_man;
  $("inGrossS").value = pr.gross_s_man;

  if (!pr.married && pr.plan_marry_age === 0) state.familyMode = "single";
  else if (pr.num_children >= 2) state.familyMode = "child2";
  else if (pr.num_children === 1) state.familyMode = "child1";
  else state.familyMode = "dinks";
  setActiveBtn("#familyGroup .pill-btn", state.familyMode);

  state.workMode = pr.work_mode;
  setActiveBtn("#workModeGroup .pill-btn", pr.work_mode);

  $("inCandA").value = pr.cand_a;
  $("inCandB").value = pr.cand_b;
  $("inMoveAge").value = pr.move_age;
  $("inAllowance").value = pr.allowance_man_m;
  $("inJobType").value = pr.job_type;
  $("inSideInc").value = pr.side_inc_man;
  $("inMortgageRate").value = pr.mortgage_rate;
  $("inCarOverride").value = pr.car_override;
  $("inRtoAge").value = pr.rto_age;
  $("inJuken").checked = !!pr.juken;
  $("inBuyHome").checked = !!pr.buy_home;
  $("inParentSup").checked = !!pr.parent_support;

  if (pr.weights) {
    setWeights(pr.weights.money, pr.weights.time, pr.weights.infra, pr.weights.safety, pr.weights.conn);
  }
  runAllSimulations();
}

function setActiveBtn(selector, val) {
  document.querySelectorAll(selector).forEach((b) => {
    b.classList.toggle("active", b.dataset.val === val);
  });
}

function setWeights(m, t, i, s, c) {
  $("inWM").value = m; $("valWM").textContent = m;
  $("inWT").value = t; $("valWT").textContent = t;
  $("inWI").value = i; $("valWI").textContent = i;
  $("inWS").value = s; $("valWS").textContent = s;
  $("inWC").value = c; $("valWC").textContent = c;
}

function scheduleRun() {
  clearTimeout(state.debounceTimer);
  state.debounceTimer = setTimeout(runAllSimulations, 180);
}

async function runAllSimulations() {
  const params = collectParams();
  const [treeRes, rankRes] = await Promise.all([
    apiPost("/api/tree", params),
    apiPost("/api/rank", params),
  ]);
  state.treeData = treeRes;
  state.rankData = rankRes;
  renderTree(treeRes);
  renderRank(rankRes);
}

/* ==================== TAB 1: 分岐ツリー描画 ==================== */
function renderTree(data) {
  $("treeInsights").innerHTML = `<ul>${data.insights.map((s) => `<li>${mdBold(s)}</li>`).join("")}</ul>`;
  if ($("treeMacroTag")) $("treeMacroTag").textContent = data.macro_summary || "";

  const base = data.branches[0];
  const bestWb = data.branches.find((b) => b.id === data.best_wb_id) || base;
  const bestNw = data.branches.find((b) => b.id === data.best_nw_id) || base;

  $("treeKpis").innerHTML = `
    <div class="kpi-card highlight-green">
      <div class="kpi-label">🏆 総合幸福 1位（ゆとり × 充実）</div>
      <div class="kpi-main">${bestWb.overall}点 <span style="font-size:13px;font-weight:600;color:#059669;">(75歳 ${fmtMan(bestWb.nw_75_man)})</span></div>
      <div class="kpi-sub">${bestWb.label} ／ 2026年実質価値 ${fmtMan(bestWb.nw_75_real_man)}</div>
    </div>
    <div class="kpi-card highlight-blue">
      <div class="kpi-label">💰 お金最大化 1位（75歳純資産）</div>
      <div class="kpi-main">${fmtMan(bestNw.nw_75_man)} <span style="font-size:13px;font-weight:600;color:#2563eb;">(${fmtMan(bestNw.diff_75_man, true)})</span></div>
      <div class="kpi-sub">${bestNw.label} ／ 2026年実質価値 ${fmtMan(bestNw.nw_75_real_man)}</div>
    </div>
    <div class="kpi-card ${base.cash_bankrupt ? "highlight-warn" : ""}">
      <div class="kpi-label">📍 いまのまま継続（基準：${data.start_city}）</div>
      <div class="kpi-main">${fmtMan(base.nw_75_man)} ${base.cash_bankrupt ? '<span class="warn-pill">現金赤字</span>' : '<span style="font-size:13px;color:#059669;">黒字維持</span>'}</div>
      <div class="kpi-sub">実質 ${fmtMan(base.nw_75_real_man)}／最低現金 ${fmtMan(base.min_cash_man)}（${base.min_cash_age}歳）／幸福 ${base.overall}点</div>
    </div>
  `;

  renderTreeSvg(data.branches, data.best_wb_id, data.best_nw_id);

  const tbody = $("treeTable").querySelector("tbody");
  if (!state.selectedBranchId || !data.branches.some((b) => b.id === state.selectedBranchId)) {
    state.selectedBranchId = bestWb.id;
  }

  tbody.innerHTML = data.branches.map((b) => {
    const badges = [];
    if (b.id === data.best_wb_id) badges.push('<span class="tag-chip best">幸福1位</span>');
    if (b.id === data.best_nw_id) badges.push('<span class="tag-chip best">資産1位</span>');
    if (b.cash_bankrupt) badges.push('<span class="tag-chip danger">現金破綻</span>');
    else if (b.short_term_dip) badges.push('<span class="tag-chip amber">要初期貯蓄</span>');

    const fhDisp = b.free_h_child !== null ? b.free_h_child : b.free_h_avg;
    const fhCls = fhDisp < 2.0 ? "fh-low" : (fhDisp > 6.5 ? "fh-high" : "fh-ok");
    const fhLabel = b.free_h_child !== null ? `育${b.free_h_child}h / 平${b.free_h_avg}h` : `${b.free_h_avg}h/日`;
    const diffCls = b.diff_75_man > 0 ? "pos" : (b.diff_75_man < 0 ? "neg" : "");
    const rowCls = [
      b.id === state.selectedBranchId ? "selected-row" : "",
      b.id === "B0" ? "base-row" : "",
    ].join(" ");
    const minCashCell = b.cash_bankrupt
      ? `<span class="warn-pill">⚠️ ${fmtMan(b.min_cash_man)}</span>`
      : (b.short_term_dip ? `<span class="dip-pill">一時 ${fmtMan(b.min_cash_man)}</span>` : fmtMan(b.min_cash_man));

    return `<tr class="${rowCls}" data-bid="${b.id}">
      <td><span class="tag-chip">${b.tag}</span>${badges.join("")}${b.label}</td>
      <td class="num">${fmtMan(b.nw_65_man)}</td>
      <td class="num"><strong>${fmtMan(b.nw_75_man)}</strong><div class="muted-small">実質 ${fmtMan(b.nw_75_real_man)}</div></td>
      <td class="num ${diffCls}">${b.id === "B0" ? "基準" : fmtMan(b.diff_75_man, true)}</td>
      <td class="num">${minCashCell}</td>
      <td class="num"><span class="fh-pill ${fhCls}">${fhLabel}</span></td>
      <td class="num">${b.hedonic}</td>
      <td class="num">${b.eudaimonic}</td>
      <td class="num"><strong>${b.overall}</strong></td>
    </tr>`;
  }).join("");

  tbody.querySelectorAll("tr").forEach((tr) => {
    tr.addEventListener("click", () => {
      state.selectedBranchId = tr.dataset.bid;
      tbody.querySelectorAll("tr").forEach((x) => x.classList.toggle("selected-row", x.dataset.bid === state.selectedBranchId));
      const b = data.branches.find((x) => x.id === state.selectedBranchId);
      if (b) renderBreakdown(b);
    });
  });

  const sel = data.branches.find((b) => b.id === state.selectedBranchId) || bestWb;
  renderBreakdown(sel);
}

function renderBreakdown(b) {
  $("breakdownTitle").textContent = `🔍 要因内訳：「${b.label}」が基準ルートと差がついた理由`;
  const bd = b.breakdown;
  const items = [
    ["🏠 住居費の節約効果", bd.housing_save_man],
    ["💼 累計手取り収入の差", bd.income_diff_man],
    ["🎓 教育費の節約効果", bd.edu_save_man],
    ["🚗 車・寒冷・交通費差", bd.car_climate_save_man],
    ["🏥 国保・介護保険料差", bd.ins_save_man],
  ];
  const maxAbs = Math.max(500, ...items.map((x) => Math.abs(x[1])));
  $("breakdownBars").innerHTML = items.map(([k, v]) => {
    const pct = Math.min(100, Math.round(Math.abs(v) / maxAbs * 100));
    const cls = v >= 0 ? "pos-bg" : "neg-bg";
    const tcls = v > 0 ? "pos" : (v < 0 ? "neg" : "");
    return `<div class="bar-row">
      <span>${k}</span>
      <div class="bar-track"><div class="bar-fill ${cls}" style="width:${pct}%"></div></div>
      <span class="${tcls}" style="text-align:right;font-variant-numeric:tabular-nums;">${fmtMan(v, true)}</span>
    </div>`;
  }).join("");

  $("breakdownReasons").innerHTML = `
    <div style="font-size:12px;color:#475569;margin-bottom:6px;font-weight:700;">
      5客観リソース内訳：資産 <strong>${b.r1}</strong> ／ 時間 <strong>${b.r2}</strong> ／ 街 <strong>${b.r3}</strong> ／ 安全 <strong>${b.r4}</strong> ／ つながり <strong>${b.r5}</strong>（通勤累計 ${b.commute_h.toLocaleString()}h）
    </div>
    <ul>${b.reasons.map((r) => `<li>${r}</li>`).join("")}</ul>
  `;
}

function renderTreeSvg(branches, bestWbId, bestNwId) {
  const picks = [];
  const addUnique = (id) => {
    const b = branches.find((x) => x.id === id);
    if (b && !picks.some((p) => p.id === b.id)) picks.push(b);
  };
  addUnique("B0");
  addUnique(bestWbId);
  addUnique(bestNwId);
  addUnique("B2");
  addUnique("B6");
  for (const b of branches) {
    if (picks.length >= 5) break;
    addUnique(b.id);
  }

  const colors = ["#64748b", "#059669", "#2563eb", "#d97706", "#9333ea"];
  const W = 920, H = 265, padL = 68, padR = 20, padT = 18, padB = 42;
  const allAges = picks.flatMap((b) => b.series.map((p) => p.age));
  const allVals = picks.flatMap((b) => b.series.map((p) => p.nw_man)).concat([0]);
  const minA = Math.min(...allAges), maxA = Math.max(...allAges);
  const minV = Math.min(...allVals, -1000), maxV = Math.max(...allVals, 3000);
  const xOf = (a) => padL + ((a - minA) / Math.max(1, maxA - minA)) * (W - padL - padR);
  const yOf = (v) => padT + (1 - (v - minV) / Math.max(1, maxV - minV)) * (H - padT - padB);

  let grid = "";
  for (let i = 0; i <= 4; i++) {
    const v = minV + ((maxV - minV) * i) / 4;
    const y = yOf(v);
    grid += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#e2e8f0" stroke-width="1"/>`;
    grid += `<text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#64748b">${Math.round(v).toLocaleString()}万</text>`;
  }
  const y0 = yOf(0);
  grid += `<line x1="${padL}" y1="${y0}" x2="${W - padR}" y2="${y0}" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="5,4"/>`;
  // Y軸余白内に配置することでグラフ内のどの曲線とも絶対に重ならない設計
  grid += `<rect x="2" y="${y0 - 9}" width="${padL - 6}" height="17" rx="4" fill="#fef2f2" stroke="#fca5a5" stroke-width="1"/>`;
  grid += `<text x="${(padL - 2) / 2}" y="${y0 + 3.5}" text-anchor="middle" font-size="10" fill="#dc2626" font-weight="700">0円破綻線</text>`;

  for (let a = Math.ceil(minA / 5) * 5; a <= maxA; a += 5) {
    const x = xOf(a);
    grid += `<text x="${x}" y="${H - 22}" text-anchor="middle" font-size="11" fill="#64748b">${a}歳</text>`;
  }

  const lines = picks.map((b, idx) => {
    const col = colors[idx % colors.length];
    const pts = b.series.map((p) => `${xOf(p.age).toFixed(1)},${yOf(p.nw_man).toFixed(1)}`).join(" ");
    const last = b.series[b.series.length - 1];
    const sw = b.id === bestWbId ? 3.2 : 2.2;
    return `<polyline fill="none" stroke="${col}" stroke-width="${sw}" points="${pts}"/>
            <circle cx="${xOf(last.age).toFixed(1)}" cy="${yOf(last.nw_man).toFixed(1)}" r="4" fill="${col}"/>`;
  }).join("");

  const legend = picks.map((b, idx) => {
    const col = colors[idx % colors.length];
    return `<span style="display:inline-flex;align-items:center;gap:5px;margin-right:14px;font-size:11.5px;">
      <span style="width:12px;height:4px;background:${col};display:inline-block;border-radius:2px;"></span>
      <span>${b.tag}: ${b.end_city} (${fmtMan(b.nw_75_man)})</span>
    </span>`;
  }).join("");

  $("treeLineChart").innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">${grid}${lines}</svg>
    <div style="padding:4px 6px 0;display:flex;flex-wrap:wrap;gap:4px;">${legend}</div>
  `;
}

/* ==================== TAB 2: 1,741自治体ランキング ==================== */
function renderRank(data) {
  $("rankCommentary").innerHTML = `<ul>${data.commentary.map((s) => `<li>${mdBold(s)}</li>`).join("")}</ul>`;
  $("rankTableTitle").textContent = `🏅 上位${data.top20.length}自治体ランキング（対象 ${data.total_count.toLocaleString()}自治体）`;
  renderScatterSvg(data.scatter, data.top20[0]);

  const tbody = $("rankTable").querySelector("tbody");
  tbody.innerHTML = data.top20.map((x) => {
    const dCls = x.delta_nw_man > 0 ? "pos" : (x.delta_nw_man < 0 ? "neg" : "");
    const fhCls = x.free_h < 2.0 ? "fh-low" : (x.free_h > 6.5 ? "fh-high" : "fh-ok");
    const estBadge = x.rent_source === "pref_est" ? ' <span class="tag-chip amber" title="小規模町村のため同県市町村実測の下位四分位から推計">推計</span>' : "";
    return `<tr class="${x.is_base ? "base-row" : ""}">
      <td class="num"><strong>${x.rank}位</strong></td>
      <td><strong>${x.city_name}</strong> <span class="muted-small">(${x.pref_name})</span>${x.is_base ? ' <span class="tag-chip">基準</span>' : ""}</td>
      <td class="num"><strong>${x.custom_score}</strong></td>
      <td class="num ${dCls}">${x.is_base ? "基準" : fmtMan(x.delta_nw_man, true)}</td>
      <td class="num">${x.rent_monthly_man}万円${estBadge}</td>
      <td class="num"><span class="fh-pill ${fhCls}">${x.free_h}h</span></td>
      <td class="num">${Math.round(x.r1)}</td>
      <td class="num">${Math.round(x.r2)}</td>
      <td class="num">${Math.round(x.r3)}</td>
      <td class="num">${Math.round(x.r4)}</td>
      <td class="num">${Math.round(x.r5)}</td>
      <td class="num">${Math.round(x.sust)}</td>
      <td><button type="button" class="mini-btn jump-addr" data-city="${x.pref_name}${x.city_name}">カルテ →</button></td>
    </tr>`;
  }).join("");

  tbody.querySelectorAll(".jump-addr").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      $("inAddress").value = btn.dataset.city;
      switchTab("address");
      runAddressSearch();
    });
  });
}

function renderScatterSvg(points, top1) {
  const W = 920, H = 260, padL = 58, padR = 26, padT = 18, padB = 36;
  const xs = points.map((p) => p.delta_nw_man);
  const ys = points.map((p) => p.custom_score);
  const minX = Math.min(...xs, -500), maxX = Math.max(...xs, 500);
  const minY = Math.max(0, Math.min(...ys) - 3), maxY = Math.min(100, Math.max(...ys) + 3);
  const xOf = (x) => padL + ((x - minX) / Math.max(1, maxX - minX)) * (W - padL - padR);
  const yOf = (y) => padT + (1 - (y - minY) / Math.max(1, maxY - minY)) * (H - padT - padB);

  let bg = "";
  for (let i = 0; i <= 4; i++) {
    const yv = minY + ((maxY - minY) * i) / 4;
    const y = yOf(yv);
    bg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#e2e8f0"/>`;
    bg += `<text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#64748b">${yv.toFixed(0)}点</text>`;
  }
  const x0 = xOf(0);
  bg += `<line x1="${x0}" y1="${padT}" x2="${x0}" y2="${H - padB}" stroke="#94a3b8" stroke-dasharray="4,4"/>`;
  bg += `<text x="${x0}" y="${H - 12}" text-anchor="middle" font-size="11" fill="#475569">基準と同じ(0万)</text>`;
  bg += `<text x="${W - padR}" y="${H - 12}" text-anchor="end" font-size="11" fill="#059669" font-weight="700">右ほどお金が残る (+${Math.round(maxX).toLocaleString()}万) →</text>`;
  bg += `<text x="${padL}" y="${H - 12}" text-anchor="start" font-size="11" fill="#dc2626">← 逆鞘 (${Math.round(minX).toLocaleString()}万)</text>`;

  // 衝突回避アルゴリズム付きラベル配置（重なりゼロ保証・muni_code一意判定）
  const priorityCodes = [top1?.muni_code, "13113", "13203", "27100", "23100", "40130", "34100", "01100", "13121", "08220", "02203", "14206"].filter(Boolean);
  let dots = "";
  const labelCandidates = [];
  for (const p of points) {
    const cx = xOf(p.delta_nw_man), cy = yOf(p.custom_score);
    const isTop = top1 && p.muni_code === top1.muni_code;
    const col = p.is_base ? "#dc2626" : (isTop ? "#059669" : (p.sust >= 65 ? "#2563eb" : "#94a3b8"));
    const rad = p.is_base || isTop ? 6.5 : 3.6;
    const dispName = p.label || p.city_name;
    dots += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rad}" fill="${col}" fill-opacity="0.78"><title>${dispName}(${p.pref_name}): 鞘 ${fmtMan(p.delta_nw_man, true)} / スコア ${p.custom_score}点</title></circle>`;
    const prio = isTop ? 0 : (p.is_base ? 1 : priorityCodes.indexOf(p.muni_code) + 2);
    if (isTop || p.is_base || priorityCodes.includes(p.muni_code)) {
      labelCandidates.push({ p, dispName, cx, cy, isTop, prio });
    }
  }
  labelCandidates.sort((a, b) => a.prio - b.prio);
  const placedBoxes = [];
  const overlaps = (box) => placedBoxes.some((b) => !(box.x2 + 4 < b.x1 || box.x1 - 4 > b.x2 || box.y2 + 3 < b.y1 || box.y1 - 3 > b.y2));
  const offsets = [[9, 3, "start"], [9, -9, "start"], [9, 15, "start"], [-9, 3, "end"], [-9, -9, "end"], [-9, 15, "end"], [0, -11, "middle"], [0, 17, "middle"]];
  let labelsSvg = "";
  for (const cand of labelCandidates) {
    const txt = cand.dispName;
    const tw = txt.length * 11 + 8;
    const th = 14;
    for (const [dx, dy, anchor] of offsets) {
      const lx = cand.cx + dx, ly = cand.cy + dy;
      const x1 = anchor === "start" ? lx - 2 : (anchor === "end" ? lx - tw + 2 : lx - tw / 2);
      const box = { x1, y1: ly - th + 2, x2: x1 + tw, y2: ly + 3 };
      if (box.x1 < padL || box.x2 > W - 4 || box.y1 < padT - 2 || box.y2 > H - padB) continue;
      if (!overlaps(box)) {
        placedBoxes.push(box);
        const bold = cand.isTop || cand.p.is_base;
        const fill = cand.p.is_base ? "#b91c1c" : (cand.isTop ? "#047857" : "#0f172a");
        labelsSvg += `<rect x="${box.x1.toFixed(1)}" y="${box.y1.toFixed(1)}" width="${tw}" height="${th}" rx="3" fill="rgba(255,255,255,0.88)"/>`;
        labelsSvg += `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${anchor}" font-size="10.5" fill="${fill}" font-weight="${bold ? "700" : "500"}">${txt}</text>`;
        break;
      }
    }
  }
  $("rankScatterChart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">${bg}${dots}${labelsSvg}</svg>`;
}

/* ==================== TAB 3: 住所・街の住みやすさ詳細カルテ ==================== */
async function runAddressSearch() {
  const addr = $("inAddress").value.trim() || "青森県八戸市";
  const baseCity = $("inStartCity").value || "13113";
  const mRate = Number($("inMortgageRate").value) || 1.2;
  $("addrResultArea").innerHTML = '<div class="panel">🔍 住所と公式統計を照会中...</div>';
  const d = await apiPost("/api/address", { address: addr, base_city: baseCity, mortgage_rate: mRate, enable_gsi: true });
  state.addrData = d;
  renderAddressResult(d);
}

function renderRadarSvg(sc) {
  const vals = [
    ["街の便利さ", sc.r3_infra],
    ["安全・気候", sc.r4_safety],
    ["受容・開放性", sc.r5_openness],
    ["都市持続力", sc.sust],
    ["医療インフラ", sc.medical],
  ];
  const cx = 160, cy = 125, R = 86;
  const pt = (i, r) => {
    const ang = -Math.PI / 2 + (i * 2 * Math.PI) / vals.length;
    return [cx + Math.cos(ang) * r, cy + Math.sin(ang) * r];
  };
  let rings = "";
  for (const frac of [0.25, 0.5, 0.75, 1.0]) {
    const pts = vals.map((_, i) => pt(i, R * frac).map((n) => n.toFixed(1)).join(",")).join(" ");
    rings += `<polygon points="${pts}" fill="none" stroke="#e2e8f0" stroke-width="1"/>`;
  }
  let axes = "", labels = "";
  vals.forEach(([name, v], i) => {
    const [x, y] = pt(i, R);
    const [lx, ly] = pt(i, R + 22);
    axes += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="#cbd5e1"/>`;
    labels += `<text x="${lx.toFixed(1)}" y="${(ly + 4).toFixed(1)}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#334155">${name}(${Math.round(v)})</text>`;
  });
  const poly = vals.map(([, v], i) => pt(i, (R * v) / 100).map((n) => n.toFixed(1)).join(",")).join(" ");
  return `<svg viewBox="0 0 320 250" style="max-width:340px;margin:0 auto;" xmlns="http://www.w3.org/2000/svg">
    ${rings}${axes}
    <polygon points="${poly}" fill="rgba(37,99,235,0.22)" stroke="#2563eb" stroke-width="2.5"/>
    ${labels}
  </svg>`;
}

function renderAddressResult(d) {
  const m = d.metrics;
  const sc = d.scores;
  const baseLabel = d.base_city_label || "基準市";
  const totalCitiesStr = (d.total_cities || 1741).toLocaleString("ja-JP");
  const rentSrcBadge = d.rent_source === "pref_est"
    ? '<span class="tag-chip amber">同県市町村基準の推計家賃</span>'
    : '<span class="tag-chip best">総務省 市区町村実測</span>';
  const stageRows = d.stages.map((s) => `
    <tr>
      <td><strong>${s.label}</strong><div class="muted-small">${s.desc}（${s.tatami}畳）</div></td>
      <td class="num"><strong>${s.monthly_rent_man}万円/月</strong></td>
      <td class="num">${s.rent_10y_man.toLocaleString()}万円</td>
      <td class="num ${s.base_diff_10y_man >= 0 ? "pos" : "neg"}">${fmtMan(s.base_diff_10y_man, true)}</td>
      <td class="num">${s.est_buy_price_man.toLocaleString()}万円</td>
      <td class="num">${s.monthly_loan_man}万円/月</td>
    </tr>
  `).join("");

  let gsiHtml = `<p class="muted-small">オフライン環境または番地未指定のため、市区町村統計のみ表示しています。番地まで入力すると国土地理院APIからピンポイント標高・坂道勾配とハザードマップ直結リンクを取得します。</p>`;
  if (d.gsi) {
    const g = d.gsi;
    const slopeTxt = g.slope_pct !== null ? `${g.slope_pct}%（${g.slope_pct < 2 ? "平坦・老後◎" : (g.slope_pct < 5 ? "やや坂あり" : "⚠️急坂注意")}）` : "取得不可";
    const elevTxt = g.elev_m !== null ? `${g.elev_m}m（${g.elev_m < 5 ? "⚠️低地・浸水確認推奨" : "標高5m以上"}）` : "取得不可";
    gsiHtml = `
      <div class="metric-grid">
        <div class="metric-tile"><div class="m-k">ピンポイント標高（国土地理院）</div><div class="m-v">${elevTxt}</div></div>
        <div class="metric-tile"><div class="m-k">周囲150mの最大坂道勾配</div><div class="m-v">${slopeTxt}</div></div>
      </div>
      <div class="ext-links">
        <a class="ext-link" href="${g.hazard_url}" target="_blank" rel="noopener">🌊 国交省ハザードマップ（洪水・津波・土砂）を開く ↗</a>
        <a class="ext-link" href="${g.reinfolib_url}" target="_blank" rel="noopener">🏢 国交省 不動産情報ライブラリ（実取引価格）を開く ↗</a>
      </div>
    `;
  }

  $("addrResultArea").innerHTML = `
    <div class="addr-grid">
      <div>
        <div class="panel">
          <div class="panel-head-inline">
            <h3>📍 ${d.pref_name} ${d.city_name}（${d.city_tier}）</h3>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <span class="tag-chip">${d.match_note}</span>
              <button type="button" class="mini-btn" id="copyAddrShareBtn">📋 X / Note用にコピー</button>
            </div>
          </div>
          <p class="muted-small" style="margin:0 0 10px;">民営借家1畳あたり家賃：<strong>${d.rent_per_tatami.toLocaleString()}円/畳</strong> ${rentSrcBadge}（管理費・共益費相当1.25倍込みで各ライフステージを推計）</p>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>ライフステージ</th>
                  <th class="num">推定月額家賃</th>
                  <th class="num">10年家賃累計</th>
                  <th class="num">${baseLabel}比(10年)</th>
                  <th class="num">推定購入価格</th>
                  <th class="num">35年ローン/月</th>
                </tr>
              </thead>
              <tbody>${stageRows}</tbody>
            </table>
          </div>
        </div>

        <div class="panel">
          <h3 style="margin:0 0 8px;font-size:15px;">💬 この街の「強み」と「見落としやすい注意点」</h3>
          <div style="margin-bottom:10px;">
            <strong style="color:#059669;">✅ 強み（メリット）</strong>
            <ul class="callout-list">${d.strengths.map((s) => `<li>${s}</li>`).join("")}</ul>
          </div>
          <div>
            <strong style="color:#d97706;">⚠️ 注意点（対策ポイント）</strong>
            <ul class="callout-list">${d.cautions.map((s) => `<li>${s}</li>`).join("")}</ul>
          </div>
        </div>

        <div class="panel">
          <h3 style="margin:0 0 8px;font-size:15px;">🗺️ 番地・駅レベルのピンポイント深掘り（標高・坂道・ハザード）</h3>
          ${gsiHtml}
        </div>
      </div>

      <div>
        <div class="panel">
          <h3 style="margin:0 0 6px;font-size:15px;">📊 町の住みやすさ 5軸バランス（全国${totalCitiesStr}自治体中）</h3>
          ${renderRadarSvg(sc)}
          <div class="metric-grid">
            <div class="metric-tile"><div class="m-k">人口推移（2025→2035→2065年外挿）</div><div class="m-v">${m.pop_2025.toLocaleString()}人（10年${m.pop_chg35 >= 0 ? "+" : ""}${m.pop_chg35}% / 40年${m.pop_chg65 >= 0 ? "+" : ""}${m.pop_chg65}%）</div></div>
            <div class="metric-tile"><div class="m-k">財政力指数 / 持続力順位</div><div class="m-v">${m.fiscal_idx} / 全国${sc.sust_rank.toLocaleString()}位</div></div>
            <div class="metric-tile"><div class="m-k">医師数（人口10万人当たり）</div><div class="m-v">${m.doctors_per_100k}人（${m.doctors_rank.toLocaleString()}位）</div></div>
            <div class="metric-tile"><div class="m-k">治安（刑法犯/千人）</div><div class="m-v">${m.crime_per_1k}件（安全${m.crime_rank.toLocaleString()}位）</div></div>
            <div class="metric-tile"><div class="m-k">気候（日照 / 年間雪日数）${d.climate_source === "jma_city" ? ' <span class="tag-chip best">気象庁・市平年値</span>' : ""}</div><div class="m-v">${m.sunshine_hours_yr}h / 雪${m.snow_days_yr}日</div></div>
            <div class="metric-tile"><div class="m-k">転入率（よそ者受容度）</div><div class="m-v">${m.inmigration_rate_pct}%/年（${sc.r5_rank.toLocaleString()}位）</div></div>
            <div class="metric-tile"><div class="m-k">実績人口動態（日本人純移動 / 自然）</div><div class="m-v">${m.jp_net_migration_rate_pct >= 0 ? "+" : ""}${m.jp_net_migration_rate_pct}% / 自然${m.natural_change_rate_pct >= 0 ? "+" : ""}${m.natural_change_rate_pct}%（社人研差${m.momentum_gap_pct >= 0 ? "+" : ""}${m.momentum_gap_pct}pt）</div></div>
            <div class="metric-tile"><div class="m-k">男性賃金伸び（25→55歳）</div><div class="m-v">${m.m_slope}倍（東京1.83倍）</div></div>
            <div class="metric-tile"><div class="m-k">女性賃金伸び（25→35歳）</div><div class="m-v">${m.f_slope}倍（東京1.27倍）</div></div>
            <div class="metric-tile"><div class="m-k">国保1人医療費（安さ順位）</div><div class="m-v">${m.nhi_med_man}万円（${m.nhi_rank.toLocaleString()}位）</div></div>
            <div class="metric-tile"><div class="m-k">第9期介護保険料基準月額</div><div class="m-v">${m.ltc_base_yen.toLocaleString()}円/月</div></div>
          </div>
        </div>
      </div>
    </div>
  `;
  const cpBtn = $("copyAddrShareBtn");
  if (cpBtn) {
    cpBtn.addEventListener("click", () => copyShareText(d.share_text, cpBtn));
  }
}

async function copyShareText(txt, btnEl) {
  if (!txt) return;
  try {
    await navigator.clipboard.writeText(txt);
    const orig = btnEl.textContent;
    btnEl.textContent = "✅ コピーしました！";
    setTimeout(() => { btnEl.textContent = orig; }, 1800);
  } catch {
    window.prompt("以下をコピーしてX / Noteに貼り付けてください:", txt);
  }
}

/* ==================== UI Wiring ==================== */
function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
}

function populateCitySelect(selEl, cities, defaultCode) {
  const byPref = new Map();
  for (const c of cities) {
    if (!byPref.has(c.pref_name)) byPref.set(c.pref_name, []);
    byPref.get(c.pref_name).push(c);
  }
  selEl.innerHTML = "";
  for (const [pref, list] of byPref.entries()) {
    const og = document.createElement("optgroup");
    og.label = `${pref}（${list.length}）`;
    const shortPref = pref.replace(/[都府県]$/, "");
    for (const c of list) {
      const opt = document.createElement("option");
      opt.value = c.muni_code;
      opt.textContent = `${c.city_name}（${shortPref}）`;
      og.appendChild(opt);
    }
    selEl.appendChild(og);
  }
  selEl.value = defaultCode;
}

async function init() {
  const meta = await (await fetch("/api/meta")).json();
  state.meta = meta;
  $("metaBadge").textContent = `全国 ${meta.city_count.toLocaleString("ja-JP")}自治体 × ${meta.column_count}公式統計`;

  populateCitySelect($("inStartCity"), meta.cities, "13113");
  populateCitySelect($("inCandA"), meta.cities, "40130");
  populateCitySelect($("inCandB"), meta.cities, "02203");

  $("personaGrid").innerHTML = meta.personas.map((p) => `
    <button type="button" class="persona-card" data-id="${p.id}">
      <span class="persona-badge">${p.badge}</span>
      <div class="persona-title">${p.title}</div>
      <p class="persona-sub">${p.subtitle}</p>
    </button>
  `).join("");

  document.querySelectorAll(".persona-card").forEach((el) => {
    el.addEventListener("click", () => {
      const p = meta.personas.find((x) => x.id === el.dataset.id);
      if (p) applyPersona(p);
    });
  });

  $("glossaryBody").innerHTML = meta.glossary.map((g) => `
    <div class="gloss-item">
      <h4>${g.term}</h4>
      <p class="g-short">${g.short}</p>
      <p class="g-detail">${g.detail}</p>
    </div>
  `).join("");

  // Events
  document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  document.querySelectorAll("#genderGroup .seg-btn").forEach((b) => b.addEventListener("click", () => {
    state.gender = b.dataset.val; setActiveBtn("#genderGroup .seg-btn", state.gender); scheduleRun();
  }));
  document.querySelectorAll("#familyGroup .pill-btn").forEach((b) => b.addEventListener("click", () => {
    state.familyMode = b.dataset.val; setActiveBtn("#familyGroup .pill-btn", state.familyMode); scheduleRun();
  }));
  document.querySelectorAll("#workModeGroup .pill-btn").forEach((b) => b.addEventListener("click", () => {
    state.workMode = b.dataset.val; setActiveBtn("#workModeGroup .pill-btn", state.workMode); scheduleRun();
  }));

  $("inGrossP").addEventListener("input", () => { $("outGrossP").textContent = `${$("inGrossP").value}万円`; scheduleRun(); });
  ["inAge", "inStartCity", "inCandA", "inCandB", "inAssets", "inGrossS", "inMoveAge", "inAllowance",
   "inJobType", "inSideInc", "inMortgageRate", "inCarOverride", "inRtoAge", "inJuken", "inBuyHome",
   "inParentSup", "inAreaFilter", "inMinSust", "inInvRet", "inInfRate", "inMacroAging"].forEach((id) => {
    $(id).addEventListener("change", () => {
      if (id === "inInvRet" && Number($("inInvRet").value) < 1.0) $("inInvRet").value = "1.0";
      scheduleRun();
    });
  });

  document.querySelectorAll(".macro-preset-btn").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll(".macro-preset-btn").forEach((x) => x.classList.remove("active-macro"));
      b.classList.add("active-macro");
      $("inInvRet").value = b.dataset.inv;
      $("inInfRate").value = b.dataset.inf;
      $("inMacroAging").checked = b.dataset.age === "1";
      scheduleRun();
    });
  });

  $("copyTreeShareBtn").addEventListener("click", () => {
    if (state.treeData) copyShareText(state.treeData.share_text, $("copyTreeShareBtn"));
  });

  for (const [id, outId] of [["inWM", "valWM"], ["inWT", "valWT"], ["inWI", "valWI"], ["inWS", "valWS"], ["inWC", "valWC"]]) {
    $(id).addEventListener("input", () => { $(outId).textContent = $(id).value; scheduleRun(); });
  }
  document.querySelectorAll(".preset-btns .mini-btn").forEach((b) => {
    b.addEventListener("click", () => {
      const [m, t, i, s, c] = b.dataset.w.split(",").map(Number);
      setWeights(m, t, i, s, c);
      scheduleRun();
    });
  });

  $("runSimBtn").addEventListener("click", runAllSimulations);
  $("searchAddrBtn").addEventListener("click", runAddressSearch);
  $("inAddress").addEventListener("keydown", (e) => { if (e.key === "Enter") runAddressSearch(); });
  document.querySelectorAll(".chip-btn").forEach((b) => {
    b.addEventListener("click", () => { $("inAddress").value = b.dataset.addr; runAddressSearch(); });
  });

  $("openGlossaryBtn").addEventListener("click", () => $("glossaryModal").classList.remove("hidden"));
  $("closeGlossaryBtn").addEventListener("click", () => $("glossaryModal").classList.add("hidden"));
  $("closeGlossaryFootBtn").addEventListener("click", () => $("glossaryModal").classList.add("hidden"));
  $("glossaryModal").addEventListener("click", (e) => { if (e.target === $("glossaryModal")) $("glossaryModal").classList.add("hidden"); });

  // Default start on UC4 (35歳結婚・子ども瀬戸際) + initial address card
  applyPersona(meta.personas[3]);
  runAddressSearch();
}

init().catch((err) => {
  console.error(err);
  $("treeInsights").textContent = `初期化エラー: ${err.message}`;
});
