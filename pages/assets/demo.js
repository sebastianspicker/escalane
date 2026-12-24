(() => {
  "use strict";

  const MINUTE = 60000;
  const loadedAt = Date.now();
  const policy = [
    { label: "On-call phone", channel: "SMS", after: 0 },
    { label: "Response team", channel: "Signal", after: 1 },
    { label: "Site lead", channel: "SMS", after: 5 },
  ];
  const alarms = [
    { id: "FX-4821", person: "Morgan Ellis", room: "Room 204", place: "Floor 2, North wing", source: "Desk handset", severity: "P0", status: "triggered", age: 2 },
    { id: "FX-4820", person: "Harper Bell", room: "Room 118", place: "Floor 1, East wing", source: "Pull cord", severity: "P0", status: "triggered", age: 6, failed: 1 },
    { id: "FX-4819", person: "Avery Quinn", room: "Room 231", place: "Floor 2, North wing", source: "Desk handset", severity: "P1", status: "triggered", age: 11 },
    { id: "FX-4817", person: "Casey Rivera", room: "Room 102", place: "Floor 1, East wing", source: "Door sensor", severity: "P1", status: "acknowledged", age: 24, answered: 2, owner: "Demo Operator" },
    { id: "FX-4816", person: "Jordan Lin", room: "Room 215", place: "Floor 2, North wing", source: "Desk handset", severity: "P2", status: "acknowledged", age: 31, answered: 4, owner: "Alex Park" },
    { id: "FX-4815", person: "Riley Stone", room: "Room 126", place: "Floor 1, East wing", source: "Pull cord", severity: "P2", status: "resolved", age: 64, answered: 1, owner: "Alex Park", closer: "Alex Park" },
    { id: "FX-4814", person: "Taylor Moss", room: "Room 208", place: "Floor 2, North wing", source: "Desk handset", severity: "P2", status: "resolved", age: 82, answered: 3, owner: "Demo Operator", closer: "Demo Operator" },
    { id: "FX-4813", person: "Parker West", room: "Room 114", place: "Floor 1, East wing", source: "Door sensor", severity: "P1", status: "cancelled", age: 130, closer: "Alex Park" },
  ].map((alarm) => ({ notes: [], ...alarm, createdAt: loadedAt - alarm.age * MINUTE }));
  const names = { triggered: "Triggered", acknowledged: "Acknowledged", resolved: "Resolved", cancelled: "Cancelled" };
  const sections = { triggered: "Waiting for someone", acknowledged: "Acknowledged, still open" };
  const filters = { query: "", status: "", severity: "", sort: "newest" };
  const simulated = '<span class="simulated-label">Simulated</span>';
  let openAlarm = null;

  const one = (selector, root = document) => root.querySelector(selector);
  const isOpen = (alarm) => alarm.status === "triggered" || alarm.status === "acknowledged";
  const escape = (text) => { const box = document.createElement("i"); box.textContent = text; return box.innerHTML; };
  const clock = (at) => new Date(at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const duration = (minutes) => (minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`);
  const waited = (alarm) => `<time datetime="${new Date(alarm.createdAt).toISOString()}" data-relative>${duration(Math.floor((Date.now() - alarm.createdAt) / MINUTE))}</time>`;

  function announce(message) {
    const box = one("[data-demo-feedback]");
    box.textContent = message;
    box.hidden = false;
    window.clearTimeout(announce.timer);
    announce.timer = window.setTimeout(() => { box.hidden = true; }, 4200);
  }

  // The same stations as in the product: paged, failed, next, not needed, and the stop.
  function stations(alarm) {
    const end = alarm.answered === undefined ? Date.now() : alarm.createdAt + alarm.answered * MINUTE;
    const list = policy.map((step, index) => {
      const due = alarm.createdAt + step.after * MINUTE;
      if (alarm.failed === index) return { ...step, due, state: "failed", problem: `${step.channel}: failed, will be tried again` };
      if (due <= end) return { ...step, due, state: "sent", text: `${step.channel} sent ${clock(due)}` };
      if (alarm.status !== "triggered") return { ...step, due, state: "spared", text: "Not needed" };
      return { ...step, due, state: "next", text: `${step.channel} at ${clock(due)}` };
    });
    if (alarm.answered !== undefined) {
      const position = list.filter((step) => step.state !== "spared").length;
      list.splice(position, 0, { state: "stop", label: alarm.owner, text: `Acknowledged ${clock(end)}`, due: end });
    }
    return list;
  }

  function laneMarkup(alarm) {
    const list = stations(alarm);
    const items = list.map((station, index) => {
      const next = list[index + 1];
      const done = next && ["sent", "failed", "stop"].includes(next.state);
      const running = next?.state === "next" && station.state !== "next";
      const share = running ? Math.round(100 * Math.min(1, (Date.now() - station.due) / (next.due - station.due))) : 0;
      const live = running ? ` data-fill-from="${new Date(station.due).toISOString()}" data-fill-to="${new Date(next.due).toISOString()}"` : "";
      return `<li class="lane-${station.state}${done ? " is-covered" : ""}"><svg class="lane-track" aria-hidden="true" width="100%" height="6"><rect height="6" width="${done ? 100 : share}%"${live}></rect></svg><strong>${escape(station.label)}</strong>${station.text ? `<span>${escape(station.text)}</span>` : ""}${station.problem ? `<span class="lane-problem">${station.problem}</span>` : ""}</li>`;
    });
    return `<div class="lane"><ol aria-label="Escalation">${items.join("")}</ol></div>`;
  }

  const whereabouts = (alarm, tag, link = false) => `<${tag} class="room">${link ? `<a href="alarm.html">${alarm.room}</a>` : alarm.room}</${tag}><p class="who"><strong>${alarm.person}</strong></p><p class="place">${alarm.place}</p>`;
  const action = (alarm, status, label, style = "") => `<button class="button ${style}" type="button" data-simulated-action data-transition="${status}" data-alarm="${alarm.id}">${label} ${simulated}</button>`;

  function rowMarkup(alarm) {
    const main = alarm.status === "triggered" ? action(alarm, "acknowledged", "Acknowledge", "button-primary") : action(alarm, "resolved", "Resolve");
    return `<li class="alarm-row" data-alarm-id="${alarm.id}"><label class="cell-select"><input type="checkbox" name="alarm_id" value="${alarm.id}"><span class="visually-hidden">Select ${alarm.room}, ${alarm.person}</span></label><div class="cell-where">${whereabouts(alarm, "h3", true)}</div><div class="cell-lane">${laneMarkup(alarm)}</div><p class="cell-wait">${waited(alarm)}<span>since ${clock(alarm.createdAt)}</span><span class="severity severity-${alarm.severity.toLowerCase()}">${alarm.severity}</span></p><div class="cell-action">${main}</div></li>`;
  }

  function closedMarkup(list) {
    const rows = list.map((alarm) => `<tr class="alarm-row" data-alarm-id="${alarm.id}"><td><a href="alarm.html">${alarm.room}</a></td><td>${alarm.person}</td><td>${clock(alarm.createdAt)}</td><td>${alarm.answered === undefined ? "not acknowledged" : duration(alarm.answered)}</td><td>${names[alarm.status]} by ${alarm.closer}</td></tr>`);
    return `<div class="table-scroll"><table class="closed-table"><thead><tr><th scope="col">Room</th><th scope="col">Person</th><th scope="col">Created</th><th scope="col">Acknowledged after</th><th scope="col">Result</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  }

  function matches(alarm) {
    const text = [alarm.id, alarm.person, alarm.room, alarm.place, alarm.source].join(" ").toLowerCase();
    return (!filters.status || alarm.status === filters.status) && (!filters.severity || alarm.severity === filters.severity) && text.includes(filters.query);
  }

  function compare(left, right) {
    if (filters.sort === "oldest") return left.createdAt - right.createdAt;
    if (filters.sort === "severity") return left.severity.localeCompare(right.severity) || left.createdAt - right.createdAt;
    return right.createdAt - left.createdAt;
  }

  function renderWorklist() {
    const target = one("[data-demo-sections]");
    if (!target) return;
    const waiting = alarms.filter((alarm) => alarm.status === "triggered");
    const longest = [...waiting].sort((left, right) => left.createdAt - right.createdAt)[0];
    one("[data-demo-call]").classList.toggle("is-lit", waiting.length > 0);
    one("[data-demo-headline]").textContent = waiting.length === 0 ? "No alarm is waiting for someone" : waiting.length === 1 ? "1 alarm is waiting for someone" : `${waiting.length} alarms are waiting for someone`;
    one("[data-demo-longest]").innerHTML = longest ? `Longest wait ${waited(longest)}: ${longest.room}, ${longest.person}` : "New alarms appear here by themselves.";
    const shown = alarms.filter(matches).sort(compare);
    const parts = Object.entries(sections).map(([status, title]) => {
      const list = shown.filter((alarm) => alarm.status === status);
      return list.length ? `<section class="alarm-section"><h2><span class="section-count count-${status}">${list.length}</span> ${title}</h2><ul class="alarm-list">${list.map(rowMarkup).join("")}</ul></section>` : "";
    });
    const closed = shown.filter((alarm) => !isOpen(alarm));
    if (closed.length) parts.push(`<section class="alarm-section"><h2>Closed</h2>${closedMarkup(closed)}</section>`);
    target.innerHTML = parts.join("") || '<p class="alarm-section section-empty">No alarms match this view.</p>';
    one("[data-selection-bar]").hidden = true;
  }

  function activity(alarm) {
    const events = [[alarm.createdAt, "Alarm created"]];
    stations(alarm).forEach((station) => {
      if (station.state === "sent") events.push([station.due, `${station.channel} to ${station.label}: sent`]);
      if (station.state === "failed") events.push([station.due, `${station.channel} to ${station.label}: failed, will be tried again`]);
      if (station.state === "stop") events.push([station.due, `${station.label} acknowledged the alarm`]);
    });
    return [...events, ...alarm.notes].sort((left, right) => left[0] - right[0]).map(([at, text]) => `<li><time>${clock(at)}</time><span>${escape(text)}</span></li>`).join("");
  }

  const facts = (alarm) => [["Created", clock(alarm.createdAt)], ["Owner", alarm.owner], ["Severity", alarm.severity], ["Source", alarm.source], ["ID", alarm.id]].filter(([, value]) => value).map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join("");
  const stateLine = (alarm) => `<p class="head-state"><span class="status status-${alarm.status}">${names[alarm.status]}</span>${isOpen(alarm) ? waited(alarm) : ""}</p>`;

  // A closed alarm offers no actions, as in the product.
  function actions(alarm) {
    if (!isOpen(alarm)) return '<p class="action-closed">This alarm is closed. You can still add a note.</p>';
    const acknowledge = alarm.status === "triggered" ? action(alarm, "acknowledged", "Acknowledge alarm", "button-primary button-large") : "";
    return acknowledge + action(alarm, "resolved", "Resolve alarm") + action(alarm, "cancelled", "Cancel alarm", "button-danger");
  }

  function renderDetail() {
    const head = one("[data-demo-detail-head]");
    if (!head) return;
    const alarm = alarms[1];
    head.className = `alarm-head head-${alarm.status}`;
    head.innerHTML = `<a class="back-link" href="./">Back to worklist</a><div class="head-row"><div>${whereabouts(alarm, "h1")}</div>${stateLine(alarm)}</div>`;
    one("[data-demo-detail-lane]").innerHTML = laneMarkup(alarm);
    one("[data-demo-timeline]").innerHTML = activity(alarm);
    one("[data-demo-facts]").innerHTML = facts(alarm);
    one("[data-demo-actions]").innerHTML = actions(alarm);
  }

  function renderDrawer() {
    const content = one("[data-demo-drawer-content]");
    if (!content || !openAlarm) return;
    content.innerHTML = `<article class="drawer-detail"><header class="alarm-head head-${openAlarm.status}"><div class="head-row"><div tabindex="-1" data-drawer-title>${whereabouts(openAlarm, "h2")}</div><button class="button button-small" type="button" data-simulated-action data-close-drawer>Close ${simulated}</button></div>${stateLine(openAlarm)}</header><section aria-label="Escalation">${laneMarkup(openAlarm)}</section><section class="action-stack">${actions(openAlarm)}</section><section><h3>Activity</h3><ol class="timeline">${activity(openAlarm)}</ol></section><section><h3>Details</h3><dl class="facts">${facts(openAlarm)}</dl></section></article>`;
  }

  function render() { renderWorklist(); renderDetail(); renderDrawer(); }

  function transition(alarm, status) {
    const allowed = status === "acknowledged" ? alarm.status === "triggered" : isOpen(alarm);
    if (!allowed) return false;
    alarm.status = status;
    if (status === "acknowledged") {
      alarm.answered = (Date.now() - alarm.createdAt) / MINUTE;
      alarm.owner = "Demo Operator";
    } else {
      alarm.closer = "Demo Operator";
      alarm.notes.push([Date.now(), `Demo Operator ${status} the alarm`]);
    }
    return true;
  }

  function exportFixture() {
    const columns = ["id", "person", "room", "source", "severity", "status"];
    const quote = (value) => `"${String(value).replaceAll('"', '""')}"`;
    const rows = [columns, ...alarms.map((alarm) => columns.map((column) => alarm[column]))];
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([rows.map((row) => row.map(quote).join(",")).join("\n")], { type: "text/csv;charset=utf-8" }));
    link.download = "escalane-demo-alarms.csv";
    link.click();
    URL.revokeObjectURL(link.href);
    announce("CSV with fictional data prepared in this browser.");
  }

  function clickAction(button) {
    const drawer = one("[data-demo-drawer]");
    if (button.matches("[data-close-drawer]")) { drawer.close(); return; }
    if (button.matches("[data-demo-export]")) { exportFixture(); return; }
    if (button.matches("[data-demo-clear]")) {
      document.querySelectorAll("[data-simulation-row]").forEach((row) => row.remove());
      one("[data-simulation-empty]").hidden = false;
      return;
    }
    const status = button.dataset.transition || button.dataset.bulk;
    if (!status) return;
    const ids = button.dataset.alarm ? [button.dataset.alarm] : Array.from(document.querySelectorAll('input[name="alarm_id"]:checked'), (box) => box.value);
    const changed = alarms.filter((alarm) => ids.includes(alarm.id)).filter((alarm) => transition(alarm, status)).length;
    render();
    announce(`${changed} ${names[status].toLowerCase()} in this browser only. Nothing was sent.`);
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-simulated-action]");
    if (button) { clickAction(button); return; }
    const row = event.target.closest("[data-alarm-id]");
    const drawer = one("[data-demo-drawer]");
    if (!row || !drawer || event.target.closest("input, label")) return;
    event.preventDefault();
    openAlarm = alarms.find((alarm) => alarm.id === row.dataset.alarmId);
    renderDrawer();
    drawer.showModal();
    one("[data-drawer-title]", drawer).focus();
  });

  one("[data-demo-drawer]")?.addEventListener("close", () => {
    const row = one(`[data-alarm-id="${openAlarm?.id}"] a`);
    openAlarm = null;
    row?.focus();
  });

  document.querySelectorAll("[data-demo-filter]").forEach((field) => field.addEventListener("input", () => {
    filters[field.dataset.demoFilter] = field.dataset.demoFilter === "query" ? field.value.trim().toLowerCase() : field.value;
    renderWorklist();
  }));

  one("[data-demo-note]")?.addEventListener("submit", (event) => {
    event.preventDefault();
    alarms[1].notes.push([Date.now(), `Demo Operator: ${event.currentTarget.elements.note.value.trim()}`]);
    event.currentTarget.reset();
    render();
    announce("Note added in this browser only.");
  });

  one("[data-demo-responder]")?.addEventListener("submit", (event) => {
    event.preventDefault();
    event.currentTarget.hidden = true;
    one("[data-demo-responder-page]").classList.replace("responder-open", "responder-yours");
    one("[data-demo-answer]").hidden = false;
  });

  // The next step comes due while the page is open, unless somebody is busy with it.
  window.setInterval(() => {
    if (!one('input[name="alarm_id"]:checked') && !one("dialog[open]")) render();
  }, 15000);
  render();
})();
