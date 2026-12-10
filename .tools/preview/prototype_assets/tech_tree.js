// Research tree draft: put an open technology into a free slot, each day every slot gains progress,
// a finished technology applies its effects and opens the next ones. Researching ahead of the year costs time.
PROTO.register("tech_tree", (() => {
	const R = PROTO;
	const T = R.D.tech_tree;
	const BW = 178, BH = 62, XU = 216, YU = 84, PAD = 22;
	const byId = Object.fromEntries(T.techs.map(t => [t.id, t]));
	const folderById = Object.fromEntries(T.folders.map(f => [f.id, f]));
	const folderIndex = Object.fromEntries(T.folders.map((f, i) => [f.id, i]));
	const START = R.D.start_date ? new Date(R.D.start_date + "T12:00:00Z") : new Date(Date.UTC(1936, 0, 1, 12));
	let els = {};
	let tabs = {};
	let stage = null;
	let flash = 0;

	const st = () => (R.S.kind.tech ||= { done: {}, active: [], prog: {}, extra: 0, folder: T.folders[0].id });
	const done = id => st().done[id] !== undefined;
	const researching = id => st().active.includes(id);
	const capacity = () => Math.max(1, Math.round(R.num(T.slots)) + st().extra);
	const year = () => new Date(START.getTime() + R.S.day * 86400000).getUTCFullYear();
	const ahead = t => Math.max(0, t.year - year());
	const penaltyOf = t => ahead(t) * R.num(T.ahead_penalty_per_year);
	const plainDays = t => Math.max(1, R.num(T.base_days) * R.num(t.cost));
	const needDays = t => plainDays(t) * (1 + penaltyOf(t));
	const progress = t => st().prog[t.id] || 0;
	const daysLeft = t => Math.ceil((1 - progress(t)) * needDays(t));
	const excluded = t => (t.xor || []).some(id => done(id) || researching(id));
	const prereqsMet = t => (t.prerequisites || []).every(done);

	function state(t) {
		if (done(t.id)) return "done";
		if (researching(t.id)) return "researching";
		if (excluded(t)) return "excluded";
		if (!prereqsMet(t)) return "locked";
		if (!R.test(t.available)) return "unavailable";
		return "open";
	}

	function iconHtml(t) {
		const src = (R.D._assets || {})[t.icon];
		if (src) return `<img src="${R.esc(src)}" alt="" draggable="false">`;
		const glyph = t.glyph || t.name.split(/\s+/).filter(w => /^[A-Z]/.test(w)).slice(0, 2).map(w => w[0]).join("") || t.name[0];
		return `<span class="glyph">${R.esc(glyph)}</span>`;
	}

	function effectLines(t) {
		const lines = [];
		for (const e of t.effects || []) {
			if (e.add_slot !== undefined) lines.push(`Research slots: <span class="pos">+${R.fmt(R.num(e.add_slot))}</span>`);
		}
		const rest = R.describeEffects((t.effects || []).filter(e => e.add_slot === undefined));
		return (rest ? [rest] : []).concat(lines).join("<br>");
	}

	function tipFor(t) {
		const s = state(t);
		const years = ahead(t);
		const pen = penaltyOf(t);
		const lines = [`<b>${R.esc(t.name)}</b> <span class="dim">${t.year}, ${R.esc(folderById[t.folder].name)}</span>`];
		if (t.description) lines.push(`<i>${R.esc(t.description)}</i>`);
		lines.push(`Cost: ${R.fmt(R.num(t.cost))} x ${R.fmt(R.num(T.base_days))} base days = <b>${Math.round(plainDays(t))} days</b>`);
		if (years > 0) lines.push(`<span class="unmet">${years} year${years > 1 ? "s" : ""} ahead of time: +${Math.round(pen * 100)}% time, <b>${Math.round(needDays(t))} days</b> now</span>`);
		else lines.push(`<span class="met">On time or late: no penalty.</span>`);
		if (progress(t) > 0 && s !== "done") lines.push(`Progress kept: ${Math.round(progress(t) * 100)}%, ${daysLeft(t)} days left.`);
		if (t.prerequisites && t.prerequisites.length) {
			lines.push("Requires:" + t.prerequisites.map(id => `<br>&nbsp;&nbsp;<span class="${done(id) ? "met" : "unmet"}">${R.esc(byId[id]?.name || id)}</span>`).join(""));
		}
		if (t.xor && t.xor.length) lines.push(`Excludes: <span class="${excluded(t) ? "unmet" : "met"}">${t.xor.map(id => R.esc(byId[id]?.name || id)).join(", ")}</span>`);
		if (t.available) lines.push("Available if:<br>" + R.met(t.available));
		const fx = effectLines(t);
		if (fx) lines.push("Effects:<br>" + fx);
		const free = capacity() - st().active.length;
		const hint = {
			open: free > 0 ? "Click to research." : "Click to research. No free slot: cancel one first.",
			researching: "In a slot. Click to cancel, its progress is kept.",
			done: "Researched.",
			locked: "Research the required technologies first.",
			excluded: "An exclusive technology was chosen.",
			unavailable: "Its conditions are not met yet.",
		}[s];
		lines.push(`<span class="${s === "open" || s === "done" ? "met" : "unmet"}">${hint}</span>`);
		return lines.join("<br>");
	}

	function pos(t) { return { left: t.x * XU + PAD, top: t.y * YU + PAD }; }

	function folderTechs() { return T.techs.filter(t => t.folder === st().folder); }

	function drawLines(svg, width, height) {
		svg.setAttribute("width", width);
		svg.setAttribute("height", height);
		const list = folderTechs();
		const parts = [];
		for (const t of list) {
			const to = pos(t);
			for (const id of t.prerequisites || []) {
				const p = byId[id];
				if (!p || p.folder !== t.folder) continue;
				const from = pos(p);
				const cls = `link ${done(id) ? "lit" : ""}`;
				if (to.left > from.left) {
					const x1 = from.left + BW, y1 = from.top + BH / 2, x2 = to.left, y2 = to.top + BH / 2;
					const mid = x2 - (XU - BW) / 2;
					parts.push(`<path class="${cls}" d="M${x1},${y1} H${mid} V${y2} H${x2}"/>`);
				} else {
					const x1 = from.left + BW / 2, y1 = from.top + BH, x2 = to.left + BW / 2, y2 = to.top;
					const mid = (y1 + y2) / 2;
					parts.push(`<path class="${cls}" d="M${x1},${y1} V${mid} H${x2} V${y2}"/>`);
				}
			}
			for (const id of t.xor || []) {
				const o = byId[id];
				if (!o || o.folder !== t.folder || id < t.id) continue;
				const a = pos(t), b = pos(o);
				const ax = a.left + BW / 2, ay = a.top + BH / 2, bx = b.left + BW / 2, by = b.top + BH / 2;
				parts.push(`<path class="excl-line" d="M${ax},${ay} L${bx},${by}"/><g class="excl" transform="translate(${(ax + bx) / 2},${(ay + by) / 2})"><circle r="9"/><path d="M-4,-4 L4,4 M4,-4 L-4,4"/></g>`);
			}
		}
		svg.innerHTML = parts.join("");
	}

	function renderSlots() {
		const box = stage.querySelector(".slots");
		const cap = capacity();
		const active = st().active;
		let html = "";
		for (let i = 0; i < cap; i++) {
			const t = byId[active[i]];
			if (t) {
				const need = needDays(t);
				html += `<div class="slot busy has-tip f${folderIndex[t.folder] % 3}" data-id="${t.id}" tabindex="0"><div class="sicon">${iconHtml(t)}</div><div class="sbody"><b>${R.esc(t.name)}</b><span class="sleft">${daysLeft(t)} days left${ahead(t) ? `, +${Math.round(penaltyOf(t) * 100)}% ahead` : ""}</span><span class="pbar"><i style="width:${Math.min(100, 100 * progress(t))}%"></i></span></div><button class="hoi-btn cancel" title="Cancel, the progress is kept" aria-label="Cancel ${R.esc(t.name)}">x</button></div>`;
			} else {
				html += `<div class="slot free${flash ? " nope" : ""}"><div class="sicon"></div><div class="sbody"><span class="dim">Free slot</span><span class="sleft">Pick an open technology.</span></div></div>`;
			}
		}
		box.innerHTML = html;
		box.querySelectorAll(".slot.busy").forEach(el => {
			const t = byId[el.dataset.id];
			R.setTip(el, () => tipFor(t));
			el.querySelector(".cancel").onclick = ev => { ev.stopPropagation(); stop(t); };
		});
	}

	function renderTabs() {
		for (const f of T.folders) {
			const list = T.techs.filter(t => t.folder === f.id);
			const n = list.filter(t => done(t.id)).length;
			const busy = list.filter(t => researching(t.id)).length;
			const tab = tabs[f.id];
			tab.classList.toggle("on", st().folder === f.id);
			tab.querySelector(".count").textContent = `${n}/${list.length}${busy ? " *" : ""}`;
		}
	}

	function render() {
		renderSlots();
		renderTabs();
		const list = folderTechs();
		const svg = stage.querySelector("svg.links");
		const maxX = Math.max(...list.map(t => t.x)), maxY = Math.max(...list.map(t => t.y));
		const w = maxX * XU + BW + PAD * 2, h = maxY * YU + BH + PAD * 2;
		const tree = stage.querySelector(".tree");
		tree.style.width = w + "px";
		tree.style.height = h + "px";
		drawLines(svg, w, h);
		for (const t of T.techs) {
			const el = els[t.id];
			const here = t.folder === st().folder;
			el.style.display = here ? "" : "none";
			if (!here) continue;
			const s = state(t);
			const isAhead = ahead(t) > 0 && !done(t.id);
			el.className = `tech has-tip f${folderIndex[t.folder] % 3} ${s}${isAhead ? " ahead" : ""}`;
			el.setAttribute("aria-disabled", s === "open" || s === "researching" ? "false" : "true");
			el.querySelector(".yr").textContent = t.year;
			const note = el.querySelector(".note");
			note.textContent = s === "done" ? "Researched" : s === "researching" ? `${daysLeft(t)} days left` : s === "excluded" ? "Excluded" : s === "locked" ? "Locked" : isAhead ? `+${Math.round(penaltyOf(t) * 100)}% ahead` : s === "unavailable" ? "Unavailable" : "Open";
			el.querySelector(".bar i").style.width = s === "done" ? "100%" : Math.min(100, 100 * progress(t)) + "%";
		}
		const total = T.techs.length, count = Object.keys(st().done).length;
		stage.querySelector(".summary").textContent = `${count} of ${total} researched, ${year()} now`;
	}

	function stop(t) {
		const s = st();
		s.active = s.active.filter(id => id !== t.id);
		R.log(`Took <b>${R.esc(t.name)}</b> out of its slot. ${Math.round(progress(t) * 100)}% is kept.`);
		R.changed();
	}

	function start(t) {
		const s = state(t);
		if (s === "researching") { stop(t); return; }
		if (s !== "open") return;
		if (st().active.length >= capacity()) {
			R.log(`No free research slot for <b>${R.esc(t.name)}</b>. Take another technology out of its slot first.`);
			flash = 1;
			R.changed();
			flash = 0;
			return;
		}
		st().active.push(t.id);
		const note = ahead(t) > 0 ? ` It is ${ahead(t)} year${ahead(t) > 1 ? "s" : ""} ahead of time: ${Math.round(needDays(t))} days instead of ${Math.round(plainDays(t))}.` : "";
		R.log(`Started <b>${R.esc(t.name)}</b>.${note}`);
		R.changed();
	}

	return {
		mount(root) {
			stage = root;
			els = {};
			tabs = {};
			root.innerHTML = `<div class="hoi-panel tech-window"><h3>${R.esc(T.title || R.D.title)}</h3>
				<div class="slots"></div>
				<div class="tabs-row"><div class="tabs" role="tablist"></div><span class="summary"></span></div>
				<div class="tree-scroll"><div class="tree"><svg class="links" aria-hidden="true"></svg></div></div></div>`;
			const tabBox = root.querySelector(".tabs");
			T.folders.forEach((f, i) => {
				const b = document.createElement("button");
				b.className = `hoi-btn tab f${i % 3}`;
				b.setAttribute("role", "tab");
				b.innerHTML = `${R.esc(f.name)} <span class="count"></span>`;
				b.onclick = () => { st().folder = f.id; R.changed(); };
				tabBox.appendChild(b);
				tabs[f.id] = b;
			});
			const tree = root.querySelector(".tree");
			for (const t of T.techs) {
				const el = document.createElement("div");
				const p = pos(t);
				el.style.left = p.left + "px";
				el.style.top = p.top + "px";
				el.tabIndex = 0;
				el.setAttribute("role", "button");
				el.setAttribute("aria-label", `${t.name}, ${t.year}`);
				el.innerHTML = `<div class="icon">${iconHtml(t)}</div><div class="txt"><span class="nm">${R.esc(t.name)}</span><span class="meta"><span class="yr"></span> <span class="note"></span></span></div><div class="bar"><i></i></div>`;
				R.setTip(el, () => tipFor(t));
				el.onclick = () => start(t);
				el.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); start(t); } };
				tree.appendChild(el);
				els[t.id] = el;
			}
			R.onChange(render);
		},
		tick() {
			const s = st();
			for (const id of s.active.slice()) {
				const t = byId[id];
				s.prog[id] = (s.prog[id] || 0) + 1 / needDays(t);
				if (s.prog[id] >= 1 - 1e-9) {
					s.prog[id] = 1;
					s.done[id] = R.S.day;
					s.active = s.active.filter(x => x !== id);
					R.apply(t.effects, t.name);
					R.log(`Researched <b>${R.esc(t.name)}</b>.`);
					if (T.pause_on_complete !== false) R.pause();
				}
			}
		},
		reset() { R.S.kind.tech = { done: {}, active: [], prog: {}, extra: 0, folder: T.folders[0].id }; },
		apply(e) {
			if (e.add_slot !== undefined) {
				const n = Math.round(R.num(e.add_slot));
				st().extra += n;
				R.log(`Research slots: ${n >= 0 ? "+" : ""}${n}.`);
			}
		},
		test(cond) { if (cond.tech) return done(cond.tech); return undefined; },
		describe(cond) { if (cond.tech) return `Has researched: ${R.esc(byId[cond.tech]?.name || cond.tech)}`; return undefined; },
	};
})());
