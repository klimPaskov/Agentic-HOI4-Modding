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
		stage: app.querySelector(".proto-stage").innerText.replace(/\s+/g, " ").trim(),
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
	} catch (e) {
		out.errors.push(String(e && e.stack || e));
	}
	const pre = document.createElement("pre");
	pre.id = "selftest";
	pre.textContent = JSON.stringify(out);
	document.body.appendChild(pre);
})();
