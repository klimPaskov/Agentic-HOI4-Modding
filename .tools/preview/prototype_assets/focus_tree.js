// Focus tree draft: click a focus to start it, the clock completes it, its effects apply and the next focuses open.
PROTO.register("focus_tree", (() => {
	const R = PROTO;
	const T = R.D.focus_tree;
	const XU = 66, YU = 120, NODE_W = 124, ICON = 56, NODE_H = 78, PAD_BOTTOM = 70;
	const byId = Object.fromEntries(T.focuses.map(f => [f.id, f]));
	// Every place comes from HOI4 Agent Tools (focus_tree.agent_tools.layout), the one layout logic. The page keeps them apart from
	// the design's focuses, so an export never writes a place of its own into them.
	const AT = T.agent_tools || {};
	const home = Object.fromEntries(((AT.layout || {}).nodes || []).map(n => [n.id, { x: n.x, y: n.y }]));
	const at = id => home[id] || { x: 0, y: 0 };
	let els = {};
	let stage = null;

	const st = () => (R.S.kind.focus ||= { done: {}, current: null, progress: 0 });
	const done = id => st().done[id] !== undefined;
	const exclusiveTaken = f => (f.mutually_exclusive || []).some(id => done(id) || st().current === id);
	const prereqsMet = f => (f.prerequisites || []).every(group => group.some(done));
	function state(f) {
		if (done(f.id)) return "done";
		if (st().current === f.id) return "current";
		if (exclusiveTaken(f)) return "excluded";
		if (!prereqsMet(f)) return "locked";
		if (!R.test(f.available)) return "unavailable";
		return "open";
	}

	function iconHtml(f) {
		const src = (R.D._assets || {})[f.icon];
		if (src) return `<img src="${R.esc(src)}" alt="" draggable="false">`;
		const glyph = f.glyph || f.name.split(/\s+/).filter(w => /^[A-Z]/.test(w)).slice(0, 2).map(w => w[0]).join("") || f.name[0];
		return `<span class="glyph">${R.esc(glyph)}</span>`;
	}

	function tipFor(f) {
		const s = state(f);
		const days = Math.round(R.num(f.days));
		const lines = [`<b>${R.esc(f.name)}</b>`];
		if (f.description) lines.push(`<i>${R.esc(f.description)}</i>`);
		lines.push(`Takes ${R.dayText(days)}.`);
		if (f.prerequisites && f.prerequisites.length) {
			lines.push("Requires:" + f.prerequisites.map(group => `<br>&nbsp;&nbsp;<span class="${group.some(done) ? "met" : "unmet"}">${group.map(id => R.esc(byId[id]?.name || id)).join(" or ")}</span>`).join(""));
		}
		if (f.mutually_exclusive && f.mutually_exclusive.length) lines.push(`Mutually exclusive with: <span class="${exclusiveTaken(f) ? "unmet" : "met"}">${f.mutually_exclusive.map(id => R.esc(byId[id]?.name || id)).join(", ")}</span>`);
		if (f.available) lines.push("Available if:<br>" + R.met(f.available));
		if (f.effects && f.effects.length) lines.push("Effects:<br>" + R.describeEffects(f.effects));
		lines.push(hintLine(f, s));
		return lines.join("<br>");
	}
	// The last line says what a click does now. While another focus runs it is the refusal, in the refusal colour.
	function hintLine(f, s) {
		const busy = s === "open" && st().current && st().current !== f.id;
		const hint = busy ? `Cannot start now: already working on ${R.esc(byId[st().current].name)}.`
			: { open: "Click to start this focus.", current: "In progress.", done: "Completed.", locked: "Complete the required focuses first.", excluded: "A mutually exclusive focus was taken.", unavailable: "Its conditions are not met yet." }[s];
		return `<span class="${(s === "open" && !busy) || s === "done" ? "met" : s === "current" ? "neutral" : "unmet"}">${hint}</span>`;
	}
	// The small tooltip of a hover: the name, the length and what a click does. The full text is pinned on a click.
	function shortTip(f) {
		return `<b>${R.esc(f.name)}</b> <span class="dim">${R.dayText(Math.round(R.num(f.days)))}</span><br>${hintLine(f, state(f))}`;
	}

	// The one place a focus goes: its grid place (a place moved on the page overrides the design's), in pixels.
	const place = f => R.layoutPos(f.id, at(f.id));
	let minX = 0;
	function bounds() {
		const ps = T.focuses.map(place);
		return { minX: Math.floor(Math.min(...ps.map(p => p.x))), maxX: Math.ceil(Math.max(...ps.map(p => p.x))), maxY: Math.ceil(Math.max(...ps.map(p => p.y))) };
	}
	function position(f) {
		const p = place(f);
		return { left: (p.x - minX) * XU + T.pad, top: p.y * YU + 16 };
	}

	// --- links ----------------------------------------------------------------------------------------
	// A link is an elbow (down, across, down) unless that crosses another focus's box. Then it is routed around the boxes on a coarse
	// grid, with few turns, so a moved focus never has a link running through three others.
	const BOX_H = 86, CELL = 6;
	const crosses = (pts, rects) => {
		for (let i = 0; i + 1 < pts.length; i++) {
			const [xa, ya] = pts[i], [xb, yb] = pts[i + 1];
			const x0 = Math.min(xa, xb), x1 = Math.max(xa, xb), y0 = Math.min(ya, yb), y1 = Math.max(ya, yb);
			if (rects.some(r => x1 > r.left - 2 && x0 < r.left + NODE_W + 2 && y1 > r.top - 2 && y0 < r.top + BOX_H + 2)) return true;
		}
		return false;
	};
	function route(from, to, rects, width, height) {
		const cols = Math.ceil(width / CELL) + 2, rows = Math.ceil(height / CELL) + 2;
		const blocked = new Uint8Array(cols * rows);
		for (const r of rects) {
			const pad = 3;
			for (let cy = Math.max(0, Math.floor((r.top - pad) / CELL)); cy <= Math.min(rows - 1, Math.floor((r.top + BOX_H + pad) / CELL)); cy++) {
				for (let cx = Math.max(0, Math.floor((r.left - pad) / CELL)); cx <= Math.min(cols - 1, Math.floor((r.left + NODE_W + pad) / CELL)); cx++) blocked[cy * cols + cx] = 1;
			}
		}
		const s = { cx: Math.floor(from.x / CELL), cy: Math.floor((from.y + 3) / CELL) }, g = { cx: Math.floor(to.x / CELL), cy: Math.floor((to.y - 3) / CELL) };
		blocked[s.cy * cols + s.cx] = 0; blocked[g.cy * cols + g.cx] = 0;
		const DIRS = [[0, 1], [1, 0], [-1, 0], [0, -1]]; // down first, as a link leaves and enters downward
		const best = new Map(), prev = new Map(), heap = [];
		const push = (cost, key) => { heap.push([cost, key]); let i = heap.length - 1; while (i > 0) { const q = (i - 1) >> 1; if (heap[q][0] <= heap[i][0]) break; [heap[q], heap[i]] = [heap[i], heap[q]]; i = q; } };
		const pop = () => { const top = heap[0], last = heap.pop(); if (heap.length) { heap[0] = last; let i = 0; for (;;) { let m = i; const l = 2 * i + 1, r = l + 1; if (l < heap.length && heap[l][0] < heap[m][0]) m = l; if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === i) break; [heap[m], heap[i]] = [heap[i], heap[m]]; i = m; } } return top; };
		const startKey = (s.cy * cols + s.cx) * 4;
		best.set(startKey, 0); push(0, startKey);
		let goalKey = null;
		while (heap.length) {
			const [cost, key] = pop();
			if (cost > best.get(key)) continue;
			const dir = key % 4, cell = (key - dir) / 4, cx = cell % cols, cy = (cell - cx) / cols;
			if (cx === g.cx && cy === g.cy && dir === 0) { goalKey = key; break; }
			for (let d = 0; d < 4; d++) {
				const nx = cx + DIRS[d][0], ny = cy + DIRS[d][1];
				if (nx < 0 || ny < 0 || nx >= cols || ny >= rows || blocked[ny * cols + nx]) continue;
				const nk = (ny * cols + nx) * 4 + d, nc = cost + 1 + (d === dir ? 0 : 6);
				if (nc < (best.get(nk) ?? Infinity)) { best.set(nk, nc); prev.set(nk, key); push(nc, nk); }
			}
		}
		if (goalKey === null) return null;
		const cells = [];
		for (let k = goalKey; k !== undefined; k = prev.get(k)) { const dir = k % 4, cell = (k - dir) / 4; cells.push([(cell % cols) * CELL + CELL / 2, Math.floor(cell / cols) * CELL + CELL / 2, dir]); }
		cells.reverse();
		const pts = [[from.x, from.y]];
		for (let i = 1; i + 1 < cells.length; i++) if (cells[i][2] !== cells[i + 1][2]) pts.push([cells[i][0], cells[i][1]]);
		pts.push([to.x, to.y]);
		// The first and last drops use the real x of the line, and every corner next to them follows.
		const sx = cells[0][0], gx = cells[cells.length - 1][0];
		for (let i = 1; i < pts.length - 1; i++) { if (pts[i][0] === sx && i === 1) pts[i][0] = from.x; if (pts[i][0] === gx && i === pts.length - 2) pts[i][0] = to.x; }
		const out = [pts[0]];
		for (const q of pts.slice(1)) out.push(q);
		return out;
	}

	// Every required parent has its own line into the focus, entering at its own point of the top edge, with the horizontals at least
	// 10 px apart: two required parents do not look like one parent that splits. A line from an OR group is dashed, as in the game.
	function drawLines(svg, width, height) {
		svg.setAttribute("width", width);
		svg.setAttribute("height", height);
		const parts = [];
		const rects = T.focuses.map(f => ({ id: f.id, ...position(f) }));
		for (const f of T.focuses) {
			const to = position(f);
			const incoming = [];
			for (const group of f.prerequisites || []) {
				for (const id of group) if (byId[id]) incoming.push({ id, or: group.length > 1, from: position(byId[id]) });
			}
			incoming.sort((a, b) => a.from.left - b.from.left);
			const n = incoming.length;
			const step = n > 1 ? Math.min(24, 60 / (n - 1)) : 0;
			incoming.forEach((line, i) => {
				const x1 = line.from.left + NODE_W / 2, y1 = line.from.top + NODE_H;
				const x2 = to.left + NODE_W / 2 + (i - (n - 1) / 2) * step, y2 = to.top + 4;
				// The line that runs furthest sideways bends lower, so a horizontal never crosses the drop of another line.
				const level = x1 < to.left + NODE_W / 2 ? i : n - 1 - i;
				const mid = y2 - 8 - 12 * Math.min(level, 1);
				let pts = [[x1, y1], [x1, mid], [x2, mid], [x2, y2]];
				const others = rects.filter(r => r.id !== f.id && r.id !== line.id);
				if (crosses(pts, others)) {
					const around = route({ x: x1, y: y1 }, { x: x2, y: y2 }, rects.filter(r => r.id !== line.id && r.id !== f.id), width, height);
					if (around) pts = around;
				}
				const cls = `link ${line.or ? "or" : "and"} ${done(line.id) ? "lit" : ""}`;
				parts.push(`<path class="${cls}" data-from="${line.id}" data-to="${f.id}" d="M${pts.map(q => q.join(",")).join(" L")}"/>`);
			});
			for (const id of f.mutually_exclusive || []) {
				if (id < f.id || !byId[id]) continue;
				const o = position(byId[id]);
				const y = to.top + ICON / 2;
				const xa = Math.min(to.left, o.left) + NODE_W / 2 + ICON / 2 + 6, xb = Math.max(to.left, o.left) + NODE_W / 2 - ICON / 2 - 6;
				const cx = (xa + xb) / 2;
				const skin = (getComputedStyle(svg.parentNode).getPropertyValue("--skin-exclusive").match(/url\(["']?(data:[^"')]+)/) || [])[1];
				const mark = skin ? `<image href="${skin}" x="-16" y="-16" width="32" height="32"/>` : `<circle r="9"/><path d="M-4,-4 L4,4 M4,-4 L-4,4"/>`;
				parts.push(`<path class="excl-line" d="M${xa},${y} H${xb}"/><g class="excl" transform="translate(${cx},${y})">${mark}</g>`);
			}
		}
		svg.innerHTML = parts.join("");
	}

	function render() {
		const svg = stage.querySelector("svg.links");
		const b = bounds();
		minX = b.minX;
		const w = (b.maxX - b.minX) * XU + NODE_W + T.pad * 2, h = (b.maxY + 1) * YU + PAD_BOTTOM;
		const tree = stage.querySelector(".tree");
		tree.style.width = w + "px";
		tree.style.height = h + "px";
		drawLines(svg, w, h);
		for (const f of T.focuses) {
			const el = els[f.id];
			const p = position(f);
			el.style.left = p.left + "px";
			el.style.top = p.top + "px";
			const s = state(f);
			el.className = `focus ${s} has-tip`;
			el.setAttribute("aria-disabled", s === "open" ? "false" : "true");
			const bar = el.querySelector(".bar");
			bar.style.display = s === "current" ? "" : "none";
			if (s === "current") bar.querySelector("i").style.width = Math.min(100, 100 * st().progress / Math.max(1, R.num(f.days))) + "%";
		}
		const cur = st().current ? byId[st().current] : null;
		const panel = stage.querySelector(".current-bar");
		if (cur) {
			const days = Math.max(1, Math.round(R.num(cur.days)));
			panel.innerHTML = `<span class="lbl">Current focus</span> <b>${R.esc(cur.name)}</b> <span class="days">${R.dayText(Math.max(0, days - st().progress))} left</span><span class="pbar"><i style="width:${Math.min(100, 100 * st().progress / days)}%"></i></span> <button class="hoi-btn cancel">Cancel</button>`;
			panel.querySelector(".cancel").onclick = () => { R.log(`Cancelled <b>${R.esc(cur.name)}</b>, its progress is lost.`); st().current = null; st().progress = 0; R.changed(); };
		} else {
			const count = Object.keys(st().done).length;
			panel.innerHTML = `<span class="lbl">No focus in progress.</span> Pick an open focus. <span class="days">${count} of ${T.focuses.length} completed</span>`;
		}
	}

	function why(f, s) {
		if (s === "current") return `<b>${R.esc(f.name)}</b> is already in progress`;
		if (s === "done") return `<b>${R.esc(f.name)}</b> is already completed`;
		if (s === "excluded") return `Excluded: ${R.esc((f.mutually_exclusive || []).map(id => byId[id]?.name || id).join(", "))} was chosen`;
		if (s === "locked") return "Needs " + (f.prerequisites || []).filter(g => !g.some(done)).map(g => g.map(id => R.esc(byId[id]?.name || id)).join(" or ")).join(" and ");
		return "Its conditions are not met yet";
	}
	function start(f) {
		const s = state(f);
		if (s !== "open") { R.refuse(els[f.id], why(f, s)); return; }
		if (st().current) { R.refuse(els[f.id], `Already working on ${R.esc(byId[st().current].name)}`); return; }
		st().current = f.id;
		st().progress = 0;
		R.log(`Started <b>${R.esc(f.name)}</b>.`);
		R.changed();
		refreshTip(els[f.id]);
	}
	// A tooltip shown at the click would keep its old text, so ask the runtime to draw it again.
	function refreshTip(el) {
		const box = el.getBoundingClientRect();
		if (el.matches(":hover")) el.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: box.left + box.width / 2, clientY: box.top + box.height / 2 }));
	}
	// Pan, zoom and moving focuses come from the shared tree view (treeview.js). A drag never starts a focus.
	const ancestors = (id, out = new Set()) => {
		if (out.has(id)) return out;
		out.add(id);
		for (const group of byId[id]?.prerequisites || []) for (const p of group) ancestors(p, out);
		return out;
	};

	return {
		mount(root) {
			stage = root;
			T.min_x = Math.min(...T.focuses.map(f => at(f.id).x));
			T.pad = 12;
			root.innerHTML = `<div class="hoi-panel focus-window"><h3>${R.esc(T.title || R.D.title)}</h3><div class="current-bar"></div><div class="tree-scroll"><div class="tree"><svg class="links" aria-hidden="true"></svg></div></div></div>`;
			const tree = root.querySelector(".tree");
			els = {};
			for (const f of T.focuses) {
				const el = document.createElement("div");
				el.dataset.id = f.id;
				el.tabIndex = 0;
				el.setAttribute("role", "button");
				el.setAttribute("aria-label", f.name);
				el.innerHTML = `<div class="icon">${iconHtml(f)}</div><div class="plate"><span>${R.esc(f.name)}</span></div><div class="bar"><i></i></div>`;
				R.setTip(el, () => tipFor(f), () => shortTip(f));
				el.onclick = () => start(f);
				// Enter starts a focus. Space is the clock's alone.
				el.onkeydown = ev => { if (ev.key === "Enter") { ev.preventDefault(); start(f); } };
				tree.appendChild(el);
				els[f.id] = el;
			}
			R.onChange(render);
			const scroller = root.querySelector(".tree-scroll");
			const view = R.treeView({
				scroller,
				canvas: tree,
				grid: { x: XU, y: YU },
				nodeSelector: ".focus",
				idOf: el => el.dataset.id,
				basePos: id => at(id),
				allIds: () => T.focuses.map(f => f.id),
				minX: () => T.min_x - 6,
				redraw: render,
				pathOf: id => [...ancestors(id)],
				nameOf: id => byId[id]?.name || id,
				// The export is ready for HOI4 Agent Tools: the layout nodes carry the arranged places, and agent_tools.focus_rewrite holds
				// the arguments of hoi4.focus_rewrite, with each moved focus fixed and pinned in the plan.
				applyLayout: (design, places) => {
					const tools = design.focus_tree.agent_tools;
					if (!tools || !tools.layout || !tools.plan) return;
					const moved = T.focuses.map(f => f.id).filter(id => R.isMoved(id));
					for (const n of tools.layout.nodes) if (moved.includes(n.id)) { n.x = places[n.id].x; n.y = places[n.id].y; }
					delete tools.focus_rewrite;
					if (!moved.length) return;
					const plan = JSON.parse(JSON.stringify(tools.plan));
					for (const f of plan.focuses) if (moved.includes(f.id)) f.position = { mode: "fixed", x: places[f.id].x, y: places[f.id].y, pinned: true };
					tools.focus_rewrite = { relativePath: tools.relative_path, treeId: plan.id, layoutMode: "authored", plan };
				},
				exportNote: () => "Moved focuses are fixed and pinned in <b>focus_tree.agent_tools.focus_rewrite</b>, the arguments of <b>hoi4.focus_rewrite</b>. The agent passes them as they are, then renders the real tree with <b>hoi4.focus_render</b> and reads its layout verdict: that render of the real files is the check that counts, not this page.",
			});
			requestAnimationFrame(() => { view.refresh(); view.opening(); });
		},
		tick() {
			const s = st();
			if (!s.current) return;
			s.progress += 1;
			const f = byId[s.current];
			if (s.progress >= Math.max(1, Math.round(R.num(f.days)))) {
				s.done[f.id] = R.S.day;
				s.current = null;
				s.progress = 0;
				R.apply(f.effects, f.name);
				R.log(`Completed <b>${R.esc(f.name)}</b>.`);
				for (const e of f.effects || []) if (e.text && /^event:/i.test(e.text)) R.log(`Event fires: <b>${R.esc(e.text.replace(/^event:\s*/i, ""))}</b>`);
				if (T.pause_on_complete !== false) { R.pause(); R.log("The clock is paused: a focus is complete, so the next one can be chosen."); }
			}
		},
		reset() { R.S.kind.focus = { done: {}, current: null, progress: 0 }; },
		test(cond) { if (cond.focus) return done(cond.focus); return undefined; },
		describe(cond) { if (cond.focus) return `Completed focus: ${R.esc(byId[cond.focus]?.name || cond.focus)}`; return undefined; },
	};
})());
