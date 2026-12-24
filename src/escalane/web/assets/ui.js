(() => {
  let dialogOpener = null;
  let drawerOpener = null;
  let drawerRequest = null;
  let formDirty = false;
  let lastListUse = 0;

  function markInterfaceReady() {
    document.body.classList.add("motion-settled", "js-ready");
  }

  // Typed text only. Ticking a row or searching loses nothing when the page reloads.
  function markFormDirty(event) {
    if (event.target.matches("textarea, input:not([type=checkbox]):not([type=search])")) formDirty = true;
  }

  // Private browsing and some policies make every access to localStorage throw.
  function readSetting(name) {
    try { return window.localStorage.getItem(name); } catch { return null; }
  }

  function saveSetting(name, value) {
    try { window.localStorage.setItem(name, value); } catch { /* The choice lasts for this page. */ }
  }

  function handleSubmit(event) {
    const form = event.target;
    if (event.defaultPrevented || !(form instanceof HTMLFormElement)) return;
    if (event.submitter?.formMethod === "dialog") return;
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    formDirty = false;
    if (event.submitter instanceof HTMLButtonElement) {
      const button = event.submitter;
      button.setAttribute("aria-busy", "true");
      window.setTimeout(() => { button.disabled = true; }, 0);
    }
  }

  // Templates render these forms in the page, so they work without this script.
  function initializeDialogs() {
    document.querySelectorAll("[data-dialog]").forEach((section) => {
      const dialog = document.createElement("dialog");
      dialog.id = section.id;
      dialog.setAttribute("aria-labelledby", section.getAttribute("aria-labelledby") || "");
      dialog.append(...section.childNodes);
      dialog.addEventListener("close", restoreDialogFocus);
      section.replaceWith(dialog);
    });
    document.querySelectorAll("[data-dialog-open], [data-dialog-close]").forEach((button) => { button.hidden = false; });
  }

  function handleDialogClick(event) {
    const openTrigger = event.target.closest("[data-dialog-open]");
    if (openTrigger) {
      const dialog = document.getElementById(openTrigger.dataset.dialogOpen);
      if (dialog instanceof HTMLDialogElement) {
        dialogOpener = openTrigger;
        dialog.showModal();
      }
      return;
    }
    const closeTrigger = event.target.closest("[data-dialog-close]");
    if (closeTrigger) closeTrigger.closest("dialog")?.close();
  }

  function restoreDialogFocus() {
    if (dialogOpener instanceof HTMLElement) dialogOpener.focus();
    dialogOpener = null;
  }

  function localizeTime(element) {
    const value = new Date(element.dateTime);
    if (Number.isNaN(value.valueOf())) return;
    if (element.hasAttribute("data-clock")) {
      const time = value.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      const today = value.toDateString() === new Date().toDateString();
      element.textContent = today ? time : `${value.toLocaleDateString()} ${time}`;
      return;
    }
    if (!element.hasAttribute("data-relative")) { element.textContent = value.toLocaleString(); return; }
    // Same format as the server, but it keeps counting while the page stays open.
    const minutes = Math.max(0, Math.floor((Date.now() - value.valueOf()) / 60000));
    element.textContent = minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
    element.title = value.toLocaleString();
  }

  // The way to the next step fills up while the page stays open.
  function fillLane(track) {
    const from = Date.parse(track.dataset.fillFrom);
    const share = (Date.now() - from) / (Date.parse(track.dataset.fillTo) - from);
    if (Number.isFinite(share)) track.setAttribute("width", `${Math.round(100 * Math.min(1, Math.max(0, share)))}%`);
  }

  function initializeRelativeTimes() {
    window.setInterval(() => {
      document.querySelectorAll("time[data-relative]").forEach(localizeTime);
      document.querySelectorAll("[data-fill-from]").forEach(fillLane);
    }, 5000);
  }

  // Says how old the data is, and never claims to be live when the server is out of reach.
  function connectionMonitor() {
    const pill = document.querySelector("[data-connection]");
    const text = pill?.querySelector("[data-connection-text]");
    let confirmedAt = Date.now();
    let dataAt = Date.now();
    // The server may answer the question for news and still fail to deliver the list.
    const failures = { poll: 0, list: 0 };
    let ended = false;
    const show = (message, offline) => {
      if (!text) return;
      if (text.textContent !== message) text.textContent = message;
      pill.classList.toggle("is-offline", offline);
    };
    const render = () => {
      if (!pill) return;
      if (ended) show(pill.dataset.expired, true);
      else if (failures.poll >= 2 || failures.list >= 2) show(pill.dataset.offline.replace("{time}", new Date(dataAt).toLocaleTimeString()), true);
      else {
        // Announcing every tick would drown a screen reader, so only changes of state are read out.
        text?.setAttribute("aria-hidden", "true");
        show(pill.dataset.liveText.replace("{seconds}", String(Math.floor((Date.now() - confirmedAt) / 1000))), false);
        return;
      }
      text?.removeAttribute("aria-hidden");
    };
    return {
      render,
      // The list on screen is as old as the last answer that still matched it.
      answered: (matches) => { confirmedAt = Date.now(); if (matches) dataAt = confirmedAt; failures.poll = 0; ended = false; render(); },
      renewed: () => { dataAt = Date.now(); failures.list = 0; render(); },
      failed: (part) => { failures[part] += 1; render(); },
      sessionEnded: () => { ended = true; render(); },
    };
  }

  const liveParts = (root) => Array.from(root.querySelectorAll("[data-live]"));
  const alarmList = () => document.querySelector('[data-live="list"]');
  // The server's own markup of each part, before times are translated into local ones.
  const served = new Map();
  let listStaleAt = Infinity;

  // Counted from now on, because the clocks of server and desk may differ.
  function noteStaleness() {
    const seconds = alarmList()?.dataset.staleIn;
    listStaleAt = seconds ? Date.now() + Number(seconds) * 1000 : Infinity;
  }

  // An unchanged part stays: it may have the focus, and a warning would be read out again.
  function exchangePart(part, next) {
    const name = part.dataset.live;
    const markup = next.outerHTML;
    if (served.get(name) === markup) return;
    served.set(name, markup);
    const hadFocus = part.contains(document.activeElement);
    next.querySelectorAll("time[datetime]").forEach(localizeTime);
    part.replaceWith(next);
    if (hadFocus && name !== "list") next.querySelector("a")?.focus();
  }

  // Rows must not move under a hand that is about to press something.
  function isListInUse() {
    return formDirty || Boolean(document.querySelector("dialog[open]")) || selectedAlarms().length > 0 || Date.now() - lastListUse < 10000;
  }

  // Fetches the page again and exchanges the parts that show alarms. While somebody works in
  // the list, only the head line changes, and a notice offers the rest.
  function refreshAlarms(notice, connection, changed) {
    fetch(window.location.href, { credentials: "same-origin", headers: { "X-Requested-With": "EscalaneUI" }, signal: AbortSignal.timeout(10000) })
      .then((response) => {
        if (!response.ok) throw new Error("worklist response failed");
        return response.text();
      })
      .then((page) => {
        const incoming = new DOMParser().parseFromString(page, "text/html");
        const parts = new Map(liveParts(incoming).map((part) => [part.dataset.live, part]));
        if (!parts.has("list")) throw new Error("worklist fragment missing");
        const inUse = isListInUse();
        const headline = document.querySelector('[data-live="call"] h1')?.textContent;
        const focused = document.activeElement?.closest?.(".alarm-row")?.dataset.drawerUrl;
        liveParts(document).forEach((part) => {
          const next = parts.get(part.dataset.live);
          if (!next || (inUse && part.dataset.live === "list")) return;
          exchangePart(part, next);
        });
        document.querySelector(".call")?.classList.toggle("is-lit", Boolean(incoming.querySelector(".call.is-lit")));
        document.title = incoming.title;
        connection.renewed();
        const spoken = document.querySelector("[data-live-announcement]");
        const current = document.querySelector('[data-live="call"] h1')?.textContent;
        if (spoken && current !== headline) spoken.textContent = current;
        if (inUse) { if (changed) notice.hidden = false; return; }
        notice.hidden = true;
        noteStaleness();
        updateSelection();
        if (focused) Array.from(document.querySelectorAll(".alarm-row")).find((row) => row.dataset.drawerUrl === focused)?.querySelector("a")?.focus();
      })
      .catch(() => {
        connection.failed("list");
        if (changed) notice.hidden = false;
      });
  }

  function poll(notice, connection) {
    const request = new XMLHttpRequest();
    request.open("GET", notice.dataset.pollUrl);
    request.timeout = 10000;
    request.setRequestHeader("X-Requested-With", "EscalaneUI");
    request.onerror = request.ontimeout = () => connection.failed("poll");
    request.onload = () => {
      if (request.status === 401) {
        // The reload shows the sign-in, but it must not throw away what somebody is typing.
        if (formDirty || document.querySelector("dialog[open]")) connection.sessionEnded();
        else window.location.reload();
        return;
      }
      let payload = null;
      try { payload = request.status === 200 ? JSON.parse(request.responseText) : null; } catch { /* An HTML page, for example from a proxy. */ }
      if (!payload?.revision) { connection.failed("poll"); return; }
      const changed = payload.revision !== alarmList()?.dataset.revision;
      connection.answered(!changed);
      // Pages that went out do not change an alarm, so the lanes say when they need a new look.
      if (changed || listStaleAt <= Date.now()) refreshAlarms(notice, connection, changed);
    };
    request.send();
  }

  function initializeNavigation() {
    const navigation = document.querySelector(".admin-nav");
    if (!(navigation instanceof HTMLDetailsElement)) return;
    const mobile = window.matchMedia("(max-width: 74rem)");
    // Filters fold away on phones, so that the alarms come first. Active ones stay in sight.
    document.querySelectorAll('[data-collapse-narrow]:not([data-collapse-narrow="keep"])').forEach((box) => {
      if (window.matchMedia("(max-width: 40rem)").matches) box.removeAttribute("open");
    });
    const sync = () => mobile.matches ? navigation.removeAttribute("open") : navigation.setAttribute("open", "");
    sync();
    mobile.addEventListener?.("change", sync);
    // On narrow screens the menu is a sheet: Escape or a click outside closes it.
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !mobile.matches || !navigation.open) return;
      navigation.removeAttribute("open");
      navigation.querySelector("summary")?.focus();
    });
    document.addEventListener("click", (event) => {
      if (mobile.matches && navigation.open && !navigation.contains(event.target)) navigation.removeAttribute("open");
    });
  }

  function initializeTheme() {
    const toggles = document.querySelectorAll("[data-theme-toggle]");
    if (!toggles.length) return;
    const stored = readSetting("escalane-theme");
    if (stored === "light" || stored === "dark") document.documentElement.dataset.theme = stored;
    const render = () => {
      const theme = document.documentElement.dataset.theme || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      const nextIsDark = theme !== "dark";
      toggles.forEach((toggle) => {
        if (!(toggle instanceof HTMLButtonElement)) return;
        const label = nextIsDark ? toggle.dataset.themeDarkLabel : toggle.dataset.themeLightLabel;
        toggle.setAttribute("aria-label", label || "Theme");
        toggle.title = label || "Theme";
      });
    };
    render();
    toggles.forEach((toggle) => {
      toggle.addEventListener("click", () => {
        const isDark = document.documentElement.dataset.theme === "dark" || (!document.documentElement.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
        const next = isDark ? "light" : "dark";
        document.documentElement.dataset.theme = next;
        saveSetting("escalane-theme", next);
        render();
      });
    });
  }

  function initializeSearchShortcut() {
    const search = document.querySelector("[data-search-shortcut]");
    if (!(search instanceof HTMLInputElement)) return;
    document.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        search.focus();
        search.select();
      }
    });
  }

  const alarmBoxes = () => Array.from(document.querySelectorAll('input[type="checkbox"][name="alarm_id"]'));
  const selectedAlarms = () => alarmBoxes().filter((box) => box.checked);

  function updateSelection() {
    const bar = document.querySelector("[data-selection-bar]");
    const output = document.querySelector("[data-selection-count]");
    if (!bar || !output) return;
    const count = selectedAlarms().length;
    output.textContent = String(count);
    bar.hidden = count === 0;
    alarmBoxes().forEach((box) => box.closest(".alarm-row")?.classList.toggle("selected", box.checked));
  }

  function initializeSelectionBar() {
    document.addEventListener("change", (event) => { if (event.target.name === "alarm_id") updateSelection(); });
    document.querySelector("[data-clear-selection]")?.addEventListener("click", () => {
      alarmBoxes().forEach((box) => { box.checked = false; });
      const reason = document.querySelector("#bulk-reason");
      if (reason) reason.value = "";
      formDirty = false;
      updateSelection();
    });
    updateSelection();
  }

  // The language takes effect on choice; the button is there for pages without JavaScript.
  function initializeLanguageChoice() {
    document.querySelectorAll(".language-form select").forEach((select) => {
      select.addEventListener("change", () => select.form.requestSubmit());
    });
  }

  function focusDrawerContent(drawer) {
    drawer.querySelector("[data-drawer-title]")?.focus();
  }

  function openDrawer(trigger) {
    const url = trigger.dataset.drawerUrl;
    const drawer = document.querySelector("#alarm-drawer");
    const content = drawer?.querySelector("[data-drawer-content]");
    if (!url || !(drawer instanceof HTMLDialogElement) || !(content instanceof HTMLElement)) return;
    // A slow answer for an alarm opened earlier must not replace this one.
    drawerRequest?.abort();
    const request = new AbortController();
    drawerRequest = request;
    drawerOpener = trigger;
    content.replaceChildren();
    drawer.showModal();
    drawer.setAttribute("aria-busy", "true");
    fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "EscalaneUI" }, signal: request.signal })
      .then((response) => {
        if (!response.ok) throw new Error("drawer response failed");
        return response.text();
      })
      .then((fragment) => {
        if (request.signal.aborted) return;
        content.innerHTML = fragment;
        drawer.removeAttribute("aria-busy");
        content.querySelectorAll("time[datetime]").forEach(localizeTime);
        focusDrawerContent(drawer);
      })
      .catch(() => { if (!request.signal.aborted) window.location.assign(url.replace("/drawer", "")); });
  }

  function loadOlderActivity(link) {
    const history = link.closest("[data-history-fragment]");
    const list = history?.querySelector("[data-history-list]");
    const status = history?.querySelector("[data-history-status]");
    if (!history || !list || !status || history.hasAttribute("aria-busy")) return;
    history.setAttribute("aria-busy", "true");
    link.setAttribute("aria-disabled", "true");
    status.textContent = status.dataset.loading;
    fetch(link.dataset.historyUrl, { credentials: "same-origin", headers: { "X-Requested-With": "EscalaneUI" } })
      .then((response) => {
        if (!response.ok) throw new Error("history response failed");
        return response.text();
      })
      .then((fragment) => {
        if (!history.isConnected) return;
        const parsed = new DOMParser().parseFromString(fragment, "text/html");
        const incoming = parsed.querySelector("[data-history-fragment]");
        if (!incoming) throw new Error("history fragment missing");
        const existing = new Set(Array.from(list.querySelectorAll("[data-history-event]"), (item) => item.dataset.historyEvent));
        const events = Array.from(incoming.querySelectorAll("[data-history-event]")).filter((item) => !existing.has(item.dataset.historyEvent));
        list.querySelector("[data-history-empty]")?.remove();
        events.forEach((item) => item.querySelectorAll("time[datetime]").forEach(localizeTime));
        list.prepend(...events);
        const navigation = history.querySelector("[data-history-navigation]");
        const next = incoming.querySelector("[data-older-activity]");
        navigation.replaceChildren(...(next ? [next] : []));
        status.textContent = events.length ? "" : status.dataset.empty;
        (events[0] || next || status).focus();
      })
      .catch(() => {
        status.textContent = status.dataset.error;
        link.focus();
      })
      .finally(() => {
        history.removeAttribute("aria-busy");
        link.removeAttribute("aria-disabled");
      });
  }

  function initializeDrawer() {
    const drawer = document.querySelector("#alarm-drawer");
    if (!(drawer instanceof HTMLDialogElement)) return;
    // One listener for all rows, because the list is exchanged while the page stays open.
    // The room is a link, so the keyboard gets here through its click as well.
    document.addEventListener("click", (event) => {
      const row = event.target.closest(".alarm-row[data-drawer-url]");
      if (!row || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if (event.target.closest("input, label, button, select, textarea")) return;
      if (String(window.getSelection())) return;
      event.preventDefault();
      openDrawer(row);
    });
    ["pointermove", "pointerdown", "keydown", "wheel"].forEach((type) => document.addEventListener(type, (event) => {
      if (event.target.closest?.("[data-worklist]")) lastListUse = Date.now();
    }, { passive: true }));
    drawer.addEventListener("click", (event) => {
      if (event.target.closest("[data-drawer-close]")) drawer.close();
      const older = event.target.closest("[data-older-activity]");
      if (older && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        loadOlderActivity(older);
      }
    });
    drawer.addEventListener("close", () => {
      drawerRequest?.abort();
      drawerRequest = null;
      formDirty = false;
      drawer.querySelector("[data-drawer-content]")?.replaceChildren();
      drawerOpener?.querySelector("a")?.focus();
      drawerOpener = null;
    });
  }

  function initializePolling() {
    const notice = document.querySelector("[data-poll-url]");
    if (!notice?.dataset.pollUrl) return;
    const interval = Number(notice.dataset.pollInterval) || 0;
    if (interval >= 5) {
      const connection = connectionMonitor();
      connection.render();
      window.setInterval(poll, interval * 1000, notice, connection);
      window.setInterval(connection.render, 5000);
      // Browsers slow down timers in hidden tabs, so check at once when somebody looks again.
      document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(notice, connection); });
    }
    notice.querySelector("[data-poll-refresh]")?.addEventListener("click", () => window.location.reload());
  }

  markInterfaceReady();
  initializeNavigation();
  initializeTheme();
  initializeSearchShortcut();
  initializeDialogs();
  initializeRelativeTimes();
  initializeSelectionBar();
  initializeLanguageChoice();
  document.addEventListener("input", markFormDirty);
  document.addEventListener("submit", handleSubmit);
  document.addEventListener("click", handleDialogClick);
  liveParts(document).forEach((part) => served.set(part.dataset.live, part.outerHTML));
  noteStaleness();
  document.querySelectorAll("time[datetime]").forEach(localizeTime);
  initializeDrawer();
  initializePolling();
})();
