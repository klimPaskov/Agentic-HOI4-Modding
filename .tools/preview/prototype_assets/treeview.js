// Shared tree view of the prototype pages (focus tree, research tree): free roam and basic layout handling.
// Drag the background to pan, wheel or pinch to zoom, arrow keys to move, fit to view. Drag a node to another
// cell of the game's grid: the lines follow live, the move can be undone, "Reset layout" puts every node back,
// and "Export design" gives the design file with the new places, for the agent to build the real tree from.
// The moved places live in PROTO.S.layout and survive Reset; only "Reset layout" clears them.
"use strict";
(() => {
	const R = PROTO;
	let preview = null; // {id, x, y} while a node is dragged: fractional grid place

	// The place of a node: the dragged place, a moved place, or the design's own place.
	R.layoutPos = (id, base) => {
		if (preview && preview.id === id) return { x: preview.x, y: preview.y };
		const moved = R.S.layout && R.S.layout[id];
		return moved ? { x: moved.x, y: moved.y } : { x: base.x, y: base.y };
	};
	R.isMoved = id => !!(R.S.layout && R.S.layout[id]);

	// opts: scroller, canvas, grid {x, y} (pixels a grid step), nodeSelector, idOf(el), basePos(id) -> {x, y},
	// allIds() -> ids, redraw() (draws nodes and lines from layoutPos), pathOf(id) -> ids (optional),
	// applyLayout(designCopy, places) (writes places {id: {x, y}} into the design copy), nameOf(id).
	R.treeView = opts => {
		const { scroller, canvas } = opts;
		let zoom = 1;
		scroller.classList.add("tv-scroller");
		scroller.tabIndex = 0;
		scroller.setAttribute("aria-label", "Tree view. Drag to move around, wheel to zoom, arrow keys to scroll, F to fit, plus and minus to zoom, Ctrl+Z to undo a move.");
		const sizer = document.createElement("div");
		sizer.className = "tv-sizer";
		canvas.parentNode.insertBefore(sizer, canvas);
		sizer.appendChild(canvas);
		canvas.style.transformOrigin = "0 0";

		function fitSizer() {
			canvas.style.transform = `scale(${zoom})`;
			sizer.style.width = canvas.offsetWidth * zoom + "px";
			sizer.style.height = canvas.offsetHeight * zoom + "px";
			if (zoomLabel) zoomLabel.textContent = Math.round(zoom * 100) + "%";
		}
		// Resize in the next frame: resizing inside the observer's own callback raises a "loop" error.
		let sizing = 0;
		if (window.ResizeObserver) new ResizeObserver(() => { if (!sizing) sizing = requestAnimationFrame(() => { sizing = 0; fitSizer(); }); }).observe(canvas);

		function setZoom(z, cx, cy) {
			const box = scroller.getBoundingClientRect();
			const mx = cx === undefined ? scroller.clientWidth / 2 : cx - box.left;
			const my = cy === undefined ? scroller.clientHeight / 2 : cy - box.top;
			const px = (scroller.scrollLeft + mx) / zoom, py = (scroller.scrollTop + my) / zoom;
			zoom = Math.min(2, Math.max(0.3, z));
			fitSizer();
			scroller.scrollLeft = px * zoom - mx;
			scroller.scrollTop = py * zoom - my;
		}
		function fit() {
			// Measure the tree as it is laid out now, at full size: a folder or a move changes its size, and the zoom the view had
			// changes the scroll bars, so lay out once at 100 % and again after the new zoom.
			for (let pass = 0; pass < 2; pass++) {
				// The canvas is at least as wide as its sizer, and the sizer is as wide as the last zoom made it: free it first, or the
				// old zoom is measured as the tree's own width.
				if (pass === 0) { zoom = 1; sizer.style.width = ""; sizer.style.height = ""; canvas.style.transform = "none"; }
				if (opts.redraw) opts.redraw();
				const w = canvas.offsetWidth, h = canvas.offsetHeight;
				if (!w || !h) return;
				zoom = Math.min(1, Math.max(0.3, Math.min((scroller.clientWidth - 8) / w, (scroller.clientHeight - 8) / h)));
				fitSizer();
			}
			scroller.scrollLeft = (sizer.offsetWidth - scroller.clientWidth) / 2;
			scroller.scrollTop = 0;
		}
		// The first view: the whole width when it stays readable (75 % or more), otherwise full size, centred, panned from there.
		function opening() {
			const w = canvas.offsetWidth;
			if (!w) return;
			zoom = Math.min(1, Math.max(0.75, (scroller.clientWidth - 8) / w));
			fitSizer();
			scroller.scrollLeft = Math.max(0, (sizer.offsetWidth - scroller.clientWidth) / 2);
			scroller.scrollTop = 0;
		}

		// --- toolbar ---------------------------------------------------------------------------------
		const bar = document.createElement("div");
		bar.className = "tv-bar";
		bar.innerHTML = `
			<button class="hoi-btn tv-fit" title="Fit the whole tree in the window (F)">Fit</button>
			<button class="hoi-btn tv-out" title="Zoom out (-)" aria-label="Zoom out">−</button>
			<span class="tv-zoom" aria-live="polite">100%</span>
			<button class="hoi-btn tv-in" title="Zoom in (+)" aria-label="Zoom in">+</button>
			<span class="tv-sep"></span>
			<button class="hoi-btn tv-undo" title="Undo the last move (Ctrl+Z)">Undo move</button>
			<button class="hoi-btn tv-relayout" title="Put every node back where the design file places it. Asks first, and clears the undo history.">Reset layout</button>
			<button class="hoi-btn tv-export" title="The design file with the places you arranged, for the agent to build from">Export design</button>`;
		scroller.parentNode.insertBefore(bar, scroller);
		const zoomLabel = bar.querySelector(".tv-zoom");
		bar.querySelector(".tv-fit").onclick = fit;
		bar.querySelector(".tv-in").onclick = () => setZoom(zoom * 1.2);
		bar.querySelector(".tv-out").onclick = () => setZoom(zoom / 1.2);
		bar.querySelector(".tv-undo").onclick = ev => undo(ev.currentTarget);
		// Reset layout asks first, as the game Reset does: two clicks, no browser dialog. It also clears the undo history, and says so.
		const relayout = bar.querySelector(".tv-relayout");
		let relayoutArmed = null;
		const disarmRelayout = () => {
			clearTimeout(relayoutArmed);
			relayoutArmed = null;
			relayout.textContent = "Reset layout";
			relayout.classList.remove("armed");
		};
		relayout.onclick = ev => {
			ev.stopPropagation();
			if (relayoutArmed) { disarmRelayout(); resetLayout(); return; }
			relayout.textContent = "Sure? Clears undo";
			relayout.classList.add("armed");
			relayoutArmed = setTimeout(disarmRelayout, 4000);
		};
		document.addEventListener("click", ev => { if (relayoutArmed && !relayout.contains(ev.target)) disarmRelayout(); }, true);
		bar.querySelector(".tv-export").onclick = exportDesign;

		function updateBar() {
			const moves = (R.S.layoutUndo || []).length;
			bar.querySelector(".tv-undo").disabled = !moves;
			bar.querySelector(".tv-relayout").disabled = !Object.keys(R.S.layout || {}).length;
		}
		R.onChange(updateBar);

		// --- moving nodes ----------------------------------------------------------------------------
		function occupant(id, x, y) {
			for (const other of opts.allIds()) {
				if (other === id) continue;
				const p = R.layoutPos(other, opts.basePos(other));
				if (p.x === x && p.y === y) return other;
			}
			return null;
		}
		function moveTo(id, to, el) {
			const from = R.layoutPos(id, opts.basePos(id));
			if (from.x === to.x && from.y === to.y) return false;
			const other = occupant(id, to.x, to.y);
			if (other) { R.refuse(el, `${R.esc(opts.nameOf(other))} already stands there.`); return false; }
			if (to.y < 0 || to.x < (opts.minX ? opts.minX() : -Infinity)) { R.refuse(el, "That is outside the tree."); return false; }
			const denied = opts.denyMove && opts.denyMove(id, to);
			if (denied) { R.refuse(el, denied); return false; }
			R.S.layout = R.S.layout || {};
			R.S.layoutUndo = R.S.layoutUndo || [];
			R.S.layoutUndo.push({ id, from: R.isMoved(id) ? { ...R.S.layout[id] } : null });
			const base = opts.basePos(id);
			if (to.x === base.x && to.y === base.y) delete R.S.layout[id];
			else R.S.layout[id] = { x: to.x, y: to.y };
			R.log(`Moved ${R.esc(opts.nameOf(id))} to x ${to.x}, y ${to.y}.`);
			R.changed();
			return true;
		}
		function undo(el) {
			const last = (R.S.layoutUndo || []).pop();
			if (!last) { R.refuse(el, "Nothing to undo."); return; }
			if (last.from) R.S.layout[last.id] = last.from; else delete R.S.layout[last.id];
			R.log(`Undid the move of ${R.esc(opts.nameOf(last.id))}.`);
			R.changed();
		}
		function resetLayout() {
			R.S.layout = {};
			R.S.layoutUndo = [];
			R.log("Every node is back where the design file places it.");
			R.changed();
		}

		// --- export ----------------------------------------------------------------------------------
		function exportDesign() {
			const copy = JSON.parse(JSON.stringify(R.D));
			for (const key of Object.keys(copy)) if (key.startsWith("_")) delete copy[key];
			const places = {};
			for (const id of opts.allIds()) places[id] = R.layoutPos(id, opts.basePos(id));
			opts.applyLayout(copy, places);
			const text = JSON.stringify(copy, null, "\t") + "\n";
			const box = document.createElement("div");
			box.className = "tv-export-box";
			box.setAttribute("role", "dialog");
			box.setAttribute("aria-label", "Export design");
			const moved = Object.keys(R.S.layout || {}).length;
			box.innerHTML = `<div class="hoi-panel"><h3>Export design</h3>
				<p>The design file with the places you arranged (${moved} moved). Save it as <b>${R.esc(R.D.slug)}.json</b> over the design, or give it to the agent.</p>${opts.exportNote ? `<p>${opts.exportNote()}</p>` : ""}
				<textarea readonly spellcheck="false"></textarea>
				<div class="tv-export-actions"><button class="hoi-btn tv-copy">Copy</button><button class="hoi-btn tv-download">Download</button><button class="hoi-btn tv-close">Close</button></div></div>`;
			box.querySelector("textarea").value = text;
			document.body.appendChild(box);
			const close = () => box.remove();
			box.querySelector(".tv-close").onclick = close;
			box.addEventListener("keydown", ev => { if (ev.key === "Escape") close(); });
			box.onclick = ev => { if (ev.target === box) close(); };
			box.querySelector(".tv-copy").onclick = ev => {
				const area = box.querySelector("textarea");
				area.focus();
				area.select();
				const done = () => { ev.target.textContent = "Copied"; };
				if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, () => { document.execCommand("copy"); done(); });
				else { document.execCommand("copy"); done(); }
			};
			box.querySelector(".tv-download").onclick = () => {
				const a = document.createElement("a");
				a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
				a.download = `${R.D.slug}.json`;
				document.body.appendChild(a);
				a.click();
				setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
			};
			box.querySelector(".tv-copy").focus();
			R.exported = text;
		}

		// --- pointer: pan the background, drag a node --------------------------------------------------
		let drag = null;
		let frame = 0;
		const redrawSoon = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; opts.redraw(); }); };
		scroller.addEventListener("pointerdown", ev => {
			if (ev.button !== 0) return;
			const node = ev.target.closest(opts.nodeSelector);
			if (node && canvas.contains(node)) {
				const id = opts.idOf(node);
				drag = { kind: "node", id, el: node, x: ev.clientX, y: ev.clientY, start: R.layoutPos(id, opts.basePos(id)), moved: false };
			} else {
				drag = { kind: "pan", x: ev.clientX, y: ev.clientY, left: scroller.scrollLeft, top: scroller.scrollTop, moved: false };
			}
		});
		window.addEventListener("pointermove", ev => {
			if (!drag) return;
			const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
			if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 6) return;
			if (!drag.moved) { drag.moved = true; document.getElementById("proto-tip") && (document.getElementById("proto-tip").style.display = "none"); }
			if (drag.kind === "pan") {
				scroller.classList.add("tv-panning");
				scroller.scrollLeft = drag.left - dx;
				scroller.scrollTop = drag.top - dy;
			} else {
				scroller.classList.add("tv-dragging");
				const gy = opts.gridY !== undefined ? opts.gridY : opts.grid.y;
				preview = { id: drag.id, x: drag.start.x + dx / (opts.grid.x * zoom), y: drag.start.y + dy / (gy * zoom) };
				if (opts.clampMove) preview = { id: drag.id, ...opts.clampMove(drag.id, preview) };
				redrawSoon();
			}
		});
		window.addEventListener("pointerup", () => {
			if (!drag) return;
			const was = drag;
			drag = null;
			scroller.classList.remove("tv-panning", "tv-dragging");
			if (was.kind === "node" && was.moved) {
				const to = { x: Math.round(preview.x), y: Math.round(preview.y) };
				preview = null;
				if (!moveTo(was.id, to, was.el)) opts.redraw();
			}
			if (was.moved) {
				// The click that ends a drag starts nothing.
				const swallow = e => { e.stopPropagation(); e.preventDefault(); };
				window.addEventListener("click", swallow, { capture: true, once: true });
				setTimeout(() => window.removeEventListener("click", swallow, { capture: true }), 0);
			}
		});

		scroller.addEventListener("wheel", ev => {
			ev.preventDefault();
			setZoom(zoom * Math.pow(1.0015, -ev.deltaY), ev.clientX, ev.clientY);
		}, { passive: false });
		scroller.addEventListener("scroll", () => { const t = document.getElementById("proto-tip"); if (t) t.style.display = "none"; });
		// The keys work while the pointer is over the tree or its toolbar, and after any click on the toolbar (a click on a button
		// moves the focus to the button, so a key handler on the scroller alone stopped working). Fields and sliders keep their keys.
		const wrap = scroller.parentNode;
		let hot = false, armedKeys = false;
		wrap.addEventListener("pointerenter", () => { hot = true; });
		wrap.addEventListener("pointerleave", () => { hot = false; });
		bar.addEventListener("click", () => { armedKeys = true; });
		document.addEventListener("pointerdown", ev => { if (!wrap.contains(ev.target)) armedKeys = false; }, true);
		scroller.addEventListener("pointerdown", () => { armedKeys = true; });
		document.addEventListener("keydown", ev => {
			if (!(hot || armedKeys || document.activeElement === scroller)) return;
			if (ev.target.closest("input, textarea, select, [contenteditable]") || document.querySelector(".tv-export-box")) return;
			if (ev.altKey || (ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() !== "z") return;
			const step = 60;
			if (ev.key === "ArrowLeft") scroller.scrollLeft -= step;
			else if (ev.key === "ArrowRight") scroller.scrollLeft += step;
			else if (ev.key === "ArrowUp") scroller.scrollTop -= step;
			else if (ev.key === "ArrowDown") scroller.scrollTop += step;
			else if (ev.key === "+" || ev.key === "=") setZoom(zoom * 1.2);
			else if (ev.key === "-") setZoom(zoom / 1.2);
			else if (ev.key === "f" || ev.key === "F" || ev.key === "0") fit();
			else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") undo(bar.querySelector(".tv-undo"));
			else return;
			ev.preventDefault();
		});

		// --- path highlight on hover ----------------------------------------------------------------------
		if (opts.pathOf) {
			canvas.addEventListener("pointerover", ev => {
				const node = ev.target.closest(opts.nodeSelector);
				if (!node || drag) return;
				const ids = new Set(opts.pathOf(opts.idOf(node)));
				canvas.classList.add("tv-pathing");
				canvas.querySelectorAll(opts.nodeSelector).forEach(el => el.classList.toggle("tv-on-path", ids.has(opts.idOf(el))));
				if (opts.onPath) opts.onPath(ids);
			});
			canvas.addEventListener("pointerleave", () => {
				canvas.classList.remove("tv-pathing");
				canvas.querySelectorAll(".tv-on-path").forEach(el => el.classList.remove("tv-on-path"));
				if (opts.onPath) opts.onPath(null);
			});
		}

		requestAnimationFrame(() => { fitSizer(); updateBar(); });
		return { fit, opening, setZoom, get zoom() { return zoom; }, refresh: fitSizer, moveTo, undo, resetLayout, exportDesign };
	};
})();
