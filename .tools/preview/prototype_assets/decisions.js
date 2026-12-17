// Decision category draft: click a decision to pay its cost and apply its effects. Timed decisions finish on the clock,
// cooldowns count down, and missions run a timer that ends in success or timeout. Every refused click says why.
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
	// A mission's time left follows its live time limit, so a moved slider reaches a mission that already runs.
	const left = m => { const r = rec(m.id); return Math.max(0, days(m.days) - (r ? r.age : 0)); };
	// Text with {$number_id} shows the live value of that key number.
	const tpl = text => String(text ?? "").replace(/\{\$([a-z0-9_]+)\}/g, (_, id) => R.fmt(R.num("$" + id)));
	const plain = html => html.replace(/<br>/g, "; ");

	// --- conditions and reasons -------------------------------------------------------------------
	function reasonOf(cond) {
		if (cond.resource) return `${R.esc(R.label(cond.resource))} ${R.esc(cond.op || ">=")} ${R.fmt(R.num(cond.value))} (now ${R.shownVs(R.S.res[cond.resource] ?? 0, R.num(cond.value))})`;
		return R.describeCond(cond);
	}
	// The parts of a condition that are not met, as text.
	function unmet(cond) {
		if (!cond) return [];
		if (Array.isArray(cond)) return cond.flatMap(unmet);
		if (cond.all) return cond.all.flatMap(unmet);
		if (R.test(cond)) return [];
		return [reasonOf(cond)];
	}

	// --- decisions ------------------------------------------------------------------------------
	function costs(d) {
		return Object.entries(d.cost || {}).map(([id, amount]) => [id, R.num(amount)]);
	}
	const shortCosts = d => costs(d).filter(([id, amount]) => (R.S.res[id] ?? 0) < amount);
	const canPay = d => shortCosts(d).length === 0;

	function dstate(d) {
		if (!R.test(d.visible)) return "hidden";
		if (d.fire_once && taken(d.id) > 0) return "done";
		if (st().active[d.id]) return "active";
		if (cdLeft(d) > 0) return "cooldown";
		if (!R.test(d.available)) return "unavailable";
		if (!canPay(d)) return "unaffordable";
		return "open";
	}

	// Every reason the decision cannot be taken now: unmet conditions first, then the costs that are too high.
	function blockers(d) {
		const out = unmet(d.available);
		for (const [id, amount] of shortCosts(d)) {
			const text = `Needs ${R.fmt(amount)} ${R.esc(R.label(id))} (you have ${R.shownVs(R.S.res[id] ?? 0, amount)})`;
			if (!out.some(o => o.startsWith(R.esc(R.label(id)) + " ") )) out.push(text);
		}
		return out;
	}

	function whyNot(d) {
		const s = dstate(d);
		if (s === "cooldown") return `${R.esc(d.name)} is on cooldown: again in ${R.dayText(cdLeft(d))}`;
		if (s === "active") return `${R.esc(d.name)} is already in progress, ${R.dayText(st().active[d.id].left)} left`;
		if (s === "done") return `${R.esc(d.name)} can be taken only once`;
		return `${R.esc(d.name)}: ` + blockers(d).join("; ");
	}

	function take(d, el) {
		const s = dstate(d);
		if (s !== "open") { if (s !== "hidden") R.refuse(el, whyNot(d)); return; }
		for (const [id, amount] of costs(d)) R.addRes(id, -amount);
		st().taken[d.id] = taken(d.id) + 1;
		const cooldown = days(d.cooldown);
		if (cooldown > 0) st().cd[d.id] = R.S.day + cooldown;
		R.apply(d.effects, d.name);
		const length = days(d.days);
		if (length > 0) {
			st().active[d.id] = { left: length, total: length };
			R.log(`Took <b>${R.esc(d.name)}</b>. It takes ${R.dayText(length)}.`);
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
		st().mission[m.id] = { state: "active", age: 0, hold: 0 };
		R.log(`${auto ? "Mission began" : "Started mission"}: <b>${R.esc(m.name)}</b>. ${R.dayText(length)}.`);
	}

	function autoStart() {
		for (const m of missions) {
			if (m.auto_start && !rec(m.id) && R.test(m.visible) && R.test(m.available)) startMission(m, true);
		}
	}

	function effectsInline(list) { return plain(effectsHtml(list)); }

	function finishMission(m, r, ok) {
		r.state = ok ? "success" : "failed";
		R.apply(ok ? m.success_effects : m.timeout_effects, m.name);
		const result = effectsInline(ok ? m.success_effects : m.timeout_effects);
		if (ok) R.log(`Mission succeeded: <b>${R.esc(m.name)}</b>.${result ? " Reward: " + result + "." : ""}`);
		else R.log(`Mission failed, the time ran out: <b>${R.esc(m.name)}</b>.${result ? " Penalty: " + result + "." : ""}`);
		if (C.pause_on_complete !== false) { R.pause(); R.log("The clock is paused: a mission has ended."); }
	}

	function whyLocked(m) {
		const out = unmet(m.available);
		return out.length ? "Needs: " + out.join("; ") : "It cannot be started yet";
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
		// A decision that is taken has been paid (and while it is on cooldown it cannot be taken): its cost is not set against the balance left after paying.
		const paid = ["done", "active", "cooldown"].includes(dstate(d));
		if (paid) return "Cost, paid:" + rows.map(([id, amount]) => `<br>&nbsp;&nbsp;<span class="paid">${R.esc(R.label(id))}: ${R.fmt(amount)}</span>`).join("");
		return "Cost:" + rows.map(([id, amount]) => {
			const ok = (R.S.res[id] ?? 0) >= amount;
			return `<br>&nbsp;&nbsp;<span class="${ok ? "met" : "unmet"}">${R.esc(R.label(id))}: ${R.fmt(amount)}</span> <span class="dim">(you have ${R.shownVs(R.S.res[id] ?? 0, amount)})</span>`;
		}).join("");
	}

	function decisionTip(d) {
		const s = dstate(d);
		const lines = [`<b>${R.esc(d.name)}</b>`];
		if (d.description) lines.push(`<i>${R.esc(tpl(d.description))}</i>`);
		if (d.visible) lines.push("Shown if:<br>" + R.met(d.visible));
		lines.push("Requires:<br>" + (d.available ? R.met(d.available) : `<span class="met">Nothing</span>`));
		lines.push(costHtml(d));
		const length = days(d.days);
		if (length > 0) lines.push(`Takes ${R.dayText(length)}.`);
		const cooldown = days(d.cooldown);
		if (cooldown > 0) lines.push(`Cooldown: ${R.dayText(cooldown)} after it is taken.`);
		if (d.fire_once) lines.push("Can be taken only once.");
		if (d.effects && d.effects.length) lines.push((length > 0 ? "Effects at once:<br>" : "Effects:<br>") + effectsHtml(d.effects));
		if (d.complete_effects && d.complete_effects.length) lines.push((length > 0 ? `When it completes in ${R.dayText(length)}:<br>` : "Effects:<br>") + effectsHtml(d.complete_effects));
		const hint = {
			open: ["Click to take this decision.", true],
			active: [`In progress, ${R.dayText(st().active[d.id]?.left)} left.`, true],
			cooldown: [`On cooldown: can be taken again in ${R.dayText(cdLeft(d))}.`, false],
			done: ["Already taken.", true],
			unavailable: [blockers(d).join("<br>"), false],
			unaffordable: [blockers(d).join("<br>"), false],
		}[s];
		if (hint) lines.push(`<span class="${hint[1] ? "met" : "unmet"}">${hint[0]}</span>`);
		return lines.join("<br>");
	}

	function missionTip(m) {
		const s = mstate(m);
		const r = rec(m.id);
		const lines = [`<b>${R.esc(m.name)}</b>`];
		if (m.description) lines.push(`<i>${R.esc(tpl(m.description))}</i>`);
		lines.push(`Time limit: ${R.dayText(days(m.days))}.${m.auto_start ? " Starts by itself." : ""}`);
		if (s === "active") lines.push(`<span class="met">Time left: ${R.dayText(left(m))}.</span>`);
		lines.push("Needed to start:<br>" + (m.available ? R.met(m.available) : `<span class="met">Nothing</span>`));
		if (m.complete) {
			const hold = days(m.hold_days);
			lines.push((hold > 1 ? `Needed to succeed, held for ${R.dayText(hold)} in a row:<br>` : "Needed to succeed:<br>") + R.met(m.complete));
			if (r && r.state === "active" && hold > 1) lines.push(`Held for ${r.hold} of ${R.dayText(hold)}.`);
		}
		if (m.success_effects && m.success_effects.length) lines.push("Reward on success:<br>" + effectsHtml(m.success_effects));
		if (m.timeout_effects && m.timeout_effects.length) lines.push("Penalty if the time runs out:<br>" + effectsHtml(m.timeout_effects));
		const hint = {
			ready: ["Click Start to begin this mission.", true],
			locked: [whyLocked(m), false],
			active: [`Running, ${R.dayText(left(m))} left.`, true],
			success: ["Succeeded.", true],
			failed: ["Failed: the time ran out.", false],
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
		const paid = ["done", "active", "cooldown"].includes(dstate(d));
		return costs(d).map(([id, amount]) => {
			const ok = paid || (R.S.res[id] ?? 0) >= amount;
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
		el.className = `dec-row ${s} has-tip`;
		el.setAttribute("aria-disabled", s === "open" ? "false" : "true");
		const a = st().active[d.id];
		let status = "", pct = 0;
		if (s === "active") { status = `In progress, ${R.dayText(a.left)} left`; pct = 100 * (a.total - a.left) / a.total; }
		else if (s === "cooldown") {
			status = `Again in ${R.dayText(cdLeft(d))}`;
			const total = Math.max(1, days(d.cooldown));
			pct = 100 * cdLeft(d) / total;
		}
		else if (s === "done") status = "Taken";
		else if (s === "unavailable" || s === "unaffordable") status = plain(blockers(d).join("<br>"));
		else status = R.esc(tpl(d.description || ""));
		const statusEl = el.querySelector(".dec-status");
		statusEl.innerHTML = status;
		statusEl.classList.toggle("why", s === "unavailable" || s === "unaffordable");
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
		el.className = `mis-row ${s} has-tip`;
		const r = rec(m.id);
		const hold = days(m.hold_days);
		let status = "", pct = 0;
		if (s === "active") {
			status = `${R.dayText(left(m))} left` + (m.complete && hold > 1 ? `, held ${r.hold} of ${R.dayText(hold)}` : "");
			pct = 100 * left(m) / Math.max(1, days(m.days));
		} else if (s === "success") status = "Reward paid";
		else if (s === "failed") status = "The time ran out";
		else if (s === "locked") status = whyLocked(m);
		else status = `${R.dayText(days(m.days))} to complete`;
		const win = m.success_effects && m.success_effects.length ? `Reward: ${effectsInline(m.success_effects)}` : "";
		const lose = m.timeout_effects && m.timeout_effects.length ? `Penalty: ${effectsInline(m.timeout_effects)}` : "";
		el.querySelector(".mis-status").innerHTML = status;
		el.querySelector(".mis-stakes").innerHTML = s === "success" ? win : s === "failed" ? lose : [win, lose].filter(Boolean).join(" &middot; ");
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
			return `<span class="rs"><span class="ico">${R.esc(r.icon || "")}</span>${R.esc(r.label)} <b>${R.amount(R.S.res[id])}</b>${r.max !== undefined ? `<span class="max">/${R.whole(R.num(r.max))}</span>` : ""}</span>`;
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
				el.onclick = () => take(d, el);
				// Enter takes the decision. Space is the clock's alone.
				el.onkeydown = ev => { if (ev.key === "Enter") { ev.preventDefault(); take(d, el); } };
				dl.appendChild(el);
				dEls[d.id] = el;
			}
			const ml = root.querySelector(".mis-list");
			for (const m of missions) {
				const el = document.createElement("div");
				el.innerHTML = `<div class="dec-icon">${iconHtml(m)}</div>
					<div class="dec-main"><div class="dec-name"><span>${R.esc(m.name)}</span> <span class="mis-badge"></span></div><div class="mis-status"></div><div class="mis-stakes"></div><div class="mis-bar"><i></i></div></div>
					<div class="mis-act"><button class="hoi-btn start">Start</button></div>`;
				R.setTip(el, () => missionTip(m));
				el.onclick = () => {
					const s = mstate(m);
					if (s === "locked") R.refuse(el, `${R.esc(m.name)}: ${whyLocked(m)}`);
					else if (s === "active") R.refuse(el, `${R.esc(m.name)} is already running, ${R.dayText(left(m))} left`);
				};
				el.querySelector(".start").onclick = ev => {
					ev.stopPropagation();
					if (mstate(m) === "ready") { startMission(m, false); R.changed(); }
					else R.refuse(el.querySelector(".start"), `${R.esc(m.name)}: ${whyLocked(m)}`);
				};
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
				r.age += 1;
				if (left(m) <= 0) finishMission(m, r, false);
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
