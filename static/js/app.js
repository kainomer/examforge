/* NexTest front-end helpers: theme, mobile nav, toasts, confirm dialog,
   and a small fetch wrapper for the REST API (sends the CSRF token). */
(function () {
  "use strict";

  // ---- theme (light / dark), remembered per browser ----
  const root = document.documentElement;
  function storedTheme() {
    try { return localStorage.getItem("ef-theme"); } catch (e) { return null; }
  }
  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    document.querySelectorAll("[data-theme-label]").forEach(function (el) {
      el.textContent = theme === "dark" ? "Day mode" : "Night mode";
    });
  }
  const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  applyTheme(storedTheme() || (prefersDark ? "dark" : "light"));
  document.addEventListener("click", function (event) {
    const toggle = event.target.closest("[data-theme-toggle]");
    if (!toggle) return;
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem("ef-theme", next); } catch (e) { /* storage blocked: ignore */ }
    document.dispatchEvent(new CustomEvent("themechange", { detail: next }));
  });

  // ---- mobile navigation ----
  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-nav-toggle]")) {
      document.body.classList.toggle("nav-open");
      return;
    }
    if (document.body.classList.contains("nav-open") && !event.target.closest(".sidebar")) {
      document.body.classList.remove("nav-open");
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") document.body.classList.remove("nav-open");
  });

  // ---- toasts ----
  function toast(message, type) {
    let box = document.querySelector(".toasts");
    if (!box) {
      box = document.createElement("div");
      box.className = "toasts";
      box.setAttribute("role", "status");
      box.setAttribute("aria-live", "polite");
      document.body.appendChild(box);
    }
    const el = document.createElement("div");
    el.className = "toast" + (type === "error" ? " error" : "");
    const text = document.createElement("span");
    text.textContent = message;
    const close = document.createElement("button");
    close.type = "button";
    close.setAttribute("aria-label", "Dismiss");
    close.textContent = "×";
    close.addEventListener("click", function () { el.remove(); });
    el.append(text, close);
    box.appendChild(el);
    setTimeout(function () { el.remove(); }, type === "error" ? 8000 : 4500);
  }

  // A toast to show on the next page, for actions that end in a redirect.
  function toastNext(message) {
    try { sessionStorage.setItem("ef-toast", message); } catch (e) { /* storage blocked */ }
  }
  function showPendingToasts() {
    document.querySelectorAll("[data-flash-toast]").forEach(function (el) {
      toast(el.textContent.trim(), el.classList.contains("alert-success") ? "success" : "info");
      el.remove();
    });
    let queued = null;
    try { queued = sessionStorage.getItem("ef-toast"); sessionStorage.removeItem("ef-toast"); } catch (e) { /* ignore */ }
    if (queued) toast(queued, "success");
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", showPendingToasts);
  } else {
    showPendingToasts();
  }

  // ---- sidebar plants give their space back when the menu would need to scroll ----
  function fitSidebar() {
    const side = document.querySelector(".sidebar"), nav = side && side.querySelector(".nav");
    if (!nav || !side.querySelector(".side-deco")) return;
    // Step down only as far as needed: smaller plant first, then a plant that tucks behind the profile card.
    side.classList.remove("side-tight", "side-tighter", "side-tightest", "side-nodeco");
    side.style.removeProperty("--nav-pad");
    if (nav.scrollHeight <= nav.clientHeight + 2) return;
    side.classList.add("side-tight");
    if (nav.scrollHeight <= nav.clientHeight + 2) return;
    side.classList.add("side-tighter");
    if (nav.scrollHeight > nav.clientHeight + 2) side.classList.add("side-tightest");
    // Still no room (short screens): the menu matters more than the plant.
    if (nav.scrollHeight > nav.clientHeight + 2) side.classList.add("side-nodeco");
    // Spread whatever room is left evenly between the items so they never look squeezed.
    side.style.removeProperty("--nav-pad");
    const items = Array.prototype.filter.call(nav.querySelectorAll("a, summary"), function (el) { return el.offsetParent !== null; });
    const last = nav.lastElementChild;
    if (!items.length || !last) return;
    const used = last.getBoundingClientRect().bottom - nav.getBoundingClientRect().top + nav.scrollTop;
    const spare = nav.clientHeight - used - 4;
    if (spare > 0) side.style.setProperty("--nav-pad", Math.min(11, 5 + Math.floor(spare / (items.length * 2))) + "px");
  }
  window.addEventListener("load", fitSidebar);
  window.addEventListener("resize", fitSidebar);
  document.addEventListener("toggle", function (e) { if (e.target.closest && e.target.closest(".sidebar")) fitSidebar(); }, true);

  // ---- Ctrl+K (or Cmd+K) jumps to the search box; Escape closes the account menu ----
  document.addEventListener("keydown", function (event) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      const box = document.getElementById("nt-q");
      if (box) { event.preventDefault(); box.focus(); box.select(); }
    }
    if (event.key === "Escape") {
      document.querySelectorAll("details.nt-me[open], details.nt-kebab[open]").forEach(function (d) { d.open = false; });
    }
  });
  // Close the account menu or a row menu when clicking anywhere else.
  document.addEventListener("click", function (event) {
    document.querySelectorAll("details.nt-me[open], details.nt-kebab[open]").forEach(function (d) {
      if (!d.contains(event.target)) d.open = false;
    });
  });

  // ---- confirm dialog (accessible <dialog>) ----
  function confirmDialog(title, message, confirmLabel, safe) {
    return new Promise(function (resolve) {
      const dialog = document.getElementById("confirm-dialog");
      if (!dialog || typeof dialog.showModal !== "function") {
        resolve(window.confirm(message));
        return;
      }
      dialog.querySelector("[data-title]").textContent = title;
      dialog.querySelector("[data-message]").textContent = message;
      const ok = dialog.querySelector("[data-ok]");
      ok.textContent = confirmLabel || "Delete";
      ok.className = "btn " + (safe ? "btn-primary" : "btn-danger");   // green for "send", red for "delete"
      function done(value) {
        dialog.close();
        ok.removeEventListener("click", onOk);
        dialog.removeEventListener("close", onClose);
        resolve(value);
      }
      function onOk() { done(true); }
      function onClose() { resolve(false); }
      ok.addEventListener("click", onOk);
      dialog.addEventListener("close", onClose, { once: true });
      dialog.showModal();
    });
  }

  // ---- API helper ----
  const csrf = document.querySelector('meta[name="csrf-token"]');
  async function api(method, url, data) {
    const options = { method: method, headers: { "Accept": "application/json" }, credentials: "same-origin" };
    if (csrf) options.headers["X-CSRF-Token"] = csrf.content;
    if (data instanceof FormData) {
      options.body = data;
    } else if (data !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(data);
    }
    let response;
    try {
      response = await fetch(url, options);
    } catch (e) {
      throw { error: "Cannot reach the server. Check your connection and try again." };
    }
    if (response.status === 204) return null;
    let body = null;
    try { body = await response.json(); } catch (e) { body = null; }
    if (!response.ok) {
      throw Object.assign({ status: response.status }, body || { error: "Request failed (" + response.status + ")." });
    }
    return body;
  }

  function busy(button, on, label) {
    if (!button) return;
    if (on) {
      button.dataset.label = button.innerHTML;
      button.setAttribute("aria-busy", "true");
      button.disabled = true;
      button.innerHTML = '<span class="spinner" aria-hidden="true"></span> ' + (label || "Working...");
    } else {
      button.removeAttribute("aria-busy");
      button.disabled = false;
      if (button.dataset.label) button.innerHTML = button.dataset.label;
    }
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  // ---- sidebar: keep the current page visible when the menu has to scroll ----
  (function () {
    const nav = document.querySelector(".sidebar .nav");
    const active = nav && nav.querySelector("a[aria-current=\"page\"]");
    if (!active) return;
    const navBox = nav.getBoundingClientRect(), box = active.getBoundingClientRect();
    if (box.bottom > navBox.bottom - 20) nav.scrollTop += box.top - navBox.top - nav.clientHeight / 2;
  })();

  // ---- generic delete buttons: <button data-delete="/api/x/1" data-redirect="/x"> ----
  document.addEventListener("click", async function (event) {
    const button = event.target.closest("[data-delete]");
    if (!button) return;
    event.preventDefault();
    const ok = await confirmDialog(button.dataset.title || "Delete this record?",
      button.dataset.message || "This cannot be undone.", "Delete");
    if (!ok) return;
    busy(button, true, "Deleting...");
    try {
      await api("DELETE", button.dataset.delete);
      if (button.dataset.redirect) {
        toastNext(button.dataset.done || "Deleted.");
        window.location.href = button.dataset.redirect;
      } else {
        const row = button.closest("[data-row]");
        if (row) row.remove();
        toast("Deleted.");
        document.dispatchEvent(new CustomEvent("ef:deleted", { detail: button.dataset.delete }));
      }
    } catch (err) {
      toast(err.error || "Delete failed.", "error");
      busy(button, false);
    }
  });

  // ---- tabs ----
  document.addEventListener("click", function (event) {
    const tab = event.target.closest('[role="tab"]');
    if (!tab) return;
    const list = tab.closest('[role="tablist"]');
    list.querySelectorAll('[role="tab"]').forEach(function (t) {
      const selected = t === tab;
      t.setAttribute("aria-selected", String(selected));
      t.tabIndex = selected ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) panel.hidden = !selected;
    });
  });


  // ---- cozy extras: greeting and clock, tip of the day, page guides, count-up ----
  function safeGet(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function safeSet(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* ignore */ } }

  const greet = document.querySelector("[data-greeting]");
  if (greet) {
    const h = new Date().getHours();
    greet.textContent = h < 12 ? "Good morning" : (h < 18 ? "Good afternoon" : "Good evening");
  }
  const today = document.querySelector("[data-today]");
  const clock = document.querySelector("[data-clock]");
  function tick() {
    const now = new Date();
    if (today) today.textContent = now.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
    if (clock) clock.textContent = now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }
  if (today || clock) { tick(); setInterval(tick, 15000); }

  const TIPS = [
    "Approved questions are the only ones used in tests, so check the review queue often.",
    "Make a test blueprint (TOS) first. The generator uses it to pick the right mix of questions.",
    "Questions used recently are held back, so each new test feels fresh.",
    "Have many questions? Upload a Word, PDF, PowerPoint or Excel file in Add questions.",
    "Generate 2 to 5 sets at once. Each set gets its own answer key.",
    "Use the search box in the item bank to find any question by its words.",
    "Night mode is easier on the eyes in the evening. Find it at the bottom of this menu.",
    "Lost? Every page has a short guide at the top. Click it to open or close it.",
  ];
  const tipText = document.querySelector("[data-tip-text]");
  if (tipText) {
    let tipIndex = new Date().getDate() % TIPS.length;
    tipText.textContent = TIPS[tipIndex];
    const next = document.querySelector("[data-tip-next]");
    if (next) next.addEventListener("click", function () {
      tipIndex = (tipIndex + 1) % TIPS.length;
      tipText.classList.add("fade");
      setTimeout(function () { tipText.textContent = TIPS[tipIndex]; tipText.classList.remove("fade"); }, 250);
    });
  }

  document.querySelectorAll("details[data-guide]").forEach(function (el) {
    const key = "ef-guide:" + el.dataset.guide;
    if (safeGet(key) === "open") el.open = true;
    el.addEventListener("toggle", function () { safeSet(key, el.open ? "open" : "closed"); });
  });

  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!reduce) {
    document.querySelectorAll("[data-count]").forEach(function (el) {
      const target = parseInt(el.dataset.count, 10);
      if (!(target > 0)) return;
      const start = performance.now(), dur = 900;
      function step(t) {
        const p = Math.min(1, (t - start) / dur);
        el.textContent = Math.round(target * (1 - Math.pow(1 - p, 3)));
        if (p < 1) requestAnimationFrame(step);
      }
      el.textContent = "0";
      requestAnimationFrame(step);
    });
  }

  // ---- sign out: ask first ----
  document.addEventListener("submit", async function (event) {
    const form = event.target.closest("form[data-confirm-signout]");
    if (!form || form.dataset.confirmed) return;
    event.preventDefault();
    const ok = await confirmDialog("Sign out?", "You will need to enter your username and password again to come back.", "Sign out");
    if (ok) { form.dataset.confirmed = "1"; form.submit(); }
  });

  // Ready-made notes for result emails (templates/exams/_note_picker.html).
  document.querySelectorAll("[data-note-picker]").forEach(function (box) {
    const area = document.getElementById(box.dataset.target);
    const pick = box.querySelector("[data-note-pick]");
    pick.addEventListener("change", function () {
      const opt = pick.selectedOptions[0];
      if (!opt || !opt.dataset.body) return;
      area.value = opt.dataset.body;
      area.dispatchEvent(new Event("input", { bubbles: true }));
    });
    box.querySelector("[data-note-save]").addEventListener("click", async function () {
      const name = box.querySelector("[data-note-name]");
      const body = new FormData();
      body.append("name", name.value); body.append("body", area.value);
      try {
        const data = await api("POST", box.dataset.saveUrl, body);
        pick.innerHTML = '<option value="">Use a ready-made note...</option>';
        data.templates.forEach(function (t) {
          const o = document.createElement("option");
          o.textContent = t.name + (t.id ? " (yours)" : ""); o.dataset.body = t.body;
          pick.appendChild(o);
        });
        name.value = ""; box.querySelector("details").open = false;
        toast("Note saved. Pick it from the list next time.", "success");
      } catch (err) { toast(err.error || "Could not save the note.", "error"); }
    });
  });

  // Consultation schedule pickers (templates/exams/_schedule_fields.html).
  document.querySelectorAll("[data-schedule]").forEach(function (box) {
    const date = box.querySelector("[name=consult_date]"), from = box.querySelector("[name=consult_from]"),
          to = box.querySelector("[name=consult_to]"), place = box.querySelector("[name=consult_place]");
    const out = box.querySelector("[data-sched-text]"), clear = box.querySelector("[data-sched-clear]");
    const pad = function (n) { return String(n).padStart(2, "0"); };
    const iso = function (d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); };
    const clock = function (t) {
      const p = t.split(":"); let h = +p[0]; const ap = h >= 12 ? "PM" : "AM"; h = h % 12 || 12;
      return h + ":" + p[1] + " " + ap;
    };
    function text() {
      if (!date.value) return "";
      const d = new Date(date.value + "T00:00");
      let s = d.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" });
      if (from.value) s += ", " + clock(from.value) + (to.value ? " to " + clock(to.value) : "");
      if (place.value.trim()) s += ", " + place.value.trim().replace(/\s+/g, " ");
      return s;
    }
    function update() {
      const s = text();
      out.textContent = s || "no schedule";
      clear.hidden = !date.value;
      if (to.value && from.value && to.value <= from.value) to.setCustomValidity("End after the start time.");
      else to.setCustomValidity("");
      box.dispatchEvent(new CustomEvent("schedule", { bubbles: true, detail: s }));
    }
    box.querySelectorAll("[data-day],[data-weekday]").forEach(function (b) {
      b.addEventListener("click", function () {
        const d = new Date(); d.setHours(0, 0, 0, 0);
        if (b.dataset.day) d.setDate(d.getDate() + (+b.dataset.day));
        else { const want = +b.dataset.weekday; let add = (want - d.getDay() + 7) % 7; if (add === 0 || (want === 1 && add < 1)) add += 7; d.setDate(d.getDate() + add); }
        date.value = iso(d); update();
      });
    });
    box.querySelectorAll("[data-time]").forEach(function (b) {
      b.addEventListener("click", function () {
        const p = b.dataset.time.split("-"); from.value = p[0]; to.value = p[1];
        if (!date.value) { const d = new Date(); d.setDate(d.getDate() + 1); date.value = iso(d); }
        update();
      });
    });
    clear.addEventListener("click", function () { date.value = from.value = to.value = place.value = ""; update(); });
    [date, from, to, place].forEach(function (el) { el.addEventListener("input", update); el.addEventListener("change", update); });
  });

  // Result letters show the note and the schedule as they are typed (templates/exams/_letter.html).
  document.querySelectorAll("[data-note-source]").forEach(function (area) {
    area.addEventListener("input", function () {
      document.querySelectorAll("[data-note-out]").forEach(function (m) { m.textContent = area.value.trim() || "(no note)"; });
    });
  });
  document.addEventListener("schedule", function (e) {
    document.querySelectorAll("[data-when-out]").forEach(function (m) { m.textContent = e.detail; });
    document.querySelectorAll("[data-when-line]").forEach(function (m) { m.hidden = !e.detail; });
  });
  // "Fill in for everyone by score": show how many students fall in each range.
  document.querySelectorAll("[data-rules]").forEach(function (form) {
    const high = form.querySelector("[data-high]"), low = form.querySelector("[data-low]");
    const over = form.querySelector("[data-overwrite]");
    function count() {
      const h = parseFloat(high.value), l = parseFloat(low.value);
      form.querySelectorAll("[data-high-copy]").forEach(function (b) { b.textContent = isNaN(h) ? "?" : h; });
      form.querySelectorAll("[data-low-copy]").forEach(function (b) { b.textContent = isNaN(l) ? "?" : l; });
      const n = { high: 0, mid: 0, low: 0 };
      document.querySelectorAll("tr[data-pct]").forEach(function (tr) {
        if (tr.dataset.locked === "1" || (tr.dataset.chosen === "1" && !over.checked)) return;
        const pct = parseFloat(tr.dataset.pct);
        n[pct >= h ? "high" : (pct >= l ? "mid" : "low")] += 1;
      });
      Object.keys(n).forEach(function (k) {
        const el = form.querySelector('[data-n="' + k + '"]');
        el.textContent = n[k] + " student" + (n[k] === 1 ? "" : "s");
        el.classList.toggle("zero", !n[k]);
      });
    }
    [high, low, over].forEach(function (el) { el.addEventListener("input", count); el.addEventListener("change", count); });
    count();
  });
  // Links that point at the "Start an exam" form put the cursor in its first box.
  document.querySelectorAll("[data-focus-new]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      const box = document.querySelector(a.getAttribute("href"));
      if (!box) return;
      e.preventDefault();
      box.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(function () { box.focus({ preventScroll: true }); }, 350);
    });
  });
  // Tabs of the Failed students next steps (one panel at a time).
  document.querySelectorAll("[data-fu-tabs]").forEach(function (box) {
    const tabs = Array.from(box.querySelectorAll("[data-fu-tab]"));
    function show(key) {
      tabs.forEach(function (t) {
        const on = t.dataset.fuTab === key;
        t.setAttribute("aria-selected", on ? "true" : "false");
        document.getElementById("fu-p-" + t.dataset.fuTab).hidden = !on;
      });
    }
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { show(t.dataset.fuTab); });
      t.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
        next.focus(); show(next.dataset.fuTab);
      });
    });
    if (location.hash === "#remedial") show("remedial");
  });
  // Switch which student's letter is shown.
  document.querySelectorAll("[data-letter-tabs]").forEach(function (tabs) {
    tabs.addEventListener("click", function (e) {
      const b = e.target.closest("[data-show-letter]");
      if (!b) return;
      tabs.querySelectorAll("[data-show-letter]").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
      document.querySelectorAll("[data-letter-for]").forEach(function (l) { l.hidden = l.dataset.letterFor !== b.dataset.showLetter; });
    });
  });

  // Any form with data-confirm="question" asks first, in the page (data-confirm-title, data-confirm-ok optional).
  document.addEventListener("submit", async function (event) {
    const form = event.target;
    const button = event.submitter;
    // The question can sit on the form, or on just one of its buttons.
    const src = button && button.dataset.confirm ? button.dataset : form.dataset;
    if (!src || !src.confirm || form.dataset.confirmed) return;
    event.preventDefault();
    const ok = await confirmDialog(src.confirmTitle || "Are you sure?", src.confirm,
                                   src.confirmOk || "Delete", src.confirmSafe === "1");
    if (!ok) return;
    form.dataset.confirmed = "1";
    if (button && button.name) {        // keep the value of the button that was pressed
      const keep = document.createElement("input");
      keep.type = "hidden"; keep.name = button.name; keep.value = button.value;
      form.appendChild(keep);
    }
    if (button && button.formAction && button.hasAttribute("formaction")) form.action = button.formAction;
    form.submit();
  });

  window.EF = { api: api, toast: toast, toastNext: toastNext, confirm: confirmDialog, busy: busy, escape: escapeHtml };
})();

// A row menu near the bottom of the page opens upward, so "Download PDF" is never cut off.
document.addEventListener("toggle", function (event) {
  const menu = event.target;
  if (!menu.matches || !menu.matches("details.nt-kebab") || !menu.open) return;
  menu.classList.remove("nt-up");
  const list = menu.querySelector(".nt-kebab-menu"), main = document.querySelector(".main");
  if (!list) return;
  const limit = Math.min(window.innerHeight, main ? main.getBoundingClientRect().bottom : Infinity);
  if (list.getBoundingClientRect().bottom > limit - 8) menu.classList.add("nt-up");
}, true);

// A locked button explains why it cannot be used.
document.addEventListener("click", function (event) {
  const locked = event.target.closest && event.target.closest(".btn-locked");
  if (locked && window.EF && EF.toast) EF.toast(locked.getAttribute("title"), "info");
});

// ---- Filter bars (My Tests, Analytics): a dropdown or date applies right away; empty fields stay out of the address ----
(function () {
  document.querySelectorAll("form.filter-bar").forEach(function (form) {
    form.addEventListener("change", function (e) {
      if (e.target.matches("select, input[type=date]")) {
        if (form.requestSubmit) form.requestSubmit(); else form.submit();
      }
    });
    form.addEventListener("submit", function () {
      Array.prototype.forEach.call(form.elements, function (el) {
        if (el.name && !el.value) el.disabled = true;  // keeps the address short: /tests?by=1
      });
    });
  });
  // Coming back with the browser's Back button: turn those fields on again.
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form.filter-bar [disabled]").forEach(function (el) { el.disabled = false; });
  });
})();
