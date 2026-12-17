// Balance of power draft: a bar with two sides and ranges, a needle that drifts every day, sources that push it
// and actions that pay to push it. The range the needle sits in gives its modifier, shown under Active effects.
// The window follows the game's own: art with the two sides and the bar in its frame, the range name in the plate
// below, and the actions as a list under it. Range names are not printed in the bar, as in the game.
PROTO.register("balance_of_power", (() => {
	const R = PROTO;
	const B = R.D.balance_of_power;
	const BOP_SOURCE = "bop";
	const OPS = { ">": (a, b) => a > b, ">=": (a, b) => a >= b, "<": (a, b) => a < b, "<=": (a, b) => a <= b, "=": (a, b) => a === b, "!=": (a, b) => a !== b };
	const OP_WORDS = { ">": "above", ">=": "at least", "<": "below", "<=": "at most", "=": "exactly", "!=": "not" };
	const CENTER_COLOR = "#7b858c";
	const ranges = B.ranges.slice().sort((a, b) => a.min - b.min);
	const rangeById = Object.fromEntries(ranges.map(r => [r.id, r]));
	let ui = null;

	const st = () => (R.S.kind.bop ||= { value: R.num(B.start), range: null, cd: {} });
	const clamp = v => Math.max(-1, Math.min(1, v));
	const pts = v => Math.round(v * 1000) / 10;
	// The balance itself is a stored amount and shows whole, as the game shows it. A rate keeps one decimal.
	const sign = n => (n > 0 ? "+" : "");
	const whole = v => sign(Math.round(v * 100)) + R.whole(v * 100);
	const rate = v => sign(pts(v)) + R.fmt(pts(v));
	const span = r => `${R.whole(r.min * 100)} to ${R.whole(r.max * 100)}`;

	function rangeOf(v) {
		for (const r of ranges) if (v >= r.min && v < r.max) return r;
		return v < 0 ? ranges[0] : ranges[ranges.length - 1];
	}
	// The range changes at the game's own boundary, so the page shows the real oscillation. The log does not repeat it: crossings of one
	// boundary within a week are folded into one line ("crossed 60 four times this week").
	const NOTE = "A range changes exactly at its boundary, as in the game. Repeated crossings of one boundary within a week are logged as one line.";
	const TIMES = ["once", "twice", "three times", "four times", "five times", "six times", "seven times", "eight times", "nine times", "ten times"];
	const here = () => rangeOf(st().value);
	const nextRange = v => rangeOf(v);
	const sideOf = r => (r.side === "left" ? B.left : r.side === "right" ? B.right : null);
	const colorOf = r => (r.side === "left" ? B.left.color : r.side === "right" ? B.right.color : CENTER_COLOR);

	// The daily push: the drift plus every source whose condition holds.
	function trend() {
		const parts = [{ name: "Drift", per_day: R.num(B.drift_per_day), active: true, drift: true }];
		for (const s of B.sources) parts.push({ name: s.name, per_day: R.num(s.per_day), active: R.test(s.active), source: s });
		const total = parts.reduce((sum, p) => sum + (p.active ? p.per_day : 0), 0);
		return { parts, total };
	}

	// Keep the current range's modifier in the shared list of active effects.
	function syncModifier() {
		R.S.modifiers = R.S.modifiers.filter(m => m.source !== BOP_SOURCE);
		const m = here().modifier;
		if (m) R.apply([{ modifier: { name: m.name, text: m.text, per_day: m.per_day || null } }], BOP_SOURCE);
	}

	function settle(announce) {
		const r = nextRange(st().value);
		if (st().range === r.id) return;
		const previous = st().range;
		st().range = r.id;
		const from = rangeById[previous];
		syncModifier();
		if (announce) {
			const side = sideOf(r);
			const enters = `The balance enters <b>${R.esc(r.name)}</b>${side ? ` (${R.esc(side.name)})` : ""}.${r.modifier ? ` Gains <b>${R.esc(r.modifier.name)}</b>.` : ""}`;
			// Next-door ranges share a boundary (the higher one's minimum). Crossing it again within a week updates the same line.
			const next = from && Math.abs(ranges.indexOf(from) - ranges.indexOf(r)) === 1;
			const bound = next ? Math.max(from.min, r.min) : null;
			const key = next ? "cross:" + bound : null;
			const entry = key ? R.S.log.find(l => l.key === key && R.S.day - l.first < 7) : null;
			if (entry) {
				entry.count += 1;
				entry.text = `The balance crossed <b>${R.whole(bound * 100)}</b> ${TIMES[Math.min(entry.count, TIMES.length) - 1]} this week. It is in <b>${R.esc(r.name)}</b> now.`;
			} else R.log(enters, undefined, key ? { key, first: R.S.day, count: 1 } : undefined);
		}
	}

	// --- conditions in words ------------------------------------------------------------------------
	// "Pass Tolls are below 85", for the line on an action and for the reason a click is refused.
	function needText(c) {
		if (!c) return "";
		if (Array.isArray(c)) return c.map(needText).join(", ");
		if (c.all) return c.all.map(needText).join(", ");
		if (c.any) return c.any.map(needText).join(" or ");
		if (c.text) return R.esc(c.text);
		if (c.not) return c.not.range ? `the balance is not in ${R.esc(rangeById[c.not.range]?.name || c.not.range)}` : "not " + needText(c.not);
		if (c.range) return `the balance is in ${R.esc(rangeById[c.range]?.name || c.range)}`;
		if (c.bop) return `the balance is ${OP_WORDS[c.bop] || c.bop} ${R.whole(R.num(c.value) * 100)}`;
		if (c.resource) return `${R.esc(R.label(c.resource))} is ${OP_WORDS[c.op || ">="]} ${R.fmt(R.num(c.value))}`;
		if (c.number) return `${R.esc(R.label(c.number))} is ${OP_WORDS[c.op || ">="]} ${R.fmt(R.num(c.value))}`;
		return R.describeCond(c);
	}
	function failing(c) {
		if (!c) return null;
		if (Array.isArray(c)) return c.map(failing).find(Boolean) || null;
		if (c.all) return c.all.map(failing).find(Boolean) || null;
		return R.test(c) ? null : c;
	}
	function failText(c) {
		const leaf = failing(c) || c;
		const now = leaf.resource ? ` (it is ${R.shownVs(R.S.res[leaf.resource] ?? 0, R.num(leaf.value))})` : leaf.bop ? ` (it is ${whole(st().value)})` : "";
		return `Only while ${needText(leaf)}${now}`;
	}

	// --- actions ----------------------------------------------------------------------------------
	const cooldownLeft = a => Math.max(0, (st().cd[a.id] || 0) - R.S.day);
	const lacking = a => Object.entries(a.cost || {}).find(([id, v]) => (R.S.res[id] ?? 0) < R.num(v));
	function actionState(a) {
		if (cooldownLeft(a) > 0) return "cooldown";
		if (!R.test(a.available)) return "unavailable";
		if (lacking(a)) return "poor";
		return "open";
	}

	function costHtml(a) {
		const entries = Object.entries(a.cost || {});
		if (!entries.length) return "Free";
		return entries.map(([id, v]) => `<span class="${(R.S.res[id] ?? 0) >= R.num(v) ? "met" : "unmet"}">${R.esc(R.label(id))} ${R.fmt(R.num(v))}</span>`).join(", ");
	}

	// What the action does, in short: the push on the balance and every gain it adds.
	function effectParts(a) {
		const d = R.num(a.delta);
		const out = [`<span class="${d >= 0 ? "to-right" : "to-left"}">${d >= 0 ? "▶" : "◀"} Balance ${d >= 0 ? "+" : "-"}${R.fmt(pts(Math.abs(d)))} toward ${R.esc((d >= 0 ? B.right : B.left).name)}</span>`];
		for (const e of a.effects || []) {
			if (e.add) for (const [id, amount] of Object.entries(e.add)) {
				const v = R.num(amount);
				out.push(`<span class="${v >= 0 ? "pos" : "neg"}">${R.esc(R.label(id))} ${v > 0 ? "+" : ""}${R.fmt(v)}</span>`);
			}
			if (e.modifier) out.push(`Gains <b>${R.esc(e.modifier.name)}</b>`);
			if (e.text) out.push(R.esc(e.text));
		}
		return out;
	}

	function actionTip(a) {
		const s = actionState(a);
		const d = R.num(a.delta);
		const lines = [`<b>${R.esc(a.name)}</b>`, `<i>${R.esc(a.description)}</i>`];
		lines.push(`Pushes the balance toward ${R.esc((d >= 0 ? B.right : B.left).name)} by <span class="${d >= 0 ? "pos" : "neg"}">${R.fmt(pts(Math.abs(d)))}</span> points.`);
		lines.push("Cost: " + costHtml(a));
		if (a.cooldown !== undefined) lines.push(`Cooldown: ${R.dayText(R.fmt(R.num(a.cooldown)))}`);
		if (a.available) lines.push("Available if:<br>" + R.met(a.available));
		if (a.effects && a.effects.length) lines.push("Also:<br>" + R.describeEffects(a.effects));
		const hint = { open: "Click to do this.", cooldown: `Ready again in ${R.dayText(cooldownLeft(a))}.`, unavailable: "Its conditions are not met.", poor: "You cannot pay the cost yet." }[s];
		lines.push(`<span class="${s === "open" ? "met" : "unmet"}">${hint}</span>`);
		return lines.join("<br>");
	}

	function refusal(a, state) {
		if (state === "cooldown") return `${R.esc(a.name)} is on cooldown, ready again in ${R.dayText(cooldownLeft(a))}`;
		if (state === "unavailable") return failText(a.available);
		const [id, v] = lacking(a);
		return `Needs ${R.fmt(R.num(v))} ${R.esc(R.label(id))} (you have ${R.shownVs(R.S.res[id] ?? 0, R.num(v))})`;
	}

	function use(a, btn) {
		const state = actionState(a);
		if (state !== "open") { R.refuse(btn, refusal(a, state)); return; }
		for (const [id, v] of Object.entries(a.cost || {})) R.addRes(id, -R.num(v));
		const d = R.num(a.delta);
		st().value = clamp(st().value + d);
		if (a.cooldown !== undefined) st().cd[a.id] = R.S.day + Math.round(R.num(a.cooldown));
		R.apply(a.effects, a.name);
		R.log(`<b>${R.esc(a.name)}</b>: the balance moves ${R.fmt(pts(Math.abs(d)))} points toward ${R.esc((d >= 0 ? B.right : B.left).name)}.`);
		settle(true);
		R.changed();
	}

	// --- tooltips ---------------------------------------------------------------------------------
	function effectLine(r) {
		return [r.effects_text, r.modifier ? `${r.modifier.name}: ${r.modifier.text}` : ""].filter(Boolean);
	}

	function rangeTip(r) {
		const side = sideOf(r);
		const lines = [`<b>${R.esc(r.name)}</b>`, `Covers ${span(r)}${side ? `, favours ${R.esc(side.name)}` : ", neither side"}.`, `<i>${R.esc(r.description)}</i>`];
		if (r.effects_text) lines.push(R.esc(r.effects_text));
		if (r.modifier) lines.push(`Modifier <b>${R.esc(r.modifier.name)}</b>: ${R.esc(r.modifier.text)}`);
		lines.push(here().id === r.id ? `<span class="met">The balance is here now.</span>` : `<span class="unmet">Its modifier is not active.</span>`);
		return lines.join("<br>");
	}

	function markerTip() {
		const t = trend();
		const lines = [`<b>Balance ${whole(st().value)}</b>`, `In <b>${R.esc(here().name)}</b>.`, "Daily push, in points:"];
		for (const p of t.parts) lines.push(`&nbsp;&nbsp;<span class="${p.active ? (p.per_day >= 0 ? "pos" : "neg") : "unmet"}">${R.esc(p.name)} ${p.active ? rate(p.per_day) : "(idle)"}</span>`);
		lines.push(`Total <b>${rate(t.total)}</b> a day, <b>${rate(t.total * 7)}</b> a week.`);
		return lines.join("<br>");
	}

	// --- page -------------------------------------------------------------------------------------
	function iconHtml(side) {
		const src = (R.D._assets || {})[side.icon];
		if (src) return `<img src="${R.esc(src)}" alt="" draggable="false">`;
		const glyph = side.icon && !/^GFX_/.test(side.icon) ? side.icon : side.name[0];
		return `<span class="glyph">${R.esc(glyph)}</span>`;
	}

	function mount(root) {
		root.innerHTML = `
			<div class="hoi-panel bop-window" style="--left:${B.left.color};--right:${B.right.color}">
				<h3>${R.esc(B.title || R.D.title)}</h3>
				<div class="bop-grid">
					<div class="bop-game">
						<div class="bop-readout"></div>
						<div class="bop-row">
							<div class="bop-name">${R.esc(B.left.name)} vs. ${R.esc(B.right.name)}</div>
							<div class="bop-side left has-tip" tabindex="0"><div class="icon">${iconHtml(B.left)}</div><div class="plate">${R.esc(B.left.name)}</div></div>
							<div class="bop-frame"><div class="bop-bar">${ranges.map(r =>
								`<div class="seg has-tip" tabindex="0" data-range="${R.esc(r.id)}" style="flex:${r.max - r.min} 1 0;--c:${colorOf(r)};--dark:${(0.5 - 0.5 * Math.abs((r.min + r.max) / 2)).toFixed(2)}"></div>`).join("")}<div class="marker has-tip" tabindex="0" aria-label="Current balance"><i class="line"></i><i class="diamond"></i></div></div></div>
							<div class="bop-side right has-tip" tabindex="0"><div class="icon">${iconHtml(B.right)}</div><div class="plate">${R.esc(B.right.name)}</div></div>
							<div class="bop-plate"></div>
							<div class="bop-trend has-tip" tabindex="0"></div>
						</div>
						<section class="bop-actions"><h4>Actions</h4><div class="body"></div></section>
						<section class="bop-sources"><h4>Sources</h4><div class="body"></div></section>
					</div>
					<div class="bop-info">
						<section class="bop-current"><h4>Current range</h4><div class="body"></div></section>
						<section class="bop-ranges"><h4>Ranges</h4><p class="bop-note"></p><div class="body"></div></section>
					</div>
				</div>
			</div>`;
		ui = {
			readout: root.querySelector(".bop-readout"),
			marker: root.querySelector(".marker"),
			plate: root.querySelector(".bop-plate"),
			trend: root.querySelector(".bop-trend"),
			current: root.querySelector(".bop-current .body"),
			sources: root.querySelector(".bop-sources .body"),
			actions: root.querySelector(".bop-actions .body"),
			rangeRows: {},
			segs: {},
		};
		root.querySelectorAll(".seg").forEach(el => {
			const r = rangeById[el.dataset.range];
			ui.segs[r.id] = el;
			R.setTip(el, () => rangeTip(r));
		});
		R.setTip(ui.marker, markerTip);
		R.setTip(ui.trend, markerTip);
		R.setTip(root.querySelector(".bop-side.left"), () => `<b>${R.esc(B.left.name)}</b><br>The balance moves here as the value falls toward -100.<br>${R.esc(ranges.filter(r => r.side === "left").map(r => r.name).join(", "))}`);
		R.setTip(root.querySelector(".bop-side.right"), () => `<b>${R.esc(B.right.name)}</b><br>The balance moves here as the value rises toward 100.<br>${R.esc(ranges.filter(r => r.side === "right").map(r => r.name).join(", "))}`);
		R.setTip(ui.plate, () => rangeTip(here()));
		ui.srcRows = [];
		const names = [{ drift: true }, ...B.sources.map(src => ({ source: src }))];
		names.forEach((entry, i) => {
			const row = document.createElement("div");
			R.setTip(row, () => {
				const p = trend().parts[i];
				return entry.drift
					? `<b>Drift</b><br>The balance moves ${rate(p.per_day)} points a day with nothing else acting.`
					: `<b>${R.esc(p.name)}</b><br>${rate(p.per_day)} points a day (${rate(p.per_day * 7)} a week) toward ${R.esc((p.per_day >= 0 ? B.right : B.left).name)}.<br>Active if:<br>${R.met(entry.source.active)}`;
			});
			ui.sources.appendChild(row);
			ui.srcRows.push(row);
		});
		ui.net = document.createElement("div");
		ui.net.className = "src-row net";
		ui.sources.appendChild(ui.net);
		ui.rangesBody = root.querySelector(".bop-ranges .body");
		root.querySelector(".bop-note").textContent = NOTE;
		ranges.forEach(r => {
			const row = document.createElement("div");
			const side = sideOf(r);
			row.className = "range-row";
			row.style.cssText = `--c:${colorOf(r)}`;
			row.innerHTML = `<div class="top"><i class="sw"></i><b>${R.esc(r.name)}</b><span class="sp">${span(r)}</span><span class="here-mark"></span></div>`
				+ `<div class="fx">${effectLine(r).map(t => R.esc(t)).join("<br>") || "No effect."}</div>`;
			R.setTip(row, () => rangeTip(r));
			ui.rangesBody.appendChild(row);
			ui.rangeRows[r.id] = row;
		});
		ui.actionBtns = B.actions.map(a => {
			const btn = document.createElement("button");
			btn.type = "button";
			R.setTip(btn, () => actionTip(a));
			btn.onclick = () => use(a, btn);
			ui.actions.appendChild(btn);
			return btn;
		});
		const s = st();
		if (!s.range) s.range = here().id;
		syncModifier();
		R.onChange(render);
	}

	function render() {
		const s = st();
		const r = here();
		const t = trend();
		const side = sideOf(r);
		for (const [id, el] of Object.entries(ui.segs)) el.classList.toggle("here", id === r.id);
		for (const [id, el] of Object.entries(ui.rangeRows)) {
			el.classList.toggle("here", id === r.id);
			el.querySelector(".here-mark").textContent = id === r.id ? "the balance is here" : "";
		}
		ui.marker.style.left = (s.value + 1) * 50 + "%";
		ui.readout.innerHTML = `<span class="lbl">Balance</span> <b>${whole(s.value)}</b> <span class="lbl">from -100 (${R.esc(B.left.name)}) to +100 (${R.esc(B.right.name)})</span>`;
		ui.plate.textContent = r.name;
		ui.plate.style.color = colorOf(r);
		const dir = Math.abs(t.total) < 1e-9 ? "steady" : t.total > 0 ? "right" : "left";
		const arrows = Math.abs(pts(t.total)) >= 0.5 ? 2 : 1;
		ui.trend.className = `bop-trend has-tip ${dir}`;
		ui.trend.innerHTML = dir === "steady" ? `<span class="arrow">◆</span> steady`
			: `<span class="arrow">${(dir === "right" ? "▶" : "◀").repeat(arrows)}</span> ${rate(t.total)} a day toward ${R.esc((dir === "right" ? B.right : B.left).name)}`;

		ui.current.innerHTML = `
			<div class="name" style="color:${colorOf(r)}">${R.esc(r.name)}</div>
			<div class="meta">Balance ${whole(s.value)}. Covers ${span(r)}${side ? `, favours ${R.esc(side.name)}` : ", neither side"}</div>
			<p>${R.esc(r.description)}</p>
			${r.effects_text ? `<p>${R.esc(r.effects_text)}</p>` : ""}
			${r.modifier ? `<div class="mod-line"><b>${R.esc(r.modifier.name)}</b>: ${R.esc(r.modifier.text)}</div>` : ""}`;

		t.parts.forEach((p, i) => {
			const row = ui.srcRows[i];
			row.className = `has-tip src-row ${p.active ? "on" : "off"}`;
			row.innerHTML = `<span class="n">${R.esc(p.name)}</span><span class="w ${p.per_day >= 0 ? "right" : "left"}">${p.active ? rate(p.per_day * 7) + " a week" : "idle"}</span>`;
		});
		ui.net.innerHTML = `<span class="n">Net a week</span><span class="w ${t.total >= 0 ? "right" : "left"}">${rate(t.total * 7)}</span>`;

		B.actions.forEach((a, i) => {
			const state = actionState(a);
			const d = R.num(a.delta);
			const btn = ui.actionBtns[i];
			btn.className = `has-tip bop-action ${state}`;
			btn.setAttribute("aria-disabled", state === "open" ? "false" : "true");
			const cd = cooldownLeft(a);
			const cond = a.available ? `<span class="need ${R.test(a.available) ? "met" : "unmet"}">Only while ${needText(a.available)}</span>` : "";
			btn.innerHTML = `<span class="top"><b>${R.esc(a.name)}</b>${cd > 0 ? `<span class="cd">Ready in ${R.dayText(cd)}</span>` : a.cooldown !== undefined ? `<span class="cdn">Cooldown ${R.dayText(R.fmt(R.num(a.cooldown)))}</span>` : ""}</span>`
				+ `<span class="cost">Costs ${costHtml(a)}</span><span class="fx">${effectParts(a).join(", ")}</span>${cond}`;
			void d;
		});
	}

	return {
		mount,
		reset() {
			R.S.kind.bop = { value: R.num(B.start), range: null, cd: {} };
			st().range = here().id;
			syncModifier();
		},
		tick() {
			const s = st();
			s.value = clamp(s.value + trend().total);
			settle(true);
		},
		test(cond) {
			if (cond.range !== undefined) return here().id === cond.range;
			if (cond.bop !== undefined) return (OPS[cond.bop] || OPS[">="])(st().value, R.num(cond.value));
			return undefined;
		},
		describe(cond) {
			if (cond.range !== undefined) return `Balance of power is in: ${R.esc(rangeById[cond.range]?.name || cond.range)}`;
			if (cond.bop !== undefined) return `Balance of power ${R.esc(cond.bop)} ${R.whole(R.num(cond.value) * 100)} points`;
			return undefined;
		},
	};
})());
