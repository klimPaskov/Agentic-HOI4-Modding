// Balance sheet draft: a ledger of income and expense rows that moves with the sliders, totals, warnings and a projection chart.
// Rows with a resource feed it every day through the clock. A formula names other rows with #row_id and the days of the period with #period.
PROTO.register("balance_sheet", (() => {
	const R = PROTO;
	const B = R.D.balance_sheet;
	const DAYS = { day: 1, week: 7, month: 30 }[B.period] || 30;
	const resById = Object.fromEntries((R.D.resources || []).map(r => [r.id, r]));
	const numById = Object.fromEntries((R.D.numbers || []).map(n => [n.id, n]));
	const rows = B.sections.flatMap(s => s.rows);
	const totals = B.totals || [];
	const itemById = Object.fromEntries(rows.concat(totals).map(i => [i.id, i]));
	const W = 560, PAD = { l: 46, r: 16, t: 16, b: 30 };
	let els = { rows: {}, totals: {} };
	let ui = null;
	let hover = null;
	let H = 300;

	const st = () => { const s = (R.S.kind.sheet ||= { dry: {}, full: {} }); s.dec ||= {}; return s; };

	// --- evaluation ------------------------------------------------------------------------------------
	const clean = v => (Number.isFinite(v) ? v : 0).toFixed(9);
	function formula(item) {
		const v = item.value;
		return typeof v === "string" ? v.trim().replace(/^=/, "").trim() : v;
	}
	// `over` names stores to read at another value than the live one (the snowline of another day, for the projection).
	function evaluate(over) {
		const values = {};
		const open = {};
		function valueOf(id) {
			if (id === "period") return DAYS;
			if (values[id] !== undefined) return values[id];
			const item = itemById[id];
			if (!item || open[id]) return 0;
			open[id] = true;
			const f = formula(item);
			const text = typeof f === "number" ? "" : String(f).replace(/@([a-z0-9_]+)/g, (m, id) => (over && over[id] !== undefined ? "(" + clean(over[id]) + ")" : m));
			const v = typeof f === "number" ? f : R.evalExpr(text.replace(/#([a-z0-9_]+)/g, (m, name) => "(" + clean(valueOf(name)) + ")"));
			open[id] = false;
			values[id] = v;
			return v;
		}
		for (const item of rows.concat(totals)) valueOf(item.id);
		return values;
	}

	const sign = row => (row.kind === "expense" ? -1 : 1);
	const periodWord = { day: "day", week: "week", month: "month" }[B.period] || "month";
	function num3(v) {
		const a = Math.abs(v);
		if (a === 0) return "0";
		const digits = a < 0.01 ? 4 : a < 1 ? 3 : a < 100 ? 2 : 0;
		return String(Number(v.toFixed(digits)));
	}
	// A stat row that names one stored resource shows it as a whole number, as the top bar does.
	const isStore = row => row.kind === "stat" && /^@[a-z0-9_]+$/.test(String(formula(row)));
	function shown(row, v) {
		if (isStore(row)) return R.whole(v);
		if (row.kind === "income") return "+" + num3(v);
		if (row.kind === "expense") return v === 0 ? "0" : "−" + num3(v);
		return num3(v);
	}
	function netSigned(v) { return (v < 0 ? "−" : "") + num3(Math.abs(v)); }

	// --- tooltips ----------------------------------------------------------------------------------------
	function spell(item, values) {
		const f = formula(item);
		if (typeof f === "number") return "";
		let text = R.esc(f);
		text = text.replace(/\$([a-z0-9_]+)/g, (m, id) => `<b>${R.esc(numById[id]?.label || id)}</b> (${R.fmt(R.S.numbers[id] ?? 0)})`);
		text = text.replace(/@([a-z0-9_]+)/g, (m, id) => `<b>${R.esc(resById[id]?.label || id)}</b> (${R.whole(R.S.res[id] ?? 0)})`);
		text = text.replace(/#([a-z0-9_]+)/g, (m, id) => id === "period" ? `days in a ${periodWord} (${DAYS})` : `<b>${R.esc(itemById[id]?.label || id)}</b> (${num3(values[id] ?? 0)})`);
		return text;
	}
	function rowTip(row, values) {
		const v = values[row.id];
		const lines = [`<b>${R.esc(row.label)}</b>`];
		if (row.tooltip) lines.push(`<i>${R.esc(row.tooltip)}</i>`);
		const sp = spell(row, values);
		if (sp) lines.push("Formula: " + sp);
		lines.push(isStore(row) ? `Now: <b>${R.whole(v)}</b>` : `Now: <b>${num3(v)}</b> each ${periodWord}` + (row.kind !== "stat" ? `, ${num3(v / DAYS)} a day` : ""));
		if (row.decision) lines.push("An average over the cooldown. The clock takes the decision itself, only when its cost can be paid.");
		else if (row.resource && row.kind !== "stat") {
			const per = sign(row) * v / DAYS;
			lines.push(`Moves <b>${R.esc(R.label(row.resource))}</b> by <span class="${per >= 0 ? "pos" : "neg"}">${R.signed(Math.round(per * 1000) / 1000)}</span> every day the clock runs.`);
		}
		return lines.join("<br>");
	}
	function totalTip(t, values) {
		const lines = [`<b>${R.esc(t.label)}</b>`];
		if (t.tooltip) lines.push(`<i>${R.esc(t.tooltip)}</i>`);
		const sp = spell(t, values);
		if (sp) lines.push("Formula: " + sp);
		lines.push(`Now: <b>${num3(values[t.id])}</b> each ${periodWord}, ${num3(values[t.id] / DAYS)} a day`);
		return lines.join("<br>");
	}

	// --- projection ----------------------------------------------------------------------------------------
	function dateOf(offset) {
		const start = R.D.start_date ? new Date(R.D.start_date + "T12:00:00Z") : new Date(Date.UTC(1936, 0, 1, 12));
		return new Date(start.getTime() + (R.S.day + offset) * 86400000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
	}
	// --- the Snowline -----------------------------------------------------------------------------------
	// The gauge is a store of the design, 0 to 100: how far the passes are closed. In the closed months it reads the winter closure
	// (a key number), in the others 0. A row that names @snowline (the daily tolls) then stalls in winter, in the ledger now and
	// in every day of the projection.
	const season = B.season || null;
	const monthOf = day => {
		const start = R.D.start_date ? new Date(R.D.start_date + "T12:00:00Z") : new Date(Date.UTC(1936, 0, 1, 12));
		return new Date(start.getTime() + day * 86400000).getUTCMonth() + 1;
	};
	const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
	function closureAt(day) {
		if (!season) return 0;
		return season.closed_months.includes(monthOf(day)) ? Math.min(100, Math.max(0, R.num(season.closure))) : 0;
	}
	function syncSeason() { if (season) R.S.res[season.resource] = closureAt(R.S.day); }
	// The next day the gauge changes, as a month: "closed until April".
	function seasonText() {
		const now = closureAt(R.S.day);
		let d = R.S.day;
		while (d < R.S.day + 400 && (closureAt(d) > 0) === (now > 0)) d++;
		const when = MONTHS[monthOf(d) - 1];
		return now > 0 ? `The passes are closed (${R.whole(now)}%): the daily tolls stall until ${when}.` : `The passes are open: the daily tolls flow until the snow closes them in ${when}.`;
	}
	// The daily feeds of one day. Within one projection a closure value gives one answer, so each is worked out once.
	function feedsAtDay(day, values, cache) {
		if (!season) return feedsOf(values);
		const c = closureAt(day);
		return (cache[c] ||= feedsOf(evaluate({ [season.resource]: c })));
	}

	// --- the daily simulation -----------------------------------------------------------------------------
	// The rows with no decision feed a resource a steady amount every day. A decision is taken on the day it is
	// ready (its cooldown has ended, its rule holds, the player uses that window) and only when every cost is in
	// store, so stores move in whole steps and never go below their floor.
	const decisions = B.decisions || [];
	function specs() {
		return decisions.map(d => ({
			id: d.id, label: d.label, when: d.while,
			cool: Math.max(1, Math.round(R.num(d.cooldown))),
			use: Math.min(1, Math.max(0, R.num(d.use))),
			pays: Object.entries(d.pays || {}).map(([k, v]) => [k, R.num(v)]),
			gives: Object.entries(d.gives || {}).map(([k, v]) => [k, R.num(v)]),
		}));
	}
	function feedsOf(values) {
		const feeds = {};
		for (const row of rows) {
			if (!row.resource || row.kind === "stat" || row.decision) continue;
			feeds[row.resource] = (feeds[row.resource] || 0) + sign(row) * values[row.id] / DAYS;
		}
		return feeds;
	}
	function clampRes(id, v) {
		const r = resById[id];
		if (!r) return v;
		if (r.max !== undefined) v = Math.min(v, R.num(r.max));
		if (r.min !== undefined) v = Math.max(v, R.num(r.min));
		return v;
	}
	function holds(cond, res) {
		if (!cond) return true;
		if (Array.isArray(cond)) return cond.every(c => holds(c, res));
		if (cond.all) return cond.all.every(c => holds(c, res));
		if (cond.any) return cond.any.some(c => holds(c, res));
		if (cond.not) return !holds(cond.not, res);
		if (cond.resource) {
			const a = res[cond.resource] ?? 0, b = R.num(cond.value);
			return ({ ">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b, "=": a === b, "!=": a !== b })[cond.op || ">="] ?? false;
		}
		return R.test(cond);
	}
	const payText = (list, sgn) => list.filter(([, v]) => v).map(([id, v]) => `${sgn < 0 ? "−" : "+"}${num3(v)} ${R.esc(R.label(id))}`).join(", ");
	// One day: feeds first, then each decision in order. events.take(spec) and events.block(spec, id, need, have) report what happened.
	function stepDay(res, dec, day, sp, feeds, events) {
		for (const id of Object.keys(feeds)) res[id] = clampRes(id, (res[id] ?? 0) + feeds[id]);
		for (const d of sp) {
			const s = (dec[d.id] ||= { next: 0, carry: 0, blocked: false });
			if (d.use <= 0 || day < s.next) continue;
			if (!holds(d.when, res)) { s.blocked = false; continue; }
			if (s.carry + d.use < 1 - 1e-9) { s.carry += d.use; s.next = day + d.cool; continue; }
			const lack = d.pays.find(([id, v]) => (res[id] ?? 0) < v - 1e-9);
			if (lack) {
				if (!s.blocked) { s.blocked = true; events.block(d, lack[0], lack[1], res[lack[0]] ?? 0); }
				continue;
			}
			s.blocked = false;
			for (const [id, v] of d.pays) res[id] = clampRes(id, res[id] - v);
			for (const [id, v] of d.gives) res[id] = clampRes(id, (res[id] ?? 0) + v);
			s.carry += d.use - 1;
			s.next = day + d.cool;
			events.take(d);
		}
	}
	const cloneDec = dec => Object.fromEntries(Object.entries(dec).map(([k, v]) => [k, { ...v }]));

	function project(values) {
		const P = B.projection;
		if (!P) return null;
		const res = resById[P.resource];
		const lo = res && res.min !== undefined ? R.num(res.min) : null;
		const hi = res && res.max !== undefined ? R.num(res.max) : null;
		const days = P.weeks * 7;
		const sim = Object.assign({}, R.S.res);
		const dec = cloneDec(st().dec);
		for (const k of Object.keys(dec)) dec[k].blocked = false;
		const sp = specs();
		const taken = {}, firstBlock = {}, feedCache = {};
		let day = 0, runOut = null, fills = null;
		const events = {
			take: d => { taken[d.id] = (taken[d.id] || 0) + 1; },
			block: (d, id, need, have) => { if (!firstBlock[d.id]) firstBlock[d.id] = { day, id, need, have }; if (runOut === null) runOut = day; },
		};
		const points = [sim[P.resource] ?? 0];
		for (day = 1; day <= days; day++) {
			if (season) sim[season.resource] = closureAt(R.S.day + day);
			stepDay(sim, dec, R.S.day + day, sp, feedsAtDay(R.S.day + day, values, feedCache), events);
			const v = sim[P.resource] ?? 0;
			points.push(v);
			if (hi !== null && fills === null && v >= hi) fills = day;
		}
		if (hi !== null && fills === null && points[0] >= hi) fills = 0;
		const net = (points[days] - points[0]) / days;
		return { P, res, net, lo, hi, days, points, runOut, fills, taken, firstBlock, sp };
	}
	const weekOf = d => Math.max(1, Math.ceil(d / 7));

	function drawChart(p) {
		const svg = ui.svg;
		const { points, days } = p;
		const dataMin = Math.min(...points), dataMax = Math.max(...points);
		let ymin = Math.min(p.lo ?? 0, dataMin);
		let ymax = Math.max(p.hi ?? dataMax, dataMax);
		if (ymax - ymin < 1e-6) { ymax += 1; ymin -= 1; }
		const padY = (ymax - ymin) * 0.06;
		if (p.hi === null) ymax += padY;
		if (p.lo === null && ymin < 0) ymin -= padY;
		const X = d => PAD.l + (W - PAD.l - PAD.r) * d / days;
		const Y = v => PAD.t + (H - PAD.t - PAD.b) * (1 - (v - ymin) / (ymax - ymin));
		const out = [];
		// horizontal grid with value labels
		const steps = 4;
		for (let i = 0; i <= steps; i++) {
			const v = ymin + (ymax - ymin) * i / steps;
			out.push(`<line class="grid" x1="${PAD.l}" x2="${W - PAD.r}" y1="${Y(v)}" y2="${Y(v)}"/><text class="axis" x="${PAD.l - 6}" y="${Y(v) + 4}" text-anchor="end">${R.esc(num3(v))}</text>`);
		}
		const every = Math.max(1, Math.ceil(P_weeks() / 8));
		for (let w = 0; w <= P_weeks(); w += every) {
			out.push(`<line class="grid v" x1="${X(w * 7)}" x2="${X(w * 7)}" y1="${PAD.t}" y2="${H - PAD.b}"/><text class="axis" x="${X(w * 7)}" y="${H - PAD.b + 16}" text-anchor="middle">${w === 0 ? "now" : "wk " + w}</text>`);
		}
		// zero and max lines
		const zero = p.lo !== null ? p.lo : 0;
		if (zero >= ymin && zero <= ymax) out.push(`<line class="zero" x1="${PAD.l}" x2="${W - PAD.r}" y1="${Y(zero)}" y2="${Y(zero)}"/><text class="lim" x="${W - PAD.r - 4}" y="${Y(zero) - 5}" text-anchor="end">${p.lo !== null && p.lo !== 0 ? "min " + R.esc(num3(p.lo)) : "zero"}</text>`);
		if (p.hi !== null) out.push(`<line class="max" x1="${PAD.l}" x2="${W - PAD.r}" y1="${Y(p.hi)}" y2="${Y(p.hi)}"/><text class="lim" x="${W - PAD.r - 4}" y="${Y(p.hi) + 13}" text-anchor="end">max ${R.esc(num3(p.hi))}</text>`);
		const path = points.map((v, d) => (d === 0 ? "M" : "L") + X(d).toFixed(1) + "," + Y(v).toFixed(1)).join(" ");
		const cls = p.net < 0 ? "neg" : p.net > 0 ? "pos" : "flat";
		out.push(`<path class="area ${cls}" d="${path} L${X(days)},${Y(Math.max(ymin, Math.min(ymax, zero)))} L${X(0)},${Y(Math.max(ymin, Math.min(ymax, zero)))} Z"/><path class="line ${cls}" d="${path}"/>`);
		out.push(`<circle class="now" cx="${X(0)}" cy="${Y(points[0])}" r="4"/>`);
		const mark = (d, text, kind) => {
			if (d === null || d > days) return;
			const x = X(d), y = Y(points[Math.min(d, days)]);
			const left = x > W - 150;
			out.push(`<g class="mark ${kind}"><line x1="${x}" x2="${x}" y1="${PAD.t}" y2="${H - PAD.b}"/><circle cx="${x}" cy="${y}" r="5.5"/><text x="${x + (left ? -8 : 8)}" y="${PAD.t + 12}" text-anchor="${left ? "end" : "start"}">${R.esc(text)}</text></g>`);
		};
		mark(p.runOut, `unpaid wk ${weekOf(p.runOut)}`, "out");
		mark(p.fills, p.fills === 0 ? "full already" : `full wk ${weekOf(p.fills)}`, "full");
		out.push(`<line class="guide" y1="${PAD.t}" y2="${H - PAD.b}" x1="-10" x2="-10"/><rect class="catch" x="${PAD.l}" y="${PAD.t}" width="${W - PAD.l - PAD.r}" height="${H - PAD.t - PAD.b}"/>`);
		svg.innerHTML = out.join("");
		svg._geom = { X0: PAD.l, X1: W - PAD.r, days, points };
	}
	const P_weeks = () => (B.projection ? B.projection.weeks : 1);

	function summary(p) {
		const name = R.esc(p.res ? p.res.label : p.P.resource);
		const cur = R.S.res[p.P.resource] ?? 0;
		const per = `<span class="${p.net >= 0 ? "pos" : "neg"}">${R.signed(Math.round(p.net * 1000) / 1000)}</span> a day`;
		const used = p.sp.filter(d => p.taken[d.id]).map(d => `${R.esc(d.label)} x${p.taken[d.id]}`).join(", ");
		const tail = used ? ` Taken in these weeks: ${used}.` : "";
		const blocks = Object.entries(p.firstBlock).sort((a, b) => a[1].day - b[1].day);
		if (blocks.length) {
			const [id, b] = blocks[0];
			const d = p.sp.find(x => x.id === id);
			const more = blocks.length > 1 ? ` ${blocks.length - 1} more decision${blocks.length > 2 ? "s wait" : " waits"} for the store later.` : "";
			// The stores are looked at on the day before the clock reaches the date, so the day it is ready is the one before.
			return `<b>${R.esc(d.label)} cannot be paid in week ${weekOf(b.day)}</b> (${R.esc(dateOf(b.day - 1))}): it needs ${num3(b.need)} ${R.esc(R.label(b.id))} and ${R.whole(b.have)} is in store. It waits until the store fills again.${more}${tail}`;
		}
		if (p.fills !== null && p.fills <= p.days) return `<b>${name} is full in week ${weekOf(p.fills)}</b> (day ${p.fills}, ${R.esc(dateOf(p.fills))}): ${R.whole(cur)} in store, ${per}.${tail}`;
		return `<b>${name}</b> holds for the ${p.P.weeks} weeks shown: ${R.whole(cur)} now, ${R.whole(p.points[p.days])} at the end, ${per}.${tail}`;
	}

	// --- render ----------------------------------------------------------------------------------------------
	let lastValues = {};
	// The title says how the decisions are used, so it follows the use sliders.
	function titleText() {
		const base = B.title || R.D.title;
		if (!decisions.length) return base;
		const uses = specs().map(d => d.use);
		const phrase = uses.every(u => u >= 1) ? "all decisions on cooldown" : uses.every(u => u <= 0) ? "no decision taken"
			: uses.every(u => Math.abs(u - uses[0]) < 1e-9) ? `decisions used on ${Math.round(uses[0] * 100)}% of their cooldowns` : "decisions used as set";
		return base + ", " + phrase;
	}
	function fit() {
		// The chart is as tall as the ledger beside it.
		const chart = ui.svg && ui.svg.closest(".sheet-chart"), ledger = ui.root.querySelector(".ledger");
		if (!chart || !ledger || !ledger.offsetHeight) return;
		const box = ui.svg.getBoundingClientRect();
		if (!box.width) return;
		const extra = chart.offsetHeight - box.height;
		const want = Math.max(220, Math.min(700, Math.round((ledger.offsetHeight - extra) * W / box.width)));
		if (Math.abs(want - H) > 3 && ui.fits < 4) { H = want; ui.fits++; ui.svg.setAttribute("viewBox", `0 0 ${W} ${H}`); if (ui.proj) drawChart(ui.proj); }
	}
	function render() {
		if (!ui) return;
		syncSeason();
		ui.title.textContent = titleText();
		if (ui.season) {
			ui.season.querySelector("i").style.width = (R.S.res[season.resource] ?? 0) + "%";
			ui.season.querySelector(".gtext").textContent = seasonText();
		}
		const values = evaluate();
		lastValues = values;
		for (const row of rows) {
			const el = els.rows[row.id];
			const v = values[row.id];
			el.querySelector(".v").textContent = shown(row, v);
			el.querySelector(".d").textContent = row.kind === "stat" ? "" : shown(row, v / DAYS);
		}
		for (const t of totals) {
			const el = els.totals[t.id];
			el.querySelector(".v").textContent = netSigned(values[t.id]);
			el.querySelector(".d").textContent = netSigned(values[t.id] / DAYS);
		}
		ui.warn.innerHTML = "";
		for (const w of B.warnings || []) {
			if (!R.test(w.when)) continue;
			const el = document.createElement("div");
			el.className = "warn " + (w.level === "bad" ? "bad" : "warn");
			el.innerHTML = `<span class="sign">${w.level === "bad" ? "✖" : "⚠"}</span><span>${R.esc(w.text)}</span>`;
			R.setTip(el, () => "Shown because:<br>" + R.met(w.when));
			ui.warn.appendChild(el);
		}
		ui.warn.hidden = !ui.warn.childElementCount;
		const p = project(values);
		if (p) { ui.proj = p; drawChart(p); ui.sum.innerHTML = summary(p); ui.fits = 0; fit(); }
	}

	function build(root) {
		const periodHead = periodWord === "day" ? "a day" : "each " + periodWord;
		const body = B.sections.map(sec => `<tbody class="sec"><tr class="head"><th colspan="3">${R.esc(sec.name)}</th></tr>${sec.rows.map(r => `<tr class="row ${r.kind}" data-id="${R.esc(r.id)}"><td class="l">${R.esc(r.label)}</td><td class="v"></td><td class="d"></td></tr>`).join("")}</tbody>`).join("");
		const foot = totals.length ? `<tbody class="totals">${totals.map(t => `<tr class="row total" data-id="${R.esc(t.id)}"><td class="l">${R.esc(t.label)}</td><td class="v"></td><td class="d"></td></tr>`).join("")}</tbody>` : "";
		const chart = B.projection ? `<div class="sheet-chart"><h4>${R.esc(B.projection.label || "Projection")}</h4><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${R.esc(B.projection.label || "Projection")}"></svg><p class="sum"></p><p class="hint">Drawn at today's slider values over the next ${B.projection.weeks} weeks. Move a slider and the line follows.</p></div>` : "";
		const gauge = season ? `<div class="sheet-season has-tip"><span class="lbl">${R.esc(season.label || R.label(season.resource))}</span><span class="gbar"><i></i></span><span class="gtext"></span></div>` : "";
		root.innerHTML = `<div class="hoi-panel sheet-window"><h3 class="sheet-title"></h3>${gauge}<div class="sheet-warns" hidden></div>
			<div class="sheet-body"><div class="ledger"><table><thead><tr><th class="l"></th><th>${R.esc(periodHead)}</th><th>a day</th></tr></thead>${body}${foot}</table></div>${chart}</div></div>`;
		ui = { root, season: root.querySelector(".sheet-season"), fits: 0, title: root.querySelector(".sheet-title"), warn: root.querySelector(".sheet-warns"), svg: root.querySelector(".sheet-chart svg"), sum: root.querySelector(".sheet-chart .sum"), proj: null };
		els = { rows: {}, totals: {} };
		if (ui.season) R.setTip(ui.season, () => `<b>${R.esc(season.label || R.label(season.resource))}</b><br>Closed in ${season.closed_months.map(m => MONTHS[m - 1]).join(", ")}. A closed gauge stops the daily tolls.<br>Closure now: <b>${R.whole(R.S.res[season.resource] ?? 0)}</b> of 100. The winter closure is a key number you can move.`);
		root.querySelectorAll("tr.row").forEach(tr => {
			const id = tr.dataset.id;
			const item = itemById[id];
			if (tr.classList.contains("total")) { els.totals[id] = tr; R.setTip(tr, () => totalTip(item, lastValues)); }
			else { els.rows[id] = tr; R.setTip(tr, () => rowTip(item, lastValues)); }
			tr.tabIndex = 0;
		});
		if (ui.svg) {
			const at = ev => {
				const g = ui.svg._geom;
				const box = ui.svg.getBoundingClientRect();
				const x = (ev.clientX - box.left) / box.width * W;
				if (!g || x < g.X0 || x > g.X1) return null;
				return Math.round((x - g.X0) / (g.X1 - g.X0) * g.days);
			};
			ui.svg.addEventListener("mousemove", ev => {
				hover = at(ev);
				const g = ui.svg._geom, guide = ui.svg.querySelector(".guide");
				if (g && guide && hover !== null) { const x = g.X0 + (g.X1 - g.X0) * hover / g.days; guide.setAttribute("x1", x); guide.setAttribute("x2", x); }
			});
			ui.svg.addEventListener("mouseleave", () => { hover = null; const guide = ui.svg.querySelector(".guide"); if (guide) { guide.setAttribute("x1", -10); guide.setAttribute("x2", -10); } });
			R.setTip(ui.svg, () => {
				const p = ui.proj;
				if (!p || hover === null) return "";
				const v = p.points[Math.min(hover, p.days)];
				return `<b>Week ${Math.floor(hover / 7) + 1}, day ${hover}</b><br>${R.esc(dateOf(hover))}<br>${R.esc(p.res ? p.res.label : p.P.resource)}: <b>${R.whole(v)}</b>`;
			});
		}
	}

	return {
		mount(root) {
			build(root);
			R.onChange(render);
			window.addEventListener("resize", () => { if (ui) { ui.fits = 0; fit(); } });
		},
		tick() {
			syncSeason();
			const values = evaluate();
			const s = st();
			const sp = specs();
			stepDay(R.S.res, s.dec, R.S.day, sp, feedsOf(values), {
				take: d => {
					R.log(`<b>${R.esc(d.label)}</b> taken: ${[payText(d.pays, -1), payText(d.gives, 1)].filter(Boolean).join(", ")}.`);
					// A taken decision stays under Active effects while its cooldown runs.
					const name = `${d.label} (cooldown)`;
					R.apply([{ remove_modifier: name }, { modifier: { name, text: `Taken: ${[payText(d.pays, -1), payText(d.gives, 1)].filter(Boolean).join(", ")}`, days: d.cool } }], "decision");
				},
				block: (d, id, need, have) => R.log(`<b>${R.esc(d.label)}</b> is ready but cannot be paid: it needs ${num3(need)} ${R.esc(R.label(id))} and ${R.whole(have)} is in store.`, R.S.day - 1),
			});
			// Say once when a store fills.
			for (const id of new Set(rows.filter(r => r.resource).map(r => r.resource))) {
				const r = resById[id];
				if (!r) continue;
				const v = R.S.res[id];
				if (r.max !== undefined && v >= R.num(r.max)) { if (!s.full[id]) { s.full[id] = true; R.log(`<b>${R.esc(r.label)}</b> is full.`); } } else s.full[id] = false;
			}
		},
		reset() { R.S.kind.sheet = { dry: {}, full: {}, dec: {} }; },
		test(cond) {
			const key = cond.row !== undefined ? cond.row : cond.total;
			if (key === undefined) return undefined;
			const a = (lastValues[key] !== undefined ? lastValues[key] : evaluate()[key]) ?? 0, b = R.num(cond.value), op = cond.op || ">=";
			return { ">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b, "=": a === b, "!=": a !== b }[op] ?? false;
		},
		describe(cond) {
			const key = cond.row !== undefined ? cond.row : cond.total;
			if (key === undefined) return undefined;
			const v = (lastValues[key] !== undefined ? lastValues[key] : 0);
			return `${R.esc(itemById[key]?.label || key)} (now ${num3(v)}) ${R.esc(cond.op || ">=")} ${R.fmt(R.num(cond.value))}`;
		},
	};
})());
