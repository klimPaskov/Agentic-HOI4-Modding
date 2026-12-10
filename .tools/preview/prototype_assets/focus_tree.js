// Focus tree draft: click a focus to start it, the clock completes it, its effects apply and the next focuses open.
PROTO.register("focus_tree", (() => {
	const R = PROTO;
	const T = R.D.focus_tree;
	const XU = 96, YU = 130, NODE_W = 172, ICON = 74;
	const byId = Object.fromEntries(T.focuses.map(f => [f.id, f]));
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
		lines.push(`Takes ${days} days.`);
		if (f.prerequisites && f.prerequisites.length) {
			lines.push("Requires:" + f.prerequisites.map(group => `<br>&nbsp;&nbsp;<span class="${group.some(done) ? "met" : "unmet"}">${group.map(id => R.esc(byId[id]?.name || id)).join(" or ")}</span>`).join(""));
		}
		if (f.mutually_exclusive && f.mutually_exclusive.length) lines.push(`Mutually exclusive with: <span class="${exclusiveTaken(f) ? "unmet" : "met"}">${f.mutually_exclusive.map(id => R.esc(byId[id]?.name || id)).join(", ")}</span>`);
		if (f.available) lines.push("Available if:<br>" + R.met(f.available));
		if (f.effects && f.effects.length) lines.push("Effects:<br>" + R.describeEffects(f.effects));
		const hint = { open: "Click to start this focus.", current: "In progress.", done: "Completed.", locked: "Complete the required focuses first.", excluded: "A mutually exclusive focus was taken.", unavailable: "Its conditions are not met yet." }[s];
		lines.push(`<span class="${s === "open" || s === "done" ? "met" : "unmet"}">${hint}</span>`);
		return lines.join("<br>");
	}

	function position(f) {
		return { left: (f.x - T.min_x) * XU + T.pad, top: f.y * YU + 20 };
	}

	function drawLines(svg, width, height) {
		svg.setAttribute("width", width);
		svg.setAttribute("height", height);
		const parts = [];
		for (const f of T.focuses) {
			const to = position(f);
			for (const group of f.prerequisites || []) {
				for (const id of group) {
					const p = byId[id];
					if (!p) continue;
					const from = position(p);
					const x1 = from.left + NODE_W / 2, y1 = from.top + ICON + 34;
					const x2 = to.left + NODE_W / 2, y2 = to.top + 4;
					const mid = y2 - 18;
					const cls = `link ${group.length > 1 ? "or" : ""} ${done(id) ? "lit" : ""}`;
					parts.push(`<path class="${cls}" d="M${x1},${y1} V${mid} H${x2} V${y2}"/>`);
				}
			}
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
		const maxX = Math.max(...T.focuses.map(f => f.x)), maxY = Math.max(...T.focuses.map(f => f.y));
		drawLines(svg, (maxX - T.min_x) * XU + NODE_W + T.pad * 2, (maxY + 1) * YU + 40);
		for (const f of T.focuses) {
			const el = els[f.id];
			const s = state(f);
			el.className = `focus ${s} has-tip`;
			el.setAttribute("aria-disabled", s === "open" ? "false" : "true");
			const bar = el.querySelector(".bar i");
			if (s === "current") bar.style.width = Math.min(100, 100 * st().progress / Math.max(1, R.num(f.days))) + "%";
			else bar.style.width = s === "done" ? "100%" : "0";
		}
		const cur = st().current ? byId[st().current] : null;
		const panel = stage.querySelector(".current-bar");
		if (cur) {
			const days = Math.max(1, Math.round(R.num(cur.days)));
			panel.innerHTML = `<span class="lbl">Current focus</span> <b>${R.esc(cur.name)}</b> <span class="days">${Math.max(0, days - st().progress)} days left</span><span class="pbar"><i style="width:${Math.min(100, 100 * st().progress / days)}%"></i></span> <button class="hoi-btn cancel">Cancel</button>`;
			panel.querySelector(".cancel").onclick = () => { R.log(`Cancelled <b>${R.esc(cur.name)}</b>, its progress is lost.`); st().current = null; st().progress = 0; R.changed(); };
		} else {
			const count = Object.keys(st().done).length;
			panel.innerHTML = `<span class="lbl">No focus selected.</span> Pick an open focus. <span class="days">${count} of ${T.focuses.length} completed</span>`;
		}
	}

	function start(f) {
		const s = state(f);
		if (s !== "open") return;
		if (st().current) { R.log(`Already working on <b>${R.esc(byId[st().current].name)}</b>. Cancel it first.`); R.changed(); return; }
		st().current = f.id;
		st().progress = 0;
		R.log(`Started <b>${R.esc(f.name)}</b>.`);
		R.changed();
	}

	return {
		mount(root) {
			stage = root;
			T.min_x = Math.min(...T.focuses.map(f => f.x));
			T.pad = 12;
			root.innerHTML = `<div class="hoi-panel focus-window"><h3>${R.esc(T.title || R.D.title)}</h3><div class="current-bar"></div><div class="tree-scroll"><div class="tree"><svg class="links" aria-hidden="true"></svg></div></div></div>`;
			const tree = root.querySelector(".tree");
			const maxX = Math.max(...T.focuses.map(f => f.x)), maxY = Math.max(...T.focuses.map(f => f.y));
			tree.style.width = (maxX - T.min_x) * XU + NODE_W + T.pad * 2 + "px";
			tree.style.height = (maxY + 1) * YU + 40 + "px";
			els = {};
			for (const f of T.focuses) {
				const el = document.createElement("div");
				const p = position(f);
				el.style.left = p.left + "px";
				el.style.top = p.top + "px";
				el.tabIndex = 0;
				el.setAttribute("role", "button");
				el.setAttribute("aria-label", f.name);
				el.innerHTML = `<div class="icon">${iconHtml(f)}</div><div class="plate"><span>${R.esc(f.name)}</span></div><div class="bar"><i></i></div>`;
				R.setTip(el, () => tipFor(f));
				el.onclick = () => start(f);
				el.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); start(f); } };
				tree.appendChild(el);
				els[f.id] = el;
			}
			R.onChange(render);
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
				if (T.pause_on_complete !== false) R.pause();
			}
		},
		reset() { R.S.kind.focus = { done: {}, current: null, progress: 0 }; },
		test(cond) { if (cond.focus) return done(cond.focus); return undefined; },
		describe(cond) { if (cond.focus) return `Completed focus: ${R.esc(byId[cond.focus]?.name || cond.focus)}`; return undefined; },
	};
})());
