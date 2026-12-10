// Shared runtime of the playable prototype pages. The generator inlines this file, the kind's file
// and `const DESIGN = {...}` into one static page. Contract: docs/prototype-pages.md.
"use strict";
const PROTO = (() => {
	const D = DESIGN;
	const KEY = "hoi4-prototype:" + D.slug + ":" + D._hash;
	const kinds = {};
	const listeners = [];
	let S = null;

	// --- numbers, resources and expressions -------------------------------------------------------
	const numberById = Object.fromEntries((D.numbers || []).map(n => [n.id, n]));
	const resourceById = Object.fromEntries((D.resources || []).map(r => [r.id, r]));

	function fresh() {
		return {
			day: 0,
			numbers: Object.fromEntries((D.numbers || []).map(n => [n.id, n.value])),
			res: Object.fromEntries((D.resources || []).map(r => [r.id, 0])),
			flags: {},
			modifiers: [],
			log: [],
			kind: {},
			started: false,
		};
	}

	function initResources() {
		for (const r of D.resources || []) S.res[r.id] = clampRes(r, num(r.start ?? 0));
	}

	// A numeric field is a number, a "$number_id", "@resource_id", or an expression string "= <expr>".
	function num(value) {
		if (typeof value === "number") return value;
		if (typeof value !== "string") return 0;
		if (value.startsWith("$") && /^\$[a-z0-9_]+$/.test(value)) return S.numbers[value.slice(1)] ?? 0;
		if (value.startsWith("@") && /^@[a-z0-9_]+$/.test(value)) return S.res[value.slice(1)] ?? 0;
		if (value.startsWith("=")) return evalExpr(value.slice(1));
		const parsed = Number(value);
		return Number.isFinite(parsed) ? parsed : 0;
	}

	// Safe arithmetic: numbers, $number, @resource, + - * / ( ), unary minus, min( ), max( ), clamp(v,lo,hi).
	function evalExpr(text) {
		const tokens = String(text).match(/\s*([0-9]*\.?[0-9]+|\$[a-z0-9_]+|@[a-z0-9_]+|min|max|clamp|round|[-+*/(),])/g) || [];
		let i = 0;
		const peek = () => (tokens[i] || "").trim();
		const take = () => (tokens[i++] || "").trim();
		function primary() {
			const t = take();
			if (t === "(") { const v = sum(); take(); return v; }
			if (t === "-") return -primary();
			if (t === "min" || t === "max" || t === "clamp" || t === "round") {
				take();
				const args = [sum()];
				while (peek() === ",") { take(); args.push(sum()); }
				take();
				if (t === "clamp") return Math.min(Math.max(args[0], args[1]), args[2]);
				if (t === "round") return Math.round(args[0]);
				return Math[t](...args);
			}
			return num(t.startsWith("$") || t.startsWith("@") ? t : Number(t));
		}
		function product() {
			let v = primary();
			while (peek() === "*" || peek() === "/") { const op = take(); const r = primary(); v = op === "*" ? v * r : (r === 0 ? 0 : v / r); }
			return v;
		}
		function sum() {
			let v = product();
			while (peek() === "+" || peek() === "-") { const op = take(); const r = product(); v = op === "+" ? v + r : v - r; }
			return v;
		}
		const value = sum();
		return Number.isFinite(value) ? value : 0;
	}

	function clampRes(r, value) {
		let v = value;
		if (r.max !== undefined) v = Math.min(v, num(r.max));
		if (r.min !== undefined) v = Math.max(v, num(r.min));
		return v;
	}

	function addRes(id, amount) {
		const r = resourceById[id];
		if (!r) return;
		S.res[id] = clampRes(r, S.res[id] + amount);
	}

	// --- conditions and effects -------------------------------------------------------------------
	const OPS = { ">": (a, b) => a > b, ">=": (a, b) => a >= b, "<": (a, b) => a < b, "<=": (a, b) => a <= b, "=": (a, b) => a === b, "!=": (a, b) => a !== b };

	function test(cond) {
		if (!cond) return true;
		if (Array.isArray(cond)) return cond.every(test);
		if (cond.text !== undefined) return true;
		if (cond.all) return cond.all.every(test);
		if (cond.any) return cond.any.some(test);
		if (cond.not) return !test(cond.not);
		if (cond.flag) return !!S.flags[cond.flag];
		if (cond.resource) return OPS[cond.op || ">="](S.res[cond.resource] ?? 0, num(cond.value));
		if (cond.number) return OPS[cond.op || ">="](S.numbers[cond.number] ?? 0, num(cond.value));
		if (cond.expr) return OPS[cond.op || ">="](evalExpr(cond.expr), num(cond.value));
		if (cond.day !== undefined) return OPS[cond.op || ">="](S.day, num(cond.day));
		for (const kind of Object.values(kinds)) {
			if (kind.test) { const r = kind.test(cond); if (r !== undefined) return r; }
		}
		return false;
	}

	function apply(effects, source) {
		for (const e of effects || []) {
			if (e.add) for (const [id, amount] of Object.entries(e.add)) addRes(id, num(amount));
			if (e.set_flag) S.flags[e.set_flag] = true;
			if (e.clr_flag) delete S.flags[e.clr_flag];
			if (e.modifier) S.modifiers.push({ name: e.modifier.name, text: e.modifier.text || "", per_day: e.modifier.per_day || null, until: e.modifier.days ? S.day + num(e.modifier.days) : null, source: source || "" });
			if (e.remove_modifier) S.modifiers = S.modifiers.filter(m => m.name !== e.remove_modifier);
			for (const kind of Object.values(kinds)) if (kind.apply) kind.apply(e);
		}
	}

	function fmt(v) {
		const n = Math.round(v * 100) / 100;
		return (Math.abs(n) >= 1000 ? n.toFixed(0) : String(n));
	}
	function signed(v) { return (v > 0 ? "+" : "") + fmt(v); }
	function label(id) {
		if (resourceById[id]) return resourceById[id].label;
		if (numberById[id]) return numberById[id].label;
		return id;
	}

	function describeCond(cond) {
		if (!cond) return "";
		if (Array.isArray(cond)) return cond.map(describeCond).join("<br>");
		if (cond.text) return esc(cond.text);
		if (cond.all) return cond.all.map(describeCond).join("<br>");
		if (cond.any) return "One of:<br>" + cond.any.map(c => "&nbsp;&nbsp;" + describeCond(c)).join("<br>");
		if (cond.not) return "Not: " + describeCond(cond.not);
		if (cond.flag) return "Has done: " + esc(cond.flag.replace(/_/g, " "));
		if (cond.resource) return `${esc(label(cond.resource))} ${esc(cond.op || ">=")} ${fmt(num(cond.value))}`;
		if (cond.number) return `${esc(label(cond.number))} ${esc(cond.op || ">=")} ${fmt(num(cond.value))}`;
		if (cond.expr) return `${esc(cond.label || cond.expr)} ${esc(cond.op || ">=")} ${fmt(num(cond.value))}`;
		if (cond.day !== undefined) return `Day ${esc(cond.op || ">=")} ${fmt(num(cond.day))}`;
		for (const kind of Object.values(kinds)) {
			if (kind.describe) { const r = kind.describe(cond); if (r !== undefined) return r; }
		}
		return esc(JSON.stringify(cond));
	}

	function met(cond) {
		const ok = test(cond);
		return `<span class="${ok ? "met" : "unmet"}">${describeCond(cond)}</span>`;
	}

	function describeEffects(effects) {
		const lines = [];
		for (const e of effects || []) {
			if (e.text) lines.push(esc(e.text));
			if (e.add) for (const [id, amount] of Object.entries(e.add)) {
				const v = num(amount);
				lines.push(`${esc(label(id))}: <span class="${v >= 0 ? "pos" : "neg"}">${signed(v)}</span>`);
			}
			if (e.modifier) lines.push(`Gains <b>${esc(e.modifier.name)}</b>${e.modifier.days ? ` for ${fmt(num(e.modifier.days))} days` : ""}${e.modifier.text ? ": " + esc(e.modifier.text) : ""}`);
			if (e.remove_modifier) lines.push(`Removes <b>${esc(e.remove_modifier)}</b>`);
			if (e.set_flag && !e.text) lines.push(`Sets ${esc(e.set_flag.replace(/_/g, " "))}`);
		}
		return lines.join("<br>");
	}

	function esc(text) {
		return String(text ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
	}

	// --- clock --------------------------------------------------------------------------------------
	let timer = null;
	function advance(days) {
		for (let d = 0; d < days; d++) {
			S.day += 1;
			for (const r of D.resources || []) {
				let gain = r.per_day !== undefined ? num(r.per_day) : 0;
				for (const m of S.modifiers) if (m.per_day && m.per_day[r.id] !== undefined) gain += num(m.per_day[r.id]);
				if (gain) addRes(r.id, gain);
			}
			S.modifiers = S.modifiers.filter(m => {
				if (m.until !== null && S.day >= m.until) { log(`${m.name} ended.`); return false; }
				return true;
			});
			for (const kind of Object.values(kinds)) if (kind.tick) kind.tick(1);
		}
		changed();
	}
	function play(speed) {
		pause();
		const delays = { 1: 700, 2: 350, 3: 160, 4: 70, 5: 25 };
		timer = setInterval(() => advance(1), delays[speed] || 350);
		document.querySelectorAll(".clock .speed").forEach(b => b.classList.toggle("on", Number(b.dataset.speed) === speed));
	}
	function pause() {
		if (timer) clearInterval(timer);
		timer = null;
		document.querySelectorAll(".clock .speed").forEach(b => b.classList.remove("on"));
	}

	function dateText() {
		const start = D.start_date ? new Date(D.start_date + "T12:00:00Z") : new Date(Date.UTC(1936, 0, 1, 12));
		const now = new Date(start.getTime() + S.day * 86400000);
		return now.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
	}

	// --- log, save, change -----------------------------------------------------------------------
	function log(text) {
		S.log.unshift({ day: S.day, date: dateText(), text });
		S.log = S.log.slice(0, 200);
	}
	function save() {
		try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) { /* storage may be off for file:// pages */ }
	}
	function load() {
		try {
			const raw = localStorage.getItem(KEY);
			if (raw) return Object.assign(fresh(), JSON.parse(raw));
		} catch (e) { /* ignore */ }
		return null;
	}
	function changed() {
		save();
		renderChrome();
		for (const fn of listeners) fn();
	}
	function reset() {
		pause();
		S = fresh();
		initResources();
		for (const kind of Object.values(kinds)) if (kind.reset) kind.reset();
		log("Started.");
		changed();
	}

	// --- tooltips -----------------------------------------------------------------------------------
	const tip = document.createElement("div");
	tip.id = "proto-tip";
	tip.setAttribute("role", "tooltip");
	function showTip(html, x, y) {
		tip.innerHTML = html;
		tip.style.display = "block";
		const w = tip.offsetWidth, h = tip.offsetHeight;
		tip.style.left = Math.min(x + 16, innerWidth - w - 8) + "px";
		tip.style.top = (y + 18 + h > innerHeight ? Math.max(8, y - h - 10) : y + 18) + "px";
	}
	function hideTip() { tip.style.display = "none"; }
	// Any element with a `tip` function property or a data-tip attribute gets a tooltip.
	function bindTips(root) {
		root.addEventListener("mousemove", ev => {
			const el = ev.target.closest("[data-tip], .has-tip");
			if (!el || !root.contains(el)) { hideTip(); return; }
			const html = el._tip ? el._tip() : el.dataset.tip;
			if (html) showTip(html, ev.clientX, ev.clientY); else hideTip();
		});
		root.addEventListener("mouseleave", hideTip);
		root.addEventListener("focusin", ev => {
			const el = ev.target.closest("[data-tip], .has-tip");
			if (!el) return;
			const html = el._tip ? el._tip() : el.dataset.tip;
			const box = el.getBoundingClientRect();
			if (html) showTip(html, box.right, box.top);
		});
		root.addEventListener("focusout", hideTip);
	}
	function setTip(el, fn) { el._tip = fn; el.classList.add("has-tip"); }

	// --- chrome: top bar, numbers panel, loop, log ------------------------------------------------
	let chrome = null;
	function buildChrome() {
		const app = document.getElementById("proto");
		app.innerHTML = `
			<div class="proto-top hoi-panel">
				<div class="res-bar"></div>
				<div class="clock">
					<span class="date"></span>
					<button class="hoi-btn pause" title="Pause (space)">❚❚</button>
					${[1, 2, 3, 4, 5].map(s => `<button class="hoi-btn speed" data-speed="${s}" title="Speed ${s}">${"›".repeat(s)}</button>`).join("")}
					<button class="hoi-btn step" data-days="1" title="Advance one day">+1 day</button>
					<button class="hoi-btn step" data-days="7" title="Advance one week">+1 week</button>
					<button class="hoi-btn step" data-days="30" title="Advance thirty days">+30 days</button>
					<button class="hoi-btn reset" title="Start again from the design's values">Reset</button>
				</div>
			</div>
			<div class="proto-main">
				<div class="proto-stage"></div>
				<aside class="proto-side">
					<section class="hoi-panel loop"><h3>Core loop</h3><p></p></section>
					<section class="hoi-panel numbers"><h3>Key numbers</h3><div class="sliders"></div></section>
					<section class="hoi-panel mods"><h3>Active effects</h3><div class="modlist"></div></section>
					<section class="hoi-panel log"><h3>Log</h3><ol></ol></section>
				</aside>
			</div>`;
		chrome = {
			app,
			res: app.querySelector(".res-bar"),
			date: app.querySelector(".clock .date"),
			stage: app.querySelector(".proto-stage"),
			sliders: app.querySelector(".numbers .sliders"),
			mods: app.querySelector(".mods .modlist"),
			log: app.querySelector(".log ol"),
		};
		app.querySelector(".loop p").textContent = D.loop;
		app.querySelector(".pause").onclick = pause;
		app.querySelectorAll(".speed").forEach(b => b.onclick = () => play(Number(b.dataset.speed)));
		app.querySelectorAll(".step").forEach(b => b.onclick = () => { pause(); advance(Number(b.dataset.days)); });
		// Two clicks, no browser dialog: a page opened inside an app or a preview pane often has confirm() switched off, and Reset then did nothing.
		const resetButton = app.querySelector(".reset");
		let armed = null;
		resetButton.onclick = () => {
			if (armed) {
				clearTimeout(armed);
				armed = null;
				resetButton.textContent = "Reset";
				resetButton.classList.remove("armed");
				reset();
				return;
			}
			resetButton.textContent = "Click again to reset";
			resetButton.classList.add("armed");
			armed = setTimeout(() => { armed = null; resetButton.textContent = "Reset"; resetButton.classList.remove("armed"); }, 4000);
		};
		document.addEventListener("keydown", ev => {
			if (ev.target.closest("input, textarea, select")) return;
			if (ev.code === "Space") { ev.preventDefault(); timer ? pause() : play(3); }
		});
		buildSliders();
		document.body.appendChild(tip);
		bindTips(app);
	}

	const SOURCE_TEXT = { vanilla: "base game", mod: "this mod's files", design: "design choice", estimate: "estimate, to be tested" };
	function buildSliders() {
		chrome.sliders.innerHTML = "";
		for (const n of D.numbers || []) {
			const row = document.createElement("div");
			row.className = "slider-row";
			const fixed = n.slider === false;
			row.innerHTML = `
				<label><span class="name">${esc(n.label)}</span> <span class="val"></span>${n.unit ? ` <span class="unit">${esc(n.unit)}</span>` : ""}</label>
				${fixed ? "" : `<input type="range" min="${n.min}" max="${n.max}" step="${n.step || 1}" aria-label="${esc(n.label)}">`}
				<span class="src src-${esc(n.source)}">${esc(SOURCE_TEXT[n.source] || n.source)}</span>`;
			setTip(row, () => `<b>${esc(n.label)}</b><br>Design value: ${fmt(n.value)}${n.unit ? " " + esc(n.unit) : ""}<br>From: ${esc(SOURCE_TEXT[n.source] || n.source)}<br>${esc(n.ref)}${n.note ? "<br><i>" + esc(n.note) + "</i>" : ""}`);
			const input = row.querySelector("input");
			if (input) {
				input.value = S.numbers[n.id];
				input.oninput = () => { S.numbers[n.id] = Number(input.value); changed(); };
			}
			row._update = () => {
				row.querySelector(".val").textContent = fmt(S.numbers[n.id]);
				row.classList.toggle("moved", S.numbers[n.id] !== n.value);
				if (input && Number(input.value) !== S.numbers[n.id]) input.value = S.numbers[n.id];
			};
			chrome.sliders.appendChild(row);
		}
	}

	function renderChrome() {
		if (!chrome) return;
		chrome.date.textContent = dateText();
		chrome.res.innerHTML = "";
		for (const r of D.resources || []) {
			const el = document.createElement("span");
			el.className = "res";
			const gain = (r.per_day !== undefined ? num(r.per_day) : 0) + S.modifiers.reduce((a, m) => a + (m.per_day && m.per_day[r.id] !== undefined ? num(m.per_day[r.id]) : 0), 0);
			el.innerHTML = `${r.icon ? `<span class="ico">${esc(r.icon)}</span>` : ""}<span class="lbl">${esc(r.label)}</span> <b>${fmt(S.res[r.id])}</b>${r.max !== undefined ? `<span class="max">/${fmt(num(r.max))}</span>` : ""}`;
			setTip(el, () => `<b>${esc(r.label)}</b>${r.description ? "<br>" + esc(r.description) : ""}<br>Daily change: <span class="${gain >= 0 ? "pos" : "neg"}">${signed(gain)}</span>`);
			chrome.res.appendChild(el);
		}
		chrome.sliders.querySelectorAll(".slider-row").forEach(row => row._update && row._update());
		chrome.mods.innerHTML = S.modifiers.length ? "" : `<p class="none">None yet.</p>`;
		for (const m of S.modifiers) {
			const el = document.createElement("div");
			el.className = "mod";
			el.innerHTML = `<b>${esc(m.name)}</b>${m.until !== null ? ` <span class="left">${m.until - S.day} days</span>` : ""}${m.text ? `<div>${esc(m.text)}</div>` : ""}`;
			chrome.mods.appendChild(el);
		}
		chrome.log.innerHTML = S.log.slice(0, 60).map(l => `<li><span class="when">${esc(l.date)}</span> ${l.text}</li>`).join("");
	}

	// --- public -------------------------------------------------------------------------------------
	function register(name, kind) { kinds[name] = kind; }
	function onChange(fn) { listeners.push(fn); }
	function start() {
		S = load();
		const restored = !!S;
		if (!S) { S = fresh(); initResources(); }
		buildChrome();
		const kind = kinds[D.kind];
		if (!kind) throw new Error("No runtime for kind " + D.kind);
		if (!S.kind || !restored) S.kind = {};
		kind.mount(chrome.stage);
		if (!restored) log("Started.");
		changed();
	}

	return {
		D, register, start, onChange, changed, advance, pause, log, apply, test, met, num, evalExpr,
		describeCond, describeEffects, esc, fmt, signed, label, setTip, addRes,
		get S() { return S; },
		get day() { return S.day; },
	};
})();
