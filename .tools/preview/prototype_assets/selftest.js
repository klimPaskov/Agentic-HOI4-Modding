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
		button("relayout").click();
		await wait(30);
		res.layoutCleared = Object.keys(PROTO.S.layout).length === 0;
		return res;
	}
	const pre = document.createElement("pre");
	pre.id = "selftest";
	pre.textContent = JSON.stringify(out);
	document.body.appendChild(pre);
})();
