"use strict";

const REGIMES = {
  TRENDING_UP: "Emelkedő trend", TRENDING_DOWN: "Csökkenő trend", RANGING: "Oldalazás",
  HIGH_VOLATILITY: "Erős mozgás", LOW_VOLATILITY: "Csendes piac", BREAKOUT: "Kitörés",
  UNKNOWN: "Még nem ismert",
};
const FEEDS = { OK: "Az adatok rendben vannak", SUSPECT: "Gyanús adat", STALE: "Elavult adat" };
const EVENTS = {
  proposal: "Javaslat", risk_decision: "Kockázati döntés", order: "Megbízás", fill: "Teljesülés",
  exit: "Kilépés", kill_switch: "Kill switch", started: "Indulás", stopped: "Leállás",
};
const DECISIONS = {
  BUY: "Vétel", SELL: "Eladás", NO_TRADE: "Nincs kereskedés", APPROVED: "Engedélyezve",
  REJECTED: "Elutasítva", ACTIVATED: "Bekapcsolva", RESET: "Feloldva", RESET_REFUSED: "Feloldás elutasítva",
};

const byId = (id) => document.getElementById(id);
const show = (id, text) => { byId(id).textContent = text; };
const number = (value, digits = 2) => Number(value).toLocaleString("hu-HU", {
  minimumFractionDigits: digits, maximumFractionDigits: digits,
});
const signed = (value) => (Number(value) > 0 ? "+" : "") + number(value);
const clock = (text) => text.slice(0, 16).replace("T", " ");

function fillList(id, rows) {
  byId(id).replaceChildren(...rows.flatMap(([name, value, isCritical]) => {
    const term = document.createElement("dt");
    const detail = document.createElement("dd");
    term.textContent = name;
    detail.textContent = value;
    detail.classList.toggle("critical", Boolean(isCritical));
    return [term, detail];
  }));
}

function fillTable(id, rows, numbersFrom = Infinity) {
  byId(id).replaceChildren(...rows.map((cells) => {
    const row = document.createElement("tr");
    row.append(...cells.map((text, index) => {
      const cell = document.createElement("td");
      cell.textContent = text;
      cell.classList.toggle("number", index >= numbersFrom);
      return cell;
    }));
    return row;
  }));
}

function shape(name, attributes, text) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text !== undefined) element.textContent = text;
  return element;
}

const pointers = {};

function drawChart(id, points) {
  const box = byId(id);
  if (points.length < 2) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Két percnyi piaci adat után jelenik meg.";
    box.replaceChildren(empty);
    return;
  }
  const width = box.clientWidth, height = box.clientHeight;
  const left = 64, right = 10, top = 8, bottom = 24;
  const values = points.map((point) => point[1]);
  let low = Math.min(...values), high = Math.max(...values);
  const margin = Math.max((high - low) * 0.05, 0.5);
  low -= margin;
  high += margin;
  const x = (index) => left + (width - left - right) * index / (points.length - 1);
  const y = (value) => top + (height - top - bottom) * (high - value) / (high - low);
  const svg = shape("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Az adatok táblázatban is olvashatók az oldal alján" });
  for (let step = 0; step <= 3; step++) {
    const value = low + (high - low) * step / 3;
    svg.append(shape("line", { class: "grid", x1: left, x2: width - right, y1: y(value), y2: y(value) }));
    svg.append(shape("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, number(value, high - low < 20 ? 1 : 0)));
  }
  svg.append(shape("text", { x: left, y: height - 6 }, clock(points[0][0]).slice(11)));
  svg.append(shape("text", { x: width - right, y: height - 6, "text-anchor": "end" }, clock(points.at(-1)[0]).slice(11)));
  svg.append(shape("polyline", { class: "series", points: values.map((value, index) => `${x(index)},${y(value)}`).join(" ") }));
  box.replaceChildren(svg);

  const point = () => {
    box.querySelectorAll(".cross, .dot, .tip").forEach((old) => old.remove());
    if (pointers[id] === undefined) return;
    const share = (pointers[id] - left) / (width - left - right);
    const index = Math.max(0, Math.min(points.length - 1, Math.round(share * (points.length - 1))));
    svg.append(shape("line", { class: "cross", x1: x(index), x2: x(index), y1: top, y2: height - bottom }));
    svg.append(shape("circle", { class: "dot", cx: x(index), cy: y(values[index]), r: 5 }));
    const tip = document.createElement("div"), strong = document.createElement("strong");
    tip.className = "tip";
    strong.textContent = number(values[index]);
    tip.append(strong, ` ${clock(points[index][0])}`);
    box.append(tip);
    tip.style.left = `${Math.max(0, Math.min(width - tip.offsetWidth, x(index) - tip.offsetWidth / 2))}px`;
  };
  box.onpointermove = (event) => { pointers[id] = event.clientX - box.getBoundingClientRect().left; point(); };
  box.onpointerleave = () => { delete pointers[id]; point(); };
  point();
}

function showWorker(text, kind) {
  show("worker", text);
  byId("worker").className = `state ${kind}`;
}

function showStatus(status) {
  showWorker(status.is_running ? "A program fut" : "A program nem fut, az adatok régiek", status.is_running ? "good" : "critical");
  byId("simulated").hidden = !status.is_simulated;
  const { account, risk, tick, position } = status;
  if (account) {
    show("equity", number(account.equity));
    show("unrealized", `${account.currency}, ebből nyitott: ${signed(account.unrealized)}`);
  }
  if (risk) {
    show("today", signed(risk.result_today));
    show("limit", `Veszteségkorlát: ${number(risk.loss_limit_today)}`);
    fillList("risk", [
      ["Új nyitás", risk.kill_switch || risk.daily_limit_hit || risk.paused_until ? "Tiltva" : "Engedélyezett", risk.kill_switch || risk.daily_limit_hit],
      ["Kill switch", risk.kill_switch ? risk.kill_switch.reason : "Kikapcsolva", risk.kill_switch],
      ["Napi korlát", risk.daily_limit_hit ? "Elérve" : "Nincs elérve", risk.daily_limit_hit],
      ["Egymás utáni veszteség", risk.consecutive_losses],
      ["Szünet eddig (UTC)", risk.paused_until ? clock(risk.paused_until) : "Nincs szünet"],
    ]);
  }
  if (tick) {
    show("price", number(tick.bid));
    show("spread", `Spread: ${number(tick.spread)}, ${clock(tick.timestamp)} UTC`);
  }
  show("regime", REGIMES[status.regime] ?? "–");
  show("feed", FEEDS[status.feed_status] ?? "");
  fillList("position", position ? [
    ["Irány", DECISIONS[position.side]],
    ["Méret (lot)", number(position.quantity)],
    ["Nyitóár", number(position.entry_price)],
    ["Stop-loss", position.stop_loss ? number(position.stop_loss) : "Nincs", !position.stop_loss],
    ["Take-profit", position.take_profit ? number(position.take_profit) : "Nincs"],
    ["Nyitva ettől (UTC)", clock(position.opened_at)],
  ] : [["Nincs nyitott pozíció", ""]]);
  drawChart("price-chart", status.history.map(([time, bid]) => [time, Number(bid)]));
  drawChart("equity-chart", status.history.map(([time, , equity]) => [time, Number(equity)]));
  if (byId("history").closest("details").open) {
    fillTable("history", status.history.toReversed().map(([time, bid, equity]) => [clock(time), number(bid), number(equity)]), 1);
  }
}

function showEvents(events) {
  const wanted = byId("all").checked ? events : events.filter((event) => event.decision !== "NO_TRADE");
  fillTable("events", wanted.slice(0, 50).map((event) => [
    event.timestamp.slice(0, 19).replace("T", " "),
    EVENTS[event.event_type] ?? event.event_type,
    event.strategy_id === "decision" ? "" : event.strategy_id ?? "",
    DECISIONS[event.decision] ?? event.decision ?? "",
    event.reason ?? "",
  ]));
}

async function load(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

async function refresh() {
  try {
    const [status, events] = await Promise.all([load("/api/status"), load("/api/events?limit=500")]);
    showStatus(status);
    showEvents(events);
  } catch (error) {
    showWorker(error.message === "503" ? "A program még nem futott" : "Nincs kapcsolat, az adatok régiek", "critical");
  }
  setTimeout(refresh, 1000);
}

byId("kill").addEventListener("submit", async (event) => {
  event.preventDefault();
  let isSent = false;
  try {
    const response = await fetch("/api/kill-switch", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
      body: JSON.stringify({ reason: byId("reason").value }),
    });
    isSent = response.ok;
  } catch { /* isSent stays false */ }
  show("kill-answer", isSent
    ? "Elküldve. A Kockázat résznél látszik, amikor életbe lépett."
    : "NEM sikerült elküldeni. Használd a kill_switch parancsot.");
  if (isSent) byId("reason").value = "";
});

refresh();
