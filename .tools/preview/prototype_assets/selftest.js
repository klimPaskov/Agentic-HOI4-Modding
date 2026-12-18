// Self-test of a prototype page in a real browser (used by .tools/tests/test_prototype_dom.py, never shipped in a page).
// It plays the page through its own DOM: clicks every control of the stage, moves every slider, runs the clock,
// then clicks Reset twice and checks that the page is back to its first state. The result goes into <pre id="selftest">.
(async () => {
	const out = { errors: [], steps: [] };
	window.addEventListener("error", e => out.errors.push(String(e.message)));
	const wait = ms => new Promise(r => setTimeout(r, ms));
	const app = document.getElementById("proto");
	const snap = () => ({
		date: app.querySelector(".clock .date").textContent,
		res: app.querySelector(".res-bar").textContent,
		// The tree view's toolbar (zoom label, layout buttons) is view state, not game state: Reset leaves it alone.
		stage: app.querySelector(".proto-stage").innerText.replace((app.querySelector(".tv-bar") || {}).innerText || "\u0000", "").replace(/\s+/g, " ").trim(),
		mods: app.querySelector(".mods .modlist").textContent.replace(/\s+/g, " ").trim(),
		sliders: [...app.querySelectorAll(".sliders input")].map(i => i.value).join(","),
		log: app.querySelectorAll(".log li").length,
	});
	try {
		await wait(50);
		const first = snap();
		out.extra = {};
		await freshChecks(out.extra);
		const reset = app.querySelector(".reset");
		const step = days => app.querySelector(`.step[data-days="${days}"]`).click();
		// Click every control of the stage that is not disabled, a few rounds, with time passing between.
		for (let round = 0; round < 3; round++) {
			const controls = [...app.querySelectorAll(".proto-stage button:not(:disabled), .proto-stage [role=button]:not([aria-disabled=true]), .proto-stage [role=tab]")];
			for (const el of controls) { el.click(); await wait(0); }
			out.steps.push(`round ${round}: clicked ${controls.length}`);
			document.querySelectorAll(".tv-export-box .tv-close").forEach(b => b.click());
			step(30);
			await wait(0);
		}
		for (const input of app.querySelectorAll(".sliders input")) {
			if (input.type === "checkbox") { input.click(); continue; }
			input.value = input.max;
			input.dispatchEvent(new Event("input", { bubbles: true }));
		}
		step(7);
		app.querySelector('.speed[data-speed="5"]').click();
		await wait(200);
		const pauseButton = app.querySelector(".pause");
		pauseButton.click();
		// The pause button also resumes, at the last speed.
		const pausedDate = snap().date;
		pauseButton.click();
		await wait(200);
		out.pauseResumes = snap().date !== pausedDate && app.querySelector('.speed[data-speed="5"]').classList.contains("on");
		pauseButton.click();
		const played = snap();
		out.changed = Object.keys(first).filter(k => first[k] !== played[k]);
		reset.click();
		out.armedText = reset.textContent;
		const afterOneClick = snap();
		out.oneClickKeepsState = afterOneClick.date === played.date;
		// Another click disarms Reset: the next click on Reset only arms it again.
		step(1);
		reset.click();
		out.otherClickDisarms = snap().date !== first.date;
		reset.click();
		await wait(50);
		const after = snap();
		out.resetDiff = Object.keys(first).filter(k => k !== "log" && first[k] !== after[k]).map(k => ({ key: k, first: first[k].slice(0, 2000), after: after[k].slice(0, 2000) }));
		out.logAfterReset = after.log;
		out.logAtStart = first.log;
		out.buttonText = reset.textContent;
		const scroller = app.querySelector(".tv-scroller");
		if (scroller) out.tree = await treeChecks(scroller, reset);
		await lateChecks(out.extra);
	} catch (e) {
		out.errors.push(String(e && e.stack || e));
	}
	// The tree view: drag the background to pan, drag a node to another grid cell, undo, export, reset layout.
	async function treeChecks(scroller, reset) {
		const res = {};
		const bar = scroller.previousElementSibling;
		const button = name => bar.querySelector(".tv-" + name);
		const pointer = (type, target, x, y) => target.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, pointerId: 1, isPrimary: true }));
		const drag = async (target, x, y, dx, dy) => {
			pointer("pointerdown", target, x, y);
			for (let i = 1; i <= 6; i++) { pointer("pointermove", document.body, x + dx * i / 6, y + dy * i / 6); await wait(20); }
			pointer("pointerup", document.body, x + dx, y + dy);
			await wait(40);
		};
		// The tree keys work after a click on the toolbar, with the focus on the button, and leave a slider alone.
		const zoomText = () => bar.querySelector(".tv-zoom").textContent;
		button("fit").click();
		await wait(30);
		const fitted = zoomText();
		button("fit").focus();
		document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "+", bubbles: true, cancelable: true }));
		await wait(30);
		res.keyAfterToolbarClick = zoomText() !== fitted;
		const slider = app.querySelector(".sliders input[type=range]");
		const beforeKey = zoomText();
		if (slider) { slider.focus(); slider.dispatchEvent(new KeyboardEvent("keydown", { key: "-", bubbles: true, cancelable: true })); }
		await wait(30);
		res.keyLeavesSlidersAlone = zoomText() === beforeKey;
		for (let i = 0; i < 4; i++) button("in").click();
		await wait(50);
		const box = scroller.getBoundingClientRect();
		const left = scroller.scrollLeft, top = scroller.scrollTop;
		// Start the pan on the canvas background, away from nodes: the sizer itself.
		await drag(scroller.querySelector(".tv-sizer"), box.left + 5, box.top + 5, -150, -120);
		res.panned = scroller.scrollLeft !== left || scroller.scrollTop !== top;
		button("fit").click();
		await wait(50);
		const before = JSON.stringify(PROTO.S.layout);
		const nodes = [...scroller.querySelectorAll("[data-id]")];
		res.nodes = nodes.length;
		let moved = null;
		for (const node of nodes.slice(0, 6)) {
			for (const [dx, dy] of [[300, 0], [-300, 0], [0, 260], [300, 260]]) {
				const r = node.getBoundingClientRect();
				await drag(node, r.left + r.width / 2, r.top + r.height / 2, dx, dy);
				if (JSON.stringify(PROTO.S.layout) !== before) { moved = node.dataset.id; break; }
			}
			if (moved) break;
		}
		res.movedNode = moved;
		res.layoutAfterMove = JSON.stringify(PROTO.S.layout);
		button("export").click();
		await wait(30);
		const dialog = document.querySelector(".tv-export-box");
		try {
			const exported = JSON.parse(dialog.querySelector("textarea").value);
			res.exportParses = true;
			res.exportDiffers = JSON.stringify(exported) !== JSON.stringify(Object.fromEntries(Object.entries(PROTO.D).filter(([k]) => !k.startsWith("_"))));
			res.exportHasNoInternals = !Object.keys(exported).some(k => k.startsWith("_"));
			// A focus tree export carries the hoi4.focus_rewrite arguments, with the moved focus fixed and pinned in the plan.
			const tools = exported.focus_tree && exported.focus_tree.agent_tools;
			if (tools) {
				const rewrite = tools.focus_rewrite || {};
				const node = (tools.layout.nodes || []).find(n => n.id === moved) || {};
				const planned = ((rewrite.plan || {}).focuses || []).find(f => f.id === moved) || {};
				const pos = planned.position || {};
				res.rewriteReady = rewrite.layoutMode === "authored" && rewrite.treeId === tools.plan.id && pos.mode === "fixed" && pos.pinned === true
					&& pos.x === node.x && pos.y === node.y && !exported.focus_tree.focuses.some(f => "x" in f || "y" in f);
			}
		} catch (e) { res.exportParses = false; }
		dialog.querySelector(".tv-close").click();
		// Reset of the game keeps the layout; Reset layout clears it.
		reset.click(); reset.click();
		await wait(30);
		res.layoutSurvivesReset = JSON.stringify(PROTO.S.layout) === res.layoutAfterMove;
		button("undo").click();
		await wait(30);
		res.undone = JSON.stringify(PROTO.S.layout) === before;
		if (moved) {
			const node = scroller.querySelector(`[data-id="${moved}"]`);
			const r = node.getBoundingClientRect();
			await drag(node, r.left + r.width / 2, r.top + r.height / 2, 300, 0);
			await drag(node, r.left + r.width / 2, r.top + r.height / 2, 0, 260);
		}
		// Reset layout asks for a second click, and says what it clears.
		const relayout = button("relayout");
		relayout.click();
		await wait(30);
		res.relayoutAsks = Object.keys(PROTO.S.layout).length > 0 && /sure/i.test(relayout.textContent) && /undo/i.test(relayout.textContent);
		relayout.click();
		await wait(30);
		res.layoutCleared = Object.keys(PROTO.S.layout).length === 0 && (PROTO.S.layoutUndo || []).length === 0;
		// A research technology stays in its own year column, however far it is dragged.
		if (PROTO.D.kind === "tech_tree") {
			const el = scroller.querySelector(".tech:not([style*='display: none'])");
			const year = el.querySelector(".yr").textContent;
			const head = [...scroller.querySelectorAll(".years span")].find(s => s.textContent === year);
			const r = el.getBoundingClientRect();
			await drag(el, r.left + r.width / 2, r.top + r.height / 2, 1500, 0);
			const at = parseFloat(el.style.left), from = parseFloat(head.style.left), to = from + parseFloat(head.style.width);
			res.staysInYear = at >= from - 1 && at + 183 <= to + 1;
			button("relayout").click(); button("relayout").click();
			await wait(30);
		}
		return res;
	}
	// Checks on the page as it opens: Space only pauses and resumes, and "1 days" never shows.
	async function freshChecks(x) {
		x.dayText = PROTO.dayText(1) === "1 day" && PROTO.dayText(2) === "2 days";
		x.shownVs = PROTO.shownVs(34.6, 35) !== "35" && PROTO.shownVs(35, 35) === "35" && PROTO.shownVs(34.96, 35) !== "35";
		const target = app.querySelector(".proto-stage [role=button], .proto-stage button, .step");
		const pauseBtn = app.querySelector(".pause");
		const wasPaused = pauseBtn.classList.contains("paused");
		const kindBefore = JSON.stringify(PROTO.S.kind) + PROTO.S.log.length;
		target.focus();
		const down = new KeyboardEvent("keydown", { key: " ", code: "Space", bubbles: true, cancelable: true });
		target.dispatchEvent(down);
		const up = new KeyboardEvent("keyup", { key: " ", code: "Space", bubbles: true, cancelable: true });
		target.dispatchEvent(up);
		x.spaceToggled = pauseBtn.classList.contains("paused") !== wasPaused;
		x.spaceSwallowed = down.defaultPrevented && up.defaultPrevented;
		x.spaceStartsNothing = JSON.stringify(PROTO.S.kind) + PROTO.S.log.length === kindBefore;
		pauseBtn.click();
		if (pauseBtn.classList.contains("paused") !== wasPaused) pauseBtn.click();
		// Space in a slider or field is left to it.
		const input = app.querySelector(".sliders input");
		if (input) { input.focus(); const ev = new KeyboardEvent("keydown", { key: " ", code: "Space", bubbles: true, cancelable: true }); input.dispatchEvent(ev); x.spaceLeavesInputs = !ev.defaultPrevented; }
	}
	// Checks that need the page after play and Reset (it is at its start again), one set per kind.
	async function lateChecks(x) {
		const kind = PROTO.D.kind;
		const step = n => app.querySelector(`.step[data-days="${n}"]`).click();
		const stageText = () => app.querySelector(".proto-stage").innerText;
		if (kind === "tech_tree") {
			const slider = [...app.querySelectorAll(".slider-row")].find(r => /slots/i.test(r.textContent)).querySelector("input");
			slider.value = slider.max; slider.dispatchEvent(new Event("input", { bubbles: true }));
			for (const el of app.querySelectorAll(".tech.open")) { el.click(); await wait(0); }
			const running = PROTO.S.kind.tech.active.length;
			slider.value = slider.min; slider.dispatchEvent(new Event("input", { bubbles: true }));
			await wait(20);
			x.slotsRelease = running > Number(slider.min) && PROTO.S.kind.tech.active.length <= Number(slider.min) + PROTO.S.kind.tech.extra
				&& /left its slot/.test(app.querySelector(".log").textContent);
			// Text on a box has at least 4.5:1 against its plate, in every state shown.
			const lum = c => { const [r, g, b] = c.match(/[\d.]+/g).slice(0, 3).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
			const ratio = (a, b) => { const [x1, x2] = [lum(a), lum(b)].sort((m, n) => n - m); return (x1 + 0.05) / (x2 + 0.05); };
			let worst = 99;
			for (const meta of app.querySelectorAll(".tech .meta")) {
				const plate = getComputedStyle(meta).backgroundColor;
				for (const part of [meta, ...meta.querySelectorAll("span")]) worst = Math.min(worst, ratio(getComputedStyle(part).color, plate));
			}
			x.metaContrast = Math.round(worst * 100) / 100;
			// Fit measures the folder it is on: pressing it twice gives the same zoom, also right after a folder switch.
			const barOf = app.querySelector(".tv-bar"), zoomOf = () => barOf.querySelector(".tv-zoom").textContent;
			for (let i = 0; i < 5; i++) barOf.querySelector(".tv-in").click();
			app.querySelectorAll(".tab")[1].click();
			barOf.querySelector(".tv-fit").click();
			const first = zoomOf();
			barOf.querySelector(".tv-fit").click();
			x.fitAfterFolder = first === zoomOf() && parseInt(first) >= 50;
		}
		if (kind === "balance_of_power") {
			// The page flips at the game's boundary. Crossing one boundary four times in a week is one log line.
			const ranges = PROTO.D.balance_of_power.ranges.slice().sort((x, y) => x.min - y.min);
			const bound = ranges[1].max, bop = PROTO.S.kind.bop;
			bop.value = bound - 0.05; bop.range = ranges[1].id;
			for (let i = 0; i < 4; i++) { bop.value = bound + (i % 2 === 0 ? 0.05 : -0.05); PROTO.advance(1); }
			const lines = PROTO.S.log.filter(l => l.key === "cross:" + bound);
			x.mergesCrossings = lines.length === 1 && lines[0].count === 4 && /crossed .*four times this week/.test(lines[0].text.replace(/<[^>]+>/g, ""));
			x.noMargin = !/margin|points past/.test(app.innerText);
		}
		if (kind === "decisions") {
			const row = app.querySelector(".dec-row.open");
			if (row) {
				row.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: 60, clientY: 60 }));
				const tip = document.getElementById("proto-tip");
				const before = tip.textContent;
				row.click();
				await wait(20);
				x.tipFollows = /Click to take/.test(before) && !/Click to take/.test(tip.textContent);
			} else x.tipFollows = true;
			PROTO.S.res.pass_tolls = 19.6; PROTO.changed();
			x.topBarMatchesRefusal = /19\.6/.test(app.querySelector(".res-bar").textContent);
		}
		if (kind === "focus_tree") {
			const parse = d => (d.match(/-?[\d.]+,-?[\d.]+/g) || []).map(s => s.split(",").map(Number));
			// Two required parents enter apart, and their horizontals are at least 10 px apart.
			let apart = true;
			const byChild = {};
			for (const path of app.querySelectorAll("path.link[data-to]")) (byChild[path.dataset.to] ||= []).push(parse(path.getAttribute("d")));
			for (const lines of Object.values(byChild)) for (let i = 0; i < lines.length; i++) for (let j = i + 1; j < lines.length; j++) {
				const a = lines[i], b = lines[j];
				if (Math.abs(a[a.length - 1][0] - b[b.length - 1][0]) < 10) apart = false;
				const overlap = Math.min(Math.max(a[1][0], a[2][0]), Math.max(b[1][0], b[2][0])) - Math.max(Math.min(a[1][0], a[2][0]), Math.min(b[1][0], b[2][0]));
				if (a.length === 4 && b.length === 4 && overlap > 0 && Math.abs(a[1][1] - b[1][1]) < 10) apart = false;
			}
			x.andLinesApart = apart;
			// A moved focus under its parent's column: no link may run through another focus's box.
			const nodes = PROTO.D.focus_tree.agent_tools.layout.nodes;
			const child = PROTO.D.focus_tree.focuses.find(f => (f.prerequisites || []).length);
			const parent = nodes.find(n => n.id === child.prerequisites[0][0]);
			PROTO.S.layout = { [child.id]: { x: parent.x, y: Math.max(...nodes.map(n => n.y)) + 1 } };
			PROTO.changed();
			await wait(30);
			const box = id => { const e = app.querySelector(`.focus[data-id="${id}"]`); return { l: parseFloat(e.style.left), t: parseFloat(e.style.top) }; };
			let clean = true;
			for (const path of app.querySelectorAll("path.link[data-to]")) {
				const pts = parse(path.getAttribute("d"));
				for (const other of PROTO.D.focus_tree.focuses) {
					if (other.id === path.dataset.from || other.id === path.dataset.to) continue;
					const r = box(other.id);
					for (let i = 0; i + 1 < pts.length; i++) {
						const [xa, ya] = pts[i], [xb, yb] = pts[i + 1];
						if (Math.max(xa, xb) > r.l && Math.min(xa, xb) < r.l + 124 && Math.max(ya, yb) > r.t && Math.min(ya, yb) < r.t + 86) clean = false;
					}
				}
			}
			x.linksAvoidBoxes = clean;
			PROTO.S.layout = {}; PROTO.S.layoutUndo = []; PROTO.changed();
		}
		if (kind === "balance_sheet" && PROTO.D.balance_sheet.season) {
			const season = PROTO.D.balance_sheet.season;
			const gain = () => app.querySelector('tr[data-id="toll_daily_gain"] .v').textContent;
			step(1); await wait(20);
			x.winterStalls = /^\+0$/.test(gain()) && PROTO.S.res[season.resource] > 0;
			PROTO.advance(150); await wait(20);
			x.summerFlows = !/^\+0$/.test(gain()) && PROTO.S.res[season.resource] === 0;
			x.logInOrder = PROTO.S.log.every((l, i, all) => i === 0 || all[i - 1].day >= l.day);
			x.takenDecisionsListed = /\(cooldown\)/.test(app.querySelector(".mods").textContent);
			x.topBarFirst = app.querySelector(".res-bar .res .lbl").textContent === "Political power";
		}
		x.noOneDays = !/\b1 days\b/.test(app.innerText);
	}
	const pre = document.createElement("pre");
	pre.id = "selftest";
	pre.textContent = JSON.stringify(out);
	document.body.appendChild(pre);
})();
