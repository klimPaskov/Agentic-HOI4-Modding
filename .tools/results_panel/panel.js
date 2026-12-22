/* Results panel. The code knows no kinds of work, only roles: what came before stands left, the result right. Shows window.RESULTS_PANEL (made by results_panel.py) in #results-panel.
   Every text from the item file is set as text, never as markup. The page asks nothing and keeps nothing. */
(function (root) {
  "use strict";

  const VIEWER = "https://cdn.jsdelivr.net/npm/@google/model-viewer@4.0.0/dist/model-viewer.min.js";
  const oneLine = t => String(t).replace(/\s+/g, " ").trim();

  // The message of the "Something is wrong" button. The reader ends it with their own words.
  const wrongText = (d, it) => "Something is wrong with number " + it.number + ", \"" + oneLine(it.name) + "\" [" + it.id + "] in the results panel \"" + oneLine(d.title) + "\" (panel " + d.code + "): ";

  function start(d, host) {
    const doc = host.ownerDocument;
    function el(tag, cls, text, attrs) {
      const e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text !== undefined && text !== null) e.textContent = text;
      for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
      return e;
    }
    const button = (cls, text, act, attrs) => {
      const b = el("button", cls, text, { type: "button", ...attrs });
      b.addEventListener("click", act);
      return b;
    };
    const image = (p, alt, lazy) => el("img", "", null, { src: p.src, alt, width: p.w, height: p.h, ...(lazy ? { loading: "lazy", decoding: "async" } : {}) });
    host.textContent = "";

    // Filter, only when there is something to filter
    const groups = [...new Set(d.items.map(it => it.group))], rows = [];
    if (groups.length > 1) {
      const bar = el("div", "sp-row sp-filter", null, { role: "group", "aria-label": "Show" }), all = [];
      const show = group => { rows.forEach(([r, it]) => { r.hidden = !!group && it.group !== group; }); all.forEach(([b, k]) => b.setAttribute("aria-pressed", String(k === group))); };
      for (const k of ["", ...groups]) { const b = button("", k || "All", () => show(k)); all.push([b, k]); bar.append(b); }
      host.append(bar); show("");
    }

    // Full screen: one picture at a time, a model to turn, or a prototype
    const box = el("dialog", "sp-box"), top = el("div", "sp-top"), title = el("b"), stage = el("div", "sp-stage"), low = el("div", "sp-low");
    top.append(title, button("", "Close", () => box.close()));
    box.append(top, stage, low); host.append(box);
    let onKey = null, stop = null;
    box.addEventListener("close", () => { if (box.open) return; if (stop) stop(); stop = onKey = null; stage.textContent = low.textContent = ""; });
    box.addEventListener("keydown", e => { if (onKey) onKey(e); });
    function open(name, under) {
      if (stop) stop();
      stop = onKey = null;
      stage.textContent = low.textContent = "";
      title.textContent = name;
      if (under) title.append(el("span", "", under));
      box.setAttribute("aria-label", name);
      if (!box.open) box.showModal();
    }

    function pictures(it, list, at) {
      const p = list[at];
      open(it.name, p.label + (list.length > 1 ? ", " + (at + 1) + " of " + list.length : "") + (p.fw / p.fh > 2.2 ? ". Drag sideways for more" : ""));
      const img = el("img", "", null, { src: p.full, alt: p.label + ": " + it.name, draggable: "false" });
      stage.append(img);
      const go = by => pictures(it, list, (at + by + list.length) % list.length);
      if (list.length > 1) low.append(button("", "Previous", () => { go(-1); low.firstChild.focus(); }), button("", "Next", () => { go(1); low.lastChild.focus(); }));
      const W = p.fw, H = p.fh, touches = new Map(), long = W / H > 2.2;
      let two = false, floor = 1, z = 1, x = 0, y = 0, fit = 1, vw = 0, vh = 0, moved = 0, startX = 0, before = null;
      const paint = () => {
        const free = (size, view, at) => size <= view ? (view - size) / 2 : Math.min(0, Math.max(view - size, at));
        x = free(W * z, vw, x); y = free(H * z, vh, y);
        img.style.transform = "translate(" + x + "px," + y + "px) scale(" + z + ")";
      };
      const zoom = (to, cx, cy) => { to = Math.min(Math.max(to, floor), Math.max(4, fit * 6)); x = cx - (cx - x) * to / z; y = cy - (cy - y) * to / z; z = to; paint(); };
      const lay = () => {
        vw = stage.clientWidth; vh = stage.clientHeight; fit = Math.min(vw / W, vh / H, Math.max(1, Math.min(3, 480 / Math.max(W, H))));
        // A long strip starts large at its left end, so it can be read and pulled along.
        z = floor = long ? Math.max(fit, Math.min(vh * 0.62 / H, 1.5)) : fit;
        x = z > fit ? 0 : (vw - W * z) / 2; y = (vh - H * z) / 2; paint();
      };
      img.width = W; img.height = H; lay();
      const place = e => { const r = stage.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
      const down = e => { touches.set(e.pointerId, place(e)); stage.setPointerCapture(e.pointerId); if (touches.size === 1) { two = false; moved = 0; startX = e.clientX; } else two = true; before = null; };
      const move = e => {
        if (!touches.has(e.pointerId)) return;
        const old = touches.get(e.pointerId), now = place(e);
        touches.set(e.pointerId, now);
        if (touches.size === 1) { moved = Math.max(moved, Math.abs(e.clientX - startX)); x += now[0] - old[0]; y += now[1] - old[1]; paint(); return; }
        const [a, b] = [...touches.values()], far = Math.hypot(a[0] - b[0], a[1] - b[1]), mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        if (before) { x += mid[0] - before.mid[0]; y += mid[1] - before.mid[1]; zoom(z * far / before.far, mid[0], mid[1]); }
        before = { far, mid };
      };
      const up = e => {
        if (!touches.delete(e.pointerId)) return;
        before = null;
        if (touches.size || two || e.type === "pointercancel") return;
        const by = e.clientX - startX;
        if (moved < 6) { const [cx, cy] = place(e); if (z > floor * 1.05) zoom(floor, cx, cy); else zoom(floor * (long ? 2 : 2.5), cx, cy); }
        else if (W * z <= vw + 1 && Math.abs(by) > 50 && list.length > 1) go(by < 0 ? 1 : -1);
      };
      const wheel = e => { e.preventDefault(); const [cx, cy] = place(e); zoom(z * Math.exp(-e.deltaY * 0.0016), cx, cy); };
      const on = [["pointerdown", down], ["pointermove", move], ["pointerup", up], ["pointercancel", up], ["wheel", wheel, { passive: false }]];
      on.forEach(([n, f, o]) => stage.addEventListener(n, f, o));
      root.addEventListener("resize", lay);
      stop = () => { on.forEach(([n, f]) => stage.removeEventListener(n, f)); root.removeEventListener("resize", lay); };
      onKey = e => {
        if (e.key === "ArrowRight" && list.length > 1) go(1);
        else if (e.key === "ArrowLeft" && list.length > 1) go(-1);
        else if (e.key === "+" || e.key === "=") zoom(z * 1.4, vw / 2, vh / 2);
        else if (e.key === "-") zoom(z / 1.4, vw / 2, vh / 2);
      };
    }

    let viewer = null;
    function model(it) {
      open(it.name, "Drag to turn, pinch or scroll to come closer");
      const say = el("p", "sp-dark", "Loading the model"), dead = () => { say.className = ""; say.textContent = "The model did not load here. The pictures show it."; };
      stage.append(say);
      let here = true;
      stop = () => { here = false; };
      viewer = viewer || new Promise((ok, no) => {
        const s = el("script", "", null, { type: "module", src: VIEWER });
        s.onload = ok; s.onerror = () => { viewer = null; no(); };
        doc.head.append(s);
      });
      viewer.then(() => {
        if (!here) return;
        const v = el("model-viewer", "", null, { src: it.model, alt: it.name + ", to turn", "camera-controls": "", "interaction-prompt": "none", "animation-crossfade-duration": "0", 
          "camera-orbit": "28deg 82deg 105%", "min-camera-orbit": "auto auto 20%", "max-camera-orbit": "auto 100deg 220%", exposure: "1.05", "field-of-view": "30deg", ...(it.moves.length ? { "animation-name": it.moves[0] } : {}) });
        v.addEventListener("error", () => { v.remove(); low.textContent = ""; dead(); });
        v.addEventListener("load", () => {
          say.remove();
          const have = v.availableAnimations || [], calm = root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches, all = [];
          // Each movement brings its own extent, so that a long thrust or a fall stays in the frame, measured from the angle the reader looks from.
          const frame = name => {
            const f = (it.frames || {})[name];
            if (!f) return;
            const [x, y, z, high, ...around] = f, t = Math.tan(Math.PI / 12), o = v.getCameraOrbit();
            const step = Math.round(o.theta / Math.PI * 12), wide = around[(step % 12 + 12) % 12], deep = around[((step + 6) % 12 + 12) % 12];
            const far = 0.45 * deep + 1.12 * Math.max(high / t, wide / (t * v.clientWidth / v.clientHeight));
            v.minCameraOrbit = "auto auto " + far * 0.2 + "m"; v.maxCameraOrbit = "auto 100deg " + far * 2 + "m";
            v.cameraTarget = x + "m " + y + "m " + z + "m";
            v.cameraOrbit = o.theta + "rad " + o.phi + "rad " + far + "m";
          };
          const play = async name => { frame(name); v.animationName = name; await v.updateComplete; v.play(); all.forEach(([b, n]) => b.setAttribute("aria-pressed", String(n === name))); hold.textContent = "Pause"; };
          const hold = button("", "Pause", () => { if (v.paused) { v.play(); hold.textContent = "Pause"; } else { v.pause(); hold.textContent = "Play"; } });
          for (const m of it.moves) if (have.includes(m)) { const b = button("", m, () => play(m)); all.push([b, m]); low.append(b); }
          if (all.length) { low.append(hold); play(all[0][1]).then(() => { if (calm) { v.pause(); hold.textContent = "Play"; } }); }
        });
        stage.prepend(v);
      }, () => { if (here) dead(); });
    }

    function prototype(it) {
      open(it.name, it.try.label);
      const f = el("iframe", "", null, { src: it.try.src, title: it.name });
      f.addEventListener("load", () => { try { f.contentDocument.addEventListener("keydown", e => { if (e.key === "Escape") box.close(); }); } catch { /* another origin: the Close button stays */ } });
      stage.append(f);
    }

    const day = t => new Date(t + "T12:00").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

    function item(it) {
      const r = el("article", "sp-item", null, { "aria-label": it.name });
      r.append(el("h2", "", it.name), el("p", "", it.text));
      r.append(el("p", "sp-state", ["Number " + it.number, day(it.finished), it.count ? "shows a part of " + it.count + " in this style" : ""].filter(Boolean).join(", ") + "." + (it.state ? " " + it.state : "")));
      const list = [...it.row.filter(p => !p.video), ...it.icon, ...it.sheet];
      const look = p => pictures(it, list, list.indexOf(p));
      const figure = p => {
        const f = el("figure");
        f.style.flexGrow = p.w / p.h; // equal heights in one row
        if (p.video) f.append(el("video", "sp-video", null, { src: p.src, controls: "", preload: "metadata", playsinline: "", "aria-label": p.label + ": " + it.name }));
        else {
          const v = button("sp-view", null, () => look(p), { "aria-label": "Full screen: " + p.label });
          v.append(image(p, p.label + ": " + it.name, true)); f.append(v);
        }
        if (it.row.length > 1) f.append(el("figcaption", "", p.label));
        return f;
      };
      const beside = it.model ? el("div", "sp-beside") : r; // a model has its controls beside the pictures on a wide screen
      let side = null;
      if (it.row.length) {
        side = el("div", "sp-pics" + (!it.model && it.row.some(p => p.w / p.h > 1.1) ? " sp-wide" : ""));
        it.row.forEach(p => side.append(figure(p)));
        // A row is never taller than a screen, and a small picture is not blown up beyond twice its size.
        const tall = Math.min(660, 2 * Math.max(...it.row.map(p => p.video ? 330 : p.fh)));
        side.style.setProperty("--most", Math.round(it.row.reduce((a, p) => a + p.w / p.h, 0) * tall) + "px");
        if (!it.model) r.append(side);
      }
      const act = el("div", "sp-row sp-act");
      if (it.model) act.append(button("sp-main", it.moves.length ? "Turn the model and see it move" : "Turn the model", () => model(it)));
      if (it.compare) {
        const [a, b] = it.row, wrap = el("div"), s = el("div", "sp-slide"), ends = el("div", "sp-ends");
        const range = el("input", "", null, { type: "range", min: 0, max: 100, step: 0.5, value: 50, "aria-label": "Slide between " + a.label + " and " + b.label });
        range.addEventListener("input", () => s.style.setProperty("--at", range.value + "%"));
        s.append(image(a, a.label, true), image(b, b.label, true), el("i"), range);
        ends.append(el("span", "", a.label), el("span", "", b.label));
        wrap.append(s, ends); wrap.hidden = true; side.after(wrap);
        const t = button("", "Compare with a slider", () => { wrap.hidden = !wrap.hidden; side.hidden = !wrap.hidden; t.textContent = wrap.hidden ? "Compare with a slider" : "Show side by side"; });
        act.append(t);
      }
      const away = (text, href) => el("a", "sp-link", text, { href, target: "_blank", rel: "noopener" });
      if (it.try) act.append(/^https?:/.test(it.try.src) ? away(it.try.label, it.try.src) : button("", it.try.label, () => prototype(it)));
      if (it.link) act.append(away("Open the real thing", it.link));
      if (act.childNodes.length) beside.append(act);
      if (it.icon.length) {
        for (const [label, times] of [["At real size", 1], ["Enlarged", it.times]]) {
          const set = el("div", "sp-set"), g = el("div", "sp-tray");
          for (const p of it.icon) {
            const img = image(p, p.label, true); img.width = p.w * times; img.height = p.h * times; img.style.width = img.width + "px";
            if (times === 1) g.append(img);
            else { const b = button("sp-view", null, () => look(p), { "aria-label": "Full screen: " + p.label, title: p.label }); b.style.width = "auto"; b.append(img); g.append(b); }
          }
          set.append(el("div", "sp-label", label), g); r.append(set);
        }
      }
      if (it.realsize.length || it.sheet.length) {
        const more = el("div", "sp-more");
        for (const p of it.realsize) { const m = el("div"), i = image(p, p.label + ": " + it.name, true); i.className = "sp-map"; m.append(el("div", "sp-label", p.label), i); more.append(m); }
        if (it.sheet.length) { const m = el("div"), g = el("div", "sp-row sp-moves"); it.sheet.forEach(p => g.append(button("", p.label, () => look(p), { "aria-label": "Review sheet: " + p.label }))); m.append(el("div", "sp-label", "Review sheets"), g); more.append(m); }
        beside.append(more);
      }
      if (it.model) { const body = el("div", "sp-body"); body.append(side || el("div"), beside); r.append(body); }
      const foot = el("div", "sp-foot"), said = el("span", "sp-said", "", { role: "status" });
      foot.append(button("sp-wrong", "Something is wrong: copy a message", () => {
        const text = wrongText(d, it);
        const manual = () => { said.textContent = "Copying was blocked. Copy this by hand and add what is wrong:"; said.append(el("code", "", text)); };
        try { root.navigator.clipboard.writeText(text).then(() => { said.textContent = "Copied. Paste it into the chat and add what is wrong."; }, manual); } catch { manual(); }
      }), said);
      r.append(foot);
      return r;
    }
    d.items.forEach(it => { const r = item(it); rows.push([r, it]); host.append(r); });
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { wrongText };
  else if (root.RESULTS_PANEL) start(root.RESULTS_PANEL, root.document.getElementById("results-panel"));
})(typeof window !== "undefined" ? window : globalThis);
