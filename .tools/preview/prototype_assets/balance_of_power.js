// Balance of power draft: a bar with two sides and ranges, a marker that drifts every day, sources that push it
// and actions that pay to push it. The range the marker sits in gives its modifier, shown under Active effects.
PROTO.register("balance_of_power", (() => {
	const R = PROTO;
	const B = R.D.balance_of_power;
	const BOP_SOURCE = "bop";
	const OPS = { ">": (a, b) => a > b, ">=": (a, b) => a >= b, "<": (a, b) => a < b, "<=": (a, b) => a <= b, "=": (a, b) => a === b, "!=": (a, b) => a !== b };
	const CENTER_COLOR = "#7b858c";
	const ranges = B.ranges.slice().sort((a, b) => a.min - b.min);
	const rangeById = Object.fromEntries(ranges.map(r => [r.id, r]));
	let ui = null;

	const st = () => (R.S.kind.bop ||= { value: R.num(B.start), range: null, cd: {} });
	const clamp = v => Math.max(-1, Math.min(1, v));
	const pts = v => Math.round(v * 1000) / 10;
	const ptsText = v => (pts(v) > 0 ? "+" : "") + pts(v);
	const span = r => `${pts(r.min)} to ${pts(r.max)}`;

	function rangeOf(v) {
		for (const r of ranges) if (v >= r.min && v < r.max) return r;
		return v < 0 ? ranges[0] : ranges[ranges.length - 1];
	}
	const here = () => rangeOf(st().value);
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
		const r = here();
		if (st().range === r.id) return;
		st().range = r.id;
		syncModifier();
		if (announce) {
			const side = sideOf(r);
			R.log(`The balance enters <b>${R.esc(r.name)}</b>${side ? ` (${R.esc(side.name)})` : ""}.${r.modifier ? ` Gains <b>${R.esc(r.modifier.name)}</b>.` : ""}`);
		}
	}

	// --- actions ----------------------------------------------------------------------------------
	const cooldownLeft = a => Math.max(0, (st().cd[a.id] || 0) - R.S.day);
	const affordable = a => Object.entries(a.cost || {}).every(([id, v]) => (R.S.res[id] ?? 0) >= R.num(v));
	function actionState(a) {
		if (cooldownLeft(a) > 0) return "cooldown";
		if (!R.test(a.available)) return "unavailable";
		if (!affordable(a)) return "poor";
		return "open";
	}

	function costHtml(a) {
		const entries = Object.entries(a.cost || {});
		if (!entries.length) return "Free";
		return entries.map(([id, v]) => `<span class="${(R.S.res[id] ?? 0) >= R.num(v) ? "met" : "unmet"}">${R.esc(R.label(id))} ${R.fmt(R.num(v))}</span>`).join(", ");
	}

	function actionTip(a) {
		const s = actionState(a);
		const d = R.num(a.delta);
		const lines = [`<b>${R.esc(a.name)}</b>`, `<i>${R.esc(a.description)}</i>`];
		lines.push(`Pushes the balance toward ${R.esc((d >= 0 ? B.right : B.left).name)} by <span class="${d >= 0 ? "pos" : "neg"}">${R.esc(pts(Math.abs(d)))}</span> points.`);
		lines.push("Cost: " + costHtml(a));
		if (a.cooldown !== undefined) lines.push(`Cooldown: ${R.fmt(R.num(a.cooldown))} days`);
		if (a.available) lines.push("Available if:<br>" + R.met(a.available));
		if (a.effects && a.effects.length) lines.push("Also:<br>" + R.describeEffects(a.effects));
		const hint = { open: "Click to do this.", cooldown: `Ready again in ${cooldownLeft(a)} days.`, unavailable: "Its conditions are not met.", poor: "You cannot pay the cost yet." }[s];
		lines.push(`<span class="${s === "open" ? "met" : "unmet"}">${hint}</span>`);
		return lines.join("<br>");
	}

	function use(a) {
		if (actionState(a) !== "open") return;
		for (const [id, v] of Object.entries(a.cost || {})) R.addRes(id, -R.num(v));
		const d = R.num(a.delta);
		st().value = clamp(st().value + d);
		if (a.cooldown !== undefined) st().cd[a.id] = R.S.day + Math.round(R.num(a.cooldown));
		R.apply(a.effects, a.name);
		R.log(`<b>${R.esc(a.name)}</b>: the balance moves ${R.esc(pts(Math.abs(d)))} points toward ${R.esc((d >= 0 ? B.right : B.left).name)}.`);
		settle(true);
		R.changed();
	}

	// --- tooltips ---------------------------------------------------------------------------------
	function rangeTip(r) {
		const side = sideOf(r);
		const lines = [`<b>${R.esc(r.name)}</b>`, `Covers ${span(r)} points${side ? `, favours ${R.esc(side.name)}` : ", neither side"}.`, `<i>${R.esc(r.description)}</i>`];
		if (r.effects_text) lines.push(R.esc(r.effects_text));
		if (r.modifier) lines.push(`Modifier <b>${R.esc(r.modifier.name)}</b>: ${R.esc(r.modifier.text)}`);
		lines.push(here().id === r.id ? `<span class="met">The balance is here now.</span>` : `<span class="unmet">Its modifier is not active.</span>`);
		return lines.join("<br>");
	}

	function markerTip() {
		const t = trend();
		const lines = [`<b>Balance ${ptsText(st().value)}</b> (value ${Math.round(st().value * 1000) / 1000})`, `In <b>${R.esc(here().name)}</b>.`, "Daily push, in points:"];
		for (const p of t.parts) lines.push(`&nbsp;&nbsp;<span class="${p.active ? (p.per_day >= 0 ? "pos" : "neg") : "unmet"}">${R.esc(p.name)} ${p.active ? ptsText(p.per_day) : "(idle)"}</span>`);
		lines.push(`Total <b>${ptsText(t.total)}</b> a day, <b>${ptsText(t.total * 7)}</b> a week.`);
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
		const ticks = [-1, ...ranges.slice(1).map(r => r.min), 1];
		root.innerHTML = `
			<div class="hoi-panel bop-window" style="--left:${B.left.color};--right:${B.right.color}">
				<h3>${R.esc(B.title || R.D.title)}</h3>
				<div class="bop-readout"></div>
				<div class="bop-row">
					<div class="bop-side left has-tip" tabindex="0"><div class="icon">${iconHtml(B.left)}</div><div class="plate">${R.esc(B.left.name)}</div></div>
					<div class="bop-barwrap">
						<div class="bop-bar">${ranges.map(r => {
							const mid = Math.abs((r.min + r.max) / 2);
							return `<div class="seg has-tip" tabindex="0" data-range="${R.esc(r.id)}" style="flex:${r.max - r.min} 1 0;--c:${colorOf(r)};--dark:${(0.5 - 0.5 * mid).toFixed(2)}"><span>${R.esc(r.name)}</span></div>`;
						}).join("")}<div class="marker has-tip" tabindex="0" aria-label="Current balance"><i class="line"></i><i class="diamond"></i></div></div>
						<div class="bop-ticks">${ticks.map((t, i) => `<span style="left:${(t + 1) * 50}%" class="${i === 0 ? "first" : i === ticks.length - 1 ? "last" : ""}">${pts(t)}</span>`).join("")}</div>
						<div class="bop-trend has-tip" tabindex="0"></div>
					</div>
					<div class="bop-side right has-tip" tabindex="0"><div class="icon">${iconHtml(B.right)}</div><div class="plate">${R.esc(B.right.name)}</div></div>
				</div>
				<div class="bop-lower">
					<section class="bop-current"><h4>Current range</h4><div class="body"></div></section>
					<section class="bop-sources"><h4>Sources</h4><div class="body"></div></section>
					<section class="bop-actions"><h4>Actions</h4><div class="body"></div></section>
				</div>
			</div>`;
		ui = {
			readout: root.querySelector(".bop-readout"),
			marker: root.querySelector(".marker"),
			trend: root.querySelector(".bop-trend"),
			current: root.querySelector(".bop-current .body"),
			sources: root.querySelector(".bop-sources .body"),
			actions: root.querySelector(".bop-actions .body"),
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
		ui.srcRows = [];
		const names = [{ drift: true }, ...B.sources.map(src => ({ source: src }))];
		names.forEach((entry, i) => {
			const row = document.createElement("div");
			R.setTip(row, () => {
				const p = trend().parts[i];
				return entry.drift
					? `<b>Drift</b><br>The balance moves ${ptsText(p.per_day)} points a day with nothing else acting.`
					: `<b>${R.esc(p.name)}</b><br>${ptsText(p.per_day)} points a day (${ptsText(p.per_day * 7)} a week) toward ${R.esc((p.per_day >= 0 ? B.right : B.left).name)}.<br>Active if:<br>${R.met(entry.source.active)}`;
			});
			ui.sources.appendChild(row);
			ui.srcRows.push(row);
		});
		ui.net = document.createElement("div");
		ui.net.className = "src-row net";
		ui.sources.appendChild(ui.net);
		ui.actionBtns = B.actions.map(a => {
			const btn = document.createElement("button");
			btn.type = "button";
			R.setTip(btn, () => actionTip(a));
			btn.onclick = () => use(a);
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
		ui.marker.style.left = (s.value + 1) * 50 + "%";
		ui.readout.innerHTML = `<span class="lbl">Balance</span> <b>${ptsText(s.value)}</b> <span class="lbl">in</span> <b style="color:${colorOf(r)}">${R.esc(r.name)}</b>`;
		const dir = Math.abs(t.total) < 1e-9 ? "steady" : t.total > 0 ? "right" : "left";
		const arrows = Math.abs(pts(t.total)) >= 0.5 ? 2 : 1;
		ui.trend.className = `bop-trend has-tip ${dir}`;
		ui.trend.style.left = Math.min(92, Math.max(8, (s.value + 1) * 50)) + "%";
		ui.trend.innerHTML = dir === "steady" ? `<span class="arrow">◆</span> steady` : `<span class="arrow">${(dir === "right" ? "▶" : "◀").repeat(arrows)}</span> ${ptsText(t.total)} a day`;

		ui.current.innerHTML = `
			<div class="name" style="color:${colorOf(r)}">${R.esc(r.name)}</div>
			<div class="meta">Covers ${span(r)} points${side ? `, favours ${R.esc(side.name)}` : ""}</div>
			<p>${R.esc(r.description)}</p>
			${r.effects_text ? `<p>${R.esc(r.effects_text)}</p>` : ""}
			${r.modifier ? `<div class="mod-line"><b>${R.esc(r.modifier.name)}</b>: ${R.esc(r.modifier.text)}</div>` : `<div class="mod-line none">No modifier in this range.</div>`}`;

		t.parts.forEach((p, i) => {
			const row = ui.srcRows[i];
			row.className = `has-tip src-row ${p.active ? "on" : "off"}`;
			row.innerHTML = `<span class="n">${R.esc(p.name)}</span><span class="w ${p.per_day >= 0 ? "right" : "left"}">${p.active ? ptsText(p.per_day * 7) : "idle"}</span>`;
		});
		ui.net.innerHTML = `<span class="n">Net a week</span><span class="w ${t.total >= 0 ? "right" : "left"}">${ptsText(t.total * 7)}</span>`;

		B.actions.forEach((a, i) => {
			const state = actionState(a);
			const d = R.num(a.delta);
			const btn = ui.actionBtns[i];
			btn.className = `hoi-btn has-tip bop-action ${state === "open" ? "" : "disabled"} ${d >= 0 ? "to-right" : "to-left"}`;
			btn.setAttribute("aria-disabled", state === "open" ? "false" : "true");
			const cd = cooldownLeft(a);
			btn.innerHTML = `<span class="top"><b>${R.esc(a.name)}</b><span class="push">${d >= 0 ? "▶" : "◀"} ${R.esc(pts(Math.abs(d)))}</span></span><span class="cost">${costHtml(a)}</span>${cd > 0 ? `<span class="cd">Ready in ${cd} days</span>` : ""}`;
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
			if (cond.bop !== undefined) return `Balance of power ${R.esc(cond.bop)} ${pts(R.num(cond.value))} points`;
			return undefined;
		},
	};
})());
