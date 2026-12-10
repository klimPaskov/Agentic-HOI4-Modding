// Decision category draft: click a decision to pay its cost and apply its effects. Timed decisions finish on the clock,
// cooldowns count down, and missions run a timer that ends in success or timeout.
PROTO.register("decisions", (() => {
	const R = PROTO;
	const C = R.D.decisions;
	const decisions = C.decisions || [];
	const missions = C.missions || [];
	const dById = Object.fromEntries(decisions.map(d => [d.id, d]));
	const mById = Object.fromEntries(missions.map(m => [m.id, m]));
	const resById = Object.fromEntries((R.D.resources || []).map(r => [r.id, r]));
	let dEls = {}, mEls = {};
	let stage = null;

	const fresh = () => ({ taken: {}, active: {}, cd: {}, mission: {} });
	const st = () => (R.S.kind.dec ||= fresh());
	const taken = id => st().taken[id] || 0;
	const rec = id => st().mission[id];
	const days = v => Math.max(0, Math.round(R.num(v)));
	const cdLeft = d => Math.max(0, (st().cd[d.id] || 0) - R.S.day);

	// --- decisions ------------------------------------------------------------------------------
	function costs(d) {
		return Object.entries(d.cost || {}).map(([id, amount]) => [id, R.num(amount)]);
	}
	const canPay = d => costs(d).every(([id, amount]) => (R.S.res[id] ?? 0) >= amount);

	function dstate(d) {
		if (!R.test(d.visible)) return "hidden";
		if (d.fire_once && taken(d.id) > 0) return "done";
		if (st().active[d.id]) return "active";
		if (cdLeft(d) > 0) return "cooldown";
		if (!R.test(d.available)) return "unavailable";
		if (!canPay(d)) return "unaffordable";
		return "open";
	}

	function take(d) {
		if (dstate(d) !== "open") return;
		for (const [id, amount] of costs(d)) R.addRes(id, -amount);
		st().taken[d.id] = taken(d.id) + 1;
		const cooldown = days(d.cooldown);
		if (cooldown > 0) st().cd[d.id] = R.S.day + cooldown;
		R.apply(d.effects, d.name);
		const length = days(d.days);
		if (length > 0) {
			st().active[d.id] = { left: length, total: length };
			R.log(`Took <b>${R.esc(d.name)}</b>. It takes ${length} days.`);
		} else {
			R.apply(d.complete_effects, d.name);
			R.log(`Took <b>${R.esc(d.name)}</b>.`);
		}
		autoStart();
		R.changed();
	}

	// --- missions -------------------------------------------------------------------------------
	function mstate(m) {
		const r = rec(m.id);
		if (r) return r.state;
		if (!R.test(m.visible)) return "hidden";
		if (!R.test(m.available)) return "locked";
		return "ready";
	}

	function startMission(m, auto) {
		if (rec(m.id)) return;
		const length = Math.max(1, days(m.days));
		st().mission[m.id] = { state: "active", left: length, total: length, hold: 0 };
		R.log(`${auto ? "Mission began" : "Started mission"}: <b>${R.esc(m.name)}</b>. ${length} days.`);
	}

	function autoStart() {
		for (const m of missions) {
			if (m.auto_start && !rec(m.id) && R.test(m.visible) && R.test(m.available)) startMission(m, true);
		}
	}

	function finishMission(m, r, ok) {
		r.state = ok ? "success" : "failed";
		R.apply(ok ? m.success_effects : m.timeout_effects, m.name);
		R.log(ok ? `Mission succeeded: <b>${R.esc(m.name)}</b>.` : `Mission failed, the time ran out: <b>${R.esc(m.name)}</b>.`);
		if (C.pause_on_complete !== false) R.pause();
	}

	// --- tooltips -------------------------------------------------------------------------------
	function effectsHtml(list) {
		const lines = [];
		const base = R.describeEffects(list);
		if (base) lines.push(base);
		for (const e of list || []) if (e.start_mission) lines.push(`Starts mission: <b>${R.esc(mById[e.start_mission]?.name || e.start_mission)}</b>`);
		return lines.join("<br>");
	}

	function costHtml(d) {
		const rows = costs(d);
		if (!rows.length) return "Free.";
		return "Cost:" + rows.map(([id, amount]) => {
			const ok = (R.S.res[id] ?? 0) >= amount;
			return `<br>&nbsp;&nbsp;<span class="${ok ? "met" : "unmet"}">${R.esc(R.label(id))}: ${R.fmt(amount)}</span> <span class="dim">(you have ${R.fmt(R.S.res[id] ?? 0)})</span>`;
		}).join("");
	}

	function decisionTip(d) {
		const s = dstate(d);
		const lines = [`<b>${R.esc(d.name)}</b>`];
		if (d.description) lines.push(`<i>${R.esc(d.description)}</i>`);
		if (d.visible) lines.push("Shown if:<br>" + R.met(d.visible));
		if (d.available) lines.push("Available if:<br>" + R.met(d.available));
		lines.push(costHtml(d));
		const length = days(d.days);
		if (length > 0) lines.push(`Takes ${length} days.`);
		const cooldown = days(d.cooldown);
		if (cooldown > 0) lines.push(`Can be taken again after ${cooldown} days.`);
		if (d.fire_once) lines.push("Can be taken only once.");
		if (d.effects && d.effects.length) lines.push((length > 0 ? "Effects at once:<br>" : "Effects:<br>") + effectsHtml(d.effects));
		if (d.complete_effects && d.complete_effects.length) lines.push((length > 0 ? `When it completes in ${length} days:<br>` : "Effects:<br>") + effectsHtml(d.complete_effects));
		const hint = {
			open: ["Click to take this decision.", true],
			active: [`In progress, ${st().active[d.id]?.left} days left.`, true],
			cooldown: [`Can be taken again in ${cdLeft(d)} days.`, false],
			done: ["Already taken.", true],
			unavailable: ["Its conditions are not met yet.", false],
			unaffordable: ["You cannot pay the cost yet.", false],
		}[s];
		if (hint) lines.push(`<span class="${hint[1] ? "met" : "unmet"}">${hint[0]}</span>`);
		return lines.join("<br>");
	}

	function missionTip(m) {
		const s = mstate(m);
		const r = rec(m.id);
		const lines = [`<b>${R.esc(m.name)}</b>`];
		if (m.description) lines.push(`<i>${R.esc(m.description)}</i>`);
		lines.push(`Time limit: ${days(m.days)} days.${m.auto_start ? " Starts by itself." : ""}`);
		if (m.available) lines.push("Needed to start:<br>" + R.met(m.available));
		if (m.complete) {
			const hold = days(m.hold_days);
			lines.push((hold > 1 ? `Succeeds when this holds for ${hold} days in a row:<br>` : "Succeeds as soon as:<br>") + R.met(m.complete));
			if (r && r.state === "active" && hold > 1) lines.push(`Held for ${r.hold} of ${hold} days.`);
		}
		if (m.success_effects && m.success_effects.length) lines.push("On success:<br>" + effectsHtml(m.success_effects));
		if (m.timeout_effects && m.timeout_effects.length) lines.push("If the time runs out:<br>" + effectsHtml(m.timeout_effects));
		const hint = {
			ready: ["Click Start to begin this mission.", true],
			locked: ["It cannot be started yet.", false],
			active: [`Running, ${r?.left} days left.`, true],
			success: ["Succeeded.", true],
			failed: ["Failed.", false],
		}[s];
		if (hint) lines.push(`<span class="${hint[1] ? "met" : "unmet"}">${hint[0]}</span>`);
		return lines.join("<br>");
	}

	// --- icons ----------------------------------------------------------------------------------
	function iconHtml(item) {
		const assets = R.D._assets || {};
		const src = assets["GFX_decision_" + item.icon] || assets[item.icon];
		if (src) return `<img src="${R.esc(src)}" alt="" draggable="false">`;
		const glyph = item.glyph || item.name.split(/\s+/).filter(w => /^[A-Za-z]/.test(w)).slice(0, 2).map(w => w[0].toUpperCase()).join("") || item.name[0];
		const hue = [...String(item.icon || item.id)].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 7);
		return `<span class="emblem" style="--hue:${hue}"><span>${R.esc(glyph)}</span></span>`;
	}

	function costChips(d) {
		return costs(d).map(([id, amount]) => {
			const ok = (R.S.res[id] ?? 0) >= amount;
			const ico = resById[id]?.icon || "";
			return `<span class="chip ${ok ? "ok" : "short"}"><span class="ico">${R.esc(ico)}</span>${R.fmt(amount)}</span>`;
		}).join("");
	}

	// --- render ---------------------------------------------------------------------------------
	function renderDecision(d) {
		const el = dEls[d.id];
		const s = dstate(d);
		el.hidden = s === "hidden";
		if (s === "hidden") return;
		el.className = `dec-row ${s}`;
		el.setAttribute("aria-disabled", s === "open" ? "false" : "true");
		const a = st().active[d.id];
		let status = "", pct = 0;
		if (s === "active") { status = `In progress, ${a.left} days left`; pct = 100 * (a.total - a.left) / a.total; }
		else if (s === "cooldown") {
			status = `Again in ${cdLeft(d)} days`;
			const total = Math.max(1, days(d.cooldown));
			pct = 100 * cdLeft(d) / total;
		}
		else if (s === "done") status = "Taken";
		else if (s === "unavailable") status = "Conditions not met";
		else if (s === "unaffordable") status = "Cannot afford";
		else status = d.description || "";
		el.querySelector(".dec-status").textContent = status;
		el.querySelector(".dec-bar").style.visibility = s === "active" || s === "cooldown" ? "visible" : "hidden";
		el.querySelector(".dec-bar").classList.toggle("cd", s === "cooldown");
		el.querySelector(".dec-bar i").style.width = pct + "%";
		el.querySelector(".dec-cost").innerHTML = s === "done" ? `<span class="chip taken">Taken</span>` : costChips(d);
		const n = taken(d.id);
		el.querySelector(".dec-count").textContent = n > 1 ? "x" + n : "";
	}

	function renderMission(m) {
		const el = mEls[m.id];
		const s = mstate(m);
		el.hidden = s === "hidden";
		if (s === "hidden") return;
		el.className = `mis-row ${s}`;
		const r = rec(m.id);
		const hold = days(m.hold_days);
		let status = "", pct = 0;
		if (s === "active") {
			status = `${r.left} days left` + (m.complete && hold > 1 ? `, held ${r.hold} of ${hold} days` : "");
			pct = 100 * r.left / r.total;
		} else if (s === "success") status = "Succeeded";
		else if (s === "failed") status = "Failed";
		else if (s === "locked") status = "Cannot start yet";
		else status = `${days(m.days)} days to complete`;
		el.querySelector(".mis-status").textContent = status;
		el.querySelector(".mis-bar i").style.width = pct + "%";
		el.querySelector(".mis-bar").style.visibility = s === "active" ? "visible" : "hidden";
		const button = el.querySelector(".start");
		button.hidden = s !== "ready";
		button.disabled = s !== "ready";
		el.querySelector(".mis-badge").textContent = s === "success" ? "Success" : s === "failed" ? "Failed" : "";
		el.style.order = { active: 0, ready: 1, locked: 2, success: 3, failed: 3 }[s];
	}

	function render() {
		for (const d of decisions) renderDecision(d);
		for (const m of missions) renderMission(m);
		const active = missions.filter(m => rec(m.id)?.state === "active").length;
		const head = stage.querySelector(".mis-head");
		head.querySelector(".count").textContent = active ? `${active} running` : "";
		stage.querySelector(".mis-section").hidden = missions.every(m => mstate(m) === "hidden");
		stage.querySelector(".res-strip").innerHTML = headerResources().map(id => {
			const r = resById[id];
			return `<span class="rs"><span class="ico">${R.esc(r.icon || "")}</span>${R.esc(r.label)} <b>${R.fmt(R.S.res[id])}</b>${r.max !== undefined ? `<span class="max">/${R.fmt(R.num(r.max))}</span>` : ""}</span>`;
		}).join("");
	}

	function headerResources() {
		const used = new Set();
		for (const d of decisions) for (const id of Object.keys(d.cost || {})) used.add(id);
		return (R.D.resources || []).map(r => r.id).filter(id => used.has(id));
	}

	function headerPicture() {
		const assets = R.D._assets || {};
		const p = C.picture;
		if (!p) return "";
		const src = assets[p] || assets["GFX_decision_category_" + p];
		return src ? `<img class="pic" src="${R.esc(src)}" alt="" draggable="false">` : "";
	}

	return {
		mount(root) {
			stage = root;
			root.innerHTML = `
				<div class="hoi-panel dec-window">
					<h3>${R.esc(C.title)}</h3>
					<div class="dec-head">${headerPicture()}<div class="txt"><p>${R.esc(C.description)}</p><div class="res-strip"></div></div></div>
					<div class="mis-section">
						<div class="sec-head mis-head"><span>Missions</span> <span class="count"></span></div>
						<div class="mis-list"></div>
					</div>
					<div class="sec-head"><span>Decisions</span></div>
					<div class="dec-list"></div>
				</div>`;
			dEls = {}; mEls = {};
			const dl = root.querySelector(".dec-list");
			for (const d of decisions) {
				const el = document.createElement("div");
				el.tabIndex = 0;
				el.setAttribute("role", "button");
				el.setAttribute("aria-label", d.name);
				el.innerHTML = `<div class="dec-icon">${iconHtml(d)}</div>
					<div class="dec-main"><div class="dec-name"><span>${R.esc(d.name)}</span> <span class="dec-count"></span></div><div class="dec-status"></div><div class="dec-bar"><i></i></div></div>
					<div class="dec-cost"></div>`;
				R.setTip(el, () => decisionTip(d));
				el.onclick = () => take(d);
				el.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); take(d); } };
				dl.appendChild(el);
				dEls[d.id] = el;
			}
			const ml = root.querySelector(".mis-list");
			for (const m of missions) {
				const el = document.createElement("div");
				el.innerHTML = `<div class="dec-icon">${iconHtml(m)}</div>
					<div class="dec-main"><div class="dec-name"><span>${R.esc(m.name)}</span> <span class="mis-badge"></span></div><div class="mis-status"></div><div class="mis-bar"><i></i></div></div>
					<div class="mis-act"><button class="hoi-btn start">Start</button></div>`;
				R.setTip(el, () => missionTip(m));
				el.querySelector(".start").onclick = ev => { ev.stopPropagation(); if (mstate(m) === "ready") { startMission(m, false); R.changed(); } };
				ml.appendChild(el);
				mEls[m.id] = el;
			}
			autoStart();
			R.onChange(render);
		},
		tick() {
			const s = st();
			for (const id of Object.keys(s.active)) {
				const a = s.active[id];
				a.left -= 1;
				if (a.left <= 0) {
					delete s.active[id];
					const d = dById[id];
					R.apply(d.complete_effects, d.name);
					R.log(`Completed <b>${R.esc(d.name)}</b>.`);
				}
			}
			for (const m of missions) {
				const r = rec(m.id);
				if (!r || r.state !== "active") continue;
				const need = Math.max(1, days(m.hold_days));
				if (m.complete && R.test(m.complete)) r.hold += 1; else r.hold = 0;
				if (m.complete && r.hold >= need) { finishMission(m, r, true); continue; }
				r.left -= 1;
				if (r.left <= 0) finishMission(m, r, false);
			}
			autoStart();
		},
		reset() { R.S.kind.dec = fresh(); autoStart(); },
		apply(e) {
			if (e.start_mission && mById[e.start_mission]) startMission(mById[e.start_mission], true);
		},
		// A `text` condition is only stated by the draft, so it counts as met.
		test(cond) {
			if (cond.text !== undefined) return true;
			if (cond.decision) return taken(cond.decision) > 0;
			if (cond.mission) return (rec(cond.mission)?.state ?? "") === cond.state;
			return undefined;
		},
		describe(cond) {
			if (cond.decision) return `Has taken decision: ${R.esc(dById[cond.decision]?.name || cond.decision)}`;
			if (cond.mission) return `Mission ${R.esc(mById[cond.mission]?.name || cond.mission)} is ${R.esc(cond.state)}`;
			return undefined;
		},
	};
})());
