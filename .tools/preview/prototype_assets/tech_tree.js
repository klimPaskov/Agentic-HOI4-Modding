// Research tree draft: put an open technology into a free slot, each day every slot gains progress,
// a finished technology applies its effects and opens the next ones. Researching ahead of the year costs time.
PROTO.register("tech_tree", (() => {
	const R = PROTO;
	const T = R.D.tech_tree;
	const BW = 183, BH = 84, XU = 217, PADX = 24, HEAD = 36, MINROW = 108, MAXROW = 156;
	const byId = Object.fromEntries(T.techs.map(t => [t.id, t]));
	const folderById = Object.fromEntries(T.folders.map(f => [f.id, f]));
	const folderIndex = Object.fromEntries(T.folders.map((f, i) => [f.id, i]));
	const START = R.D.start_date ? new Date(R.D.start_date + "T12:00:00Z") : new Date(Date.UTC(1936, 0, 1, 12));
	let els = {};
	let tabs = {};
	let stage = null;
	let cols = {}, yearStart = {}, yearWidth = {}, totalCols = 0, rowPitch = MINROW;

	// Columns follow the year, as in the game: a year is a block, and a prerequisite of the same year and folder pushes right.
	(() => {
		const sub = {};
		const depth = (t, seen) => {
			if (sub[t.id] !== undefined) return sub[t.id];
			let best = 0;
			if (!seen.has(t.id)) for (const id of t.prerequisites || []) {
				const p = byId[id];
				if (p && p.folder === t.folder && p.year === t.year) best = Math.max(best, depth(p, new Set([...seen, t.id])) + 1);
			}
			return (sub[t.id] = best);
		};
		T.techs.forEach(t => depth(t, new Set()));
		const years = T.techs.map(t => t.year);
		for (let y = Math.min(...years); y <= Math.max(...years); y++) yearWidth[y] = 1;
		for (const t of T.techs) yearWidth[t.year] = Math.max(yearWidth[t.year], sub[t.id] + 1);
		let at = 0;
		for (const y of Object.keys(yearWidth).map(Number).sort((a, b) => a - b)) { yearStart[y] = at; at += yearWidth[y]; }
		totalCols = at;
		for (const t of T.techs) cols[t.id] = Number.isInteger(t.x) ? t.x : yearStart[t.year] + sub[t.id];
		totalCols = Math.max(totalCols, ...T.techs.map(t => cols[t.id] + 1));
	})();

	// Live values in player text: {$number_id} shows the number as it is now. No raw $ or id may reach the page.
	const live = text => String(text ?? "").replace(/\{\$(\w+)\}/g, (m, id) => R.fmt(R.num("$" + id)));
	const resolved = effects => (effects || []).map(e => {
		const c = { ...e };
		if (c.text !== undefined) c.text = live(c.text);
		if (c.modifier) c.modifier = { ...c.modifier, name: live(c.modifier.name), text: live(c.modifier.text) };
		return c;
	});
	// Every bonus a technology gives is kept as a modifier, so Active effects lists all of them alike.
	const kept = t => {
		const out = [];
		for (const e of resolved(t.effects)) {
			if (e.text !== undefined) out.push({ modifier: { name: t.name, text: e.text } });
			else if (e.add_slot !== undefined) out.push(e, { modifier: { name: t.name, text: `Research slots: +${R.fmt(R.num(e.add_slot))}` } });
			else out.push(e);
		}
		return out;
	};
	// A pair (or group) of exclusive technologies can give only one: count what can be researched.
	const reachable = list => {
		const ids = new Set(list.map(t => t.id)), seen = new Set();
		let lost = 0;
		for (const t of list) {
			if (seen.has(t.id)) continue;
			const group = [], stack = [t.id];
			while (stack.length) {
				const id = stack.pop();
				if (seen.has(id) || !ids.has(id)) continue;
				seen.add(id); group.push(id);
				stack.push(...(byId[id].xor || []));
			}
			lost += group.length - 1;
		}
		return list.length - lost;
	};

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
	const daysLeft = t => Math.max(0, Math.ceil((1 - progress(t)) * needDays(t) - 1e-6));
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
		const rest = R.describeEffects(resolved(t.effects).filter(e => e.add_slot === undefined));
		return (rest ? [rest] : []).concat(lines).join("<br>");
	}

	function tipFor(t) {
		const s = state(t);
		const years = ahead(t);
		const pen = penaltyOf(t);
		const lines = [`<b>${R.esc(t.name)}</b> <span class="dim">${t.year}, ${R.esc(folderById[t.folder].name)}</span>`];
		if (t.description) lines.push(`<i>${R.esc(t.description)}</i>`);
		lines.push(`Cost: ${R.fmt(R.num(t.cost))} x ${R.fmt(R.num(T.base_days))} base days = <b>${R.dayText(Math.round(plainDays(t)))}</b>`);
		if (years > 0) lines.push(`<span class="unmet">${years} year${years > 1 ? "s" : ""} ahead of time: +${Math.round(pen * 100)}% time, <b>${R.dayText(Math.round(needDays(t)))}</b> now</span>`);
		else lines.push(`<span class="met">On time or late: no penalty.</span>`);
		if (progress(t) > 0 && s !== "done") lines.push(`Progress kept: ${Math.round(progress(t) * 100)}%, ${R.dayText(daysLeft(t))} left.`);
		if (t.prerequisites && t.prerequisites.length) {
			lines.push("Requires:" + t.prerequisites.map(id => `<br>&nbsp;&nbsp;<span class="${done(id) ? "met" : "unmet"}">${R.esc(byId[id]?.name || id)}</span>`).join(""));
		}
		if (t.xor && t.xor.length) lines.push(`Excludes: <span class="${excluded(t) ? "unmet" : "met"}">${t.xor.map(id => R.esc(byId[id]?.name || id)).join(", ")}</span>`);
		if (t.available) lines.push("Available if:<br>" + R.met(t.available));
		const fx = effectLines(t);
		if (fx) lines.push("Effects:<br>" + fx);
		lines.push(hintLine(t, s));
		return lines.join("<br>");
	}

	// What a click does now. With no free slot the click is refused, so the line is in the refusal colour.
	function hintLine(t, s) {
		const full = s === "open" && capacity() - st().active.length <= 0;
		const hint = full ? "No free slot: take a technology out of its slot first." : {
			open: "Click to research.",
			researching: "In a slot. Click to cancel, its progress is kept.",
			done: "Researched.",
			locked: "Research the required technologies first.",
			excluded: "An exclusive technology was chosen.",
			unavailable: "Its conditions are not met yet.",
		}[s];
		return `<span class="${(s === "open" && !full) || s === "done" || s === "researching" ? "met" : "unmet"}">${hint}</span>`;
	}
	// The small tooltip of a hover: name, year, length and what a click does. The full text is pinned on a click.
	function shortTip(t) {
		return `<b>${R.esc(t.name)}</b> <span class="dim">${t.year}, ${R.dayText(Math.round(needDays(t)))}</span><br>${hintLine(t, state(t))}`;
	}

	// The one place a technology goes: its grid place (column from the year, row) in pixels. Lines and boxes both use it.
	// A place moved on the page (the shared tree view) overrides the design's.
	const place = t => R.layoutPos(t.id, { x: cols[t.id], y: t.y });
	function pos(t) { const p = place(t); return { left: p.x * XU + PADX, top: p.y * rowPitch + (rowPitch - BH) / 2 }; }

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
					const mid = x2 - (XU - BW) / 2 + 1;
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
				html += `<div class="slot busy has-tip f${folderIndex[t.folder] % 3}" data-id="${t.id}" tabindex="0"><div class="sicon">${iconHtml(t)}</div><div class="sbody"><b>${R.esc(t.name)}</b><span class="sleft">${R.dayText(daysLeft(t))} left${ahead(t) ? `, +${Math.round(penaltyOf(t) * 100)}% ahead` : ""}</span><span class="pbar"><i style="width:${Math.min(100, 100 * progress(t))}%"></i></span></div><button class="hoi-btn cancel" title="Cancel, the progress is kept" aria-label="Cancel ${R.esc(t.name)}">x</button></div>`;
			} else {
				html += `<div class="slot free"><div class="sicon"></div><div class="sbody"><span class="dim">Free slot</span><span class="sleft">Pick an open technology.</span></div></div>`;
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
			const n = list.filter(t => done(t.id)).length, can = reachable(list);
			const busy = list.filter(t => researching(t.id)).length;
			const tab = tabs[f.id];
			tab.classList.toggle("on", st().folder === f.id);
			tab.querySelector(".count").textContent = `${n}/${can}${busy ? " *" : ""}`;
		}
	}

	function render() {
		renderSlots();
		renderTabs();
		const list = folderTechs();
		const svg = stage.querySelector("svg.links");
		// Keep room for a node dragged one row below or one column right of the rest.
		const maxY = Math.max(...list.map(t => Math.ceil(place(t).y)));
		const maxX = Math.max(totalCols - 1, ...list.map(t => Math.ceil(place(t).x)));
		const scroll = stage.querySelector(".tree-scroll");
		const avail = Math.max(240, scroll.clientHeight - HEAD);
		rowPitch = Math.max(MINROW, Math.min(MAXROW, Math.floor(avail / (maxY + 1))));
		const w = (maxX + 1) * XU - (XU - BW) + PADX * 2, h = Math.max(avail, (maxY + 1) * rowPitch);
		const tree = stage.querySelector(".tree");
		stage.querySelector(".years").style.width = w + "px";
		tree.style.width = w + "px";
		tree.style.height = h + "px";
		drawLines(svg, w, h);
		for (const t of T.techs) {
			const el = els[t.id];
			const here = t.folder === st().folder;
			el.style.display = here ? "" : "none";
			if (!here) continue;
			const p = pos(t);
			el.style.left = p.left + "px";
			el.style.top = p.top + "px";
			const s = state(t);
			const isAhead = ahead(t) > 0 && !done(t.id);
			el.className = `tech has-tip f${folderIndex[t.folder] % 3} ${s}${isAhead ? " ahead" : ""}`;
			el.setAttribute("aria-disabled", s === "open" || s === "researching" ? "false" : "true");
			el.querySelector(".yr").textContent = t.year;
			const note = el.querySelector(".note");
			note.textContent = s === "done" ? "Researched" : s === "researching" ? `${R.dayText(daysLeft(t))} left` : s === "excluded" ? "Excluded" : s === "locked" ? "Locked" : isAhead ? `+${Math.round(penaltyOf(t) * 100)}% ahead` : s === "unavailable" ? "Unavailable" : "Open";
			el.querySelector(".bar i").style.width = s === "done" ? "100%" : Math.min(100, 100 * progress(t)) + "%";
		}
		const total = reachable(T.techs), count = Object.keys(st().done).length;
		stage.querySelector(".summary").textContent = `${count} of ${total} researched, ${year()} now`;
	}

	function dropExtra() {
		const s = st();
		while (s.active.length > capacity()) {
			const t = byId[s.active.pop()];
			R.log(`The slots are fewer now: <b>${R.esc(t.name)}</b> left its slot. ${Math.round(progress(t) * 100)}% is kept.`);
		}
	}

	function stop(t) {
		const s = st();
		s.active = s.active.filter(id => id !== t.id);
		R.log(`Took <b>${R.esc(t.name)}</b> out of its slot. ${Math.round(progress(t) * 100)}% is kept.`);
		R.changed();
	}

	function start(t, el) {
		const s = state(t);
		if (s === "researching") { stop(t); return; }
		if (s === "done") { R.refuse(el, `${R.esc(t.name)} is already researched.`); return; }
		if (s === "excluded") {
			const by = (t.xor || []).map(id => byId[id]).filter(o => o && (done(o.id) || researching(o.id)));
			R.refuse(el, `Excluded by ${by.map(o => R.esc(o.name)).join(", ")}.`);
			return;
		}
		if (s === "locked") {
			const need = (t.prerequisites || []).filter(id => !done(id)).map(id => R.esc(byId[id]?.name || id));
			R.refuse(el, `Needs ${need.join(", ")} first.`);
			return;
		}
		if (s === "unavailable") { R.refuse(el, `Not available yet: ${R.met(t.available)}`); return; }
		if (st().active.length >= capacity()) {
			R.refuse(el, `No free research slot (${st().active.length} of ${capacity()} in use). Take a technology out of its slot first.`);
			return;
		}
		st().active.push(t.id);
		const note = ahead(t) > 0 ? ` It is ${ahead(t)} year${ahead(t) > 1 ? "s" : ""} ahead of time: ${R.dayText(Math.round(needDays(t)))} instead of ${Math.round(plainDays(t))}.` : "";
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
				<div class="tree-scroll"><div class="tree-canvas"><div class="years"></div><div class="tree"><svg class="links" aria-hidden="true"></svg></div></div></div></div>`;
			const years = root.querySelector(".years");
			for (const y of Object.keys(yearWidth).map(Number).sort((a, b) => a - b)) {
				const h = document.createElement("span");
				h.textContent = y;
				h.style.left = (yearStart[y] * XU + PADX) + "px";
				h.style.width = (yearWidth[y] * XU - (XU - BW)) + "px";
				years.appendChild(h);
			}
			window.addEventListener("resize", () => R.changed());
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
				el.dataset.id = t.id;
				el.innerHTML = `<div class="icon">${iconHtml(t)}</div><div class="txt"><span class="nm">${R.esc(t.name)}</span><span class="meta"><span class="yr"></span> <span class="note"></span></span></div><div class="bar"><i></i></div>`;
				el.draggable = false;
				R.setTip(el, () => tipFor(t), () => shortTip(t));
				el.onclick = () => start(t, el);
				// Enter starts the research. Space is the clock's alone.
				el.onkeydown = ev => { if (ev.key === "Enter") { ev.preventDefault(); start(t, el); } };
				tree.appendChild(el);
				els[t.id] = el;
			}
			R.onChange(render);
			// Free roam and basic layout handling, shared with the focus tree.
			const ancestors = (id, out = new Set()) => {
				if (out.has(id)) return out;
				out.add(id);
				for (const p of byId[id]?.prerequisites || []) ancestors(p, out);
				return out;
			};
			const view = R.treeView({
				scroller: root.querySelector(".tree-scroll"),
				canvas: root.querySelector(".tree-canvas"),
				grid: { x: XU, y: rowPitch },
				get gridY() { return rowPitch; },
				nodeSelector: ".tech",
				idOf: el => el.dataset.id,
				basePos: id => ({ x: cols[id], y: byId[id].y }),
				allIds: () => folderTechs().map(t => t.id),
				minX: () => 0,
				// The column is the year: a technology moves within its own year, never into another.
				clampMove: (id, p) => {
					const y = byId[id].year;
					return { x: Math.min(yearStart[y] + yearWidth[y] - 1, Math.max(yearStart[y], p.x)), y: p.y };
				},
				denyMove: (id, to) => {
					const y = byId[id].year;
					return to.x < yearStart[y] || to.x > yearStart[y] + yearWidth[y] - 1 ? `${R.esc(byId[id].name)} stays in its own year, ${y}.` : null;
				},
				redraw: render,
				pathOf: id => [...ancestors(id)],
				nameOf: id => byId[id]?.name || id,
				applyLayout: (design, places) => {
					for (const t of design.tech_tree.techs) {
						const p = places[t.id];
						if (!p || !R.isMoved(t.id)) continue;
						t.x = p.x;
						t.y = p.y;
					}
				},
			});
			requestAnimationFrame(() => { view.refresh(); view.opening(); });
		},
		// Fewer slots than technologies in them: the last ones leave their slots (progress is kept, as when cancelled).
		numberMoved() { dropExtra(); },
		tick() {
			const s = st();
			for (const id of s.active.slice()) {
				const t = byId[id];
				s.prog[id] = (s.prog[id] || 0) + 1 / needDays(t);
				if (s.prog[id] >= 1 - 1e-9) {
					s.prog[id] = 1;
					s.done[id] = R.S.day;
					s.active = s.active.filter(x => x !== id);
					R.apply(kept(t), t.name);
					R.log(`Researched <b>${R.esc(t.name)}</b>.`);
					if (T.pause_on_complete !== false) { R.pause(); R.log("The clock is paused: a research slot is free, so the next technology can be chosen."); }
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
