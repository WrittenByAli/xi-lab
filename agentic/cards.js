// The drawings the page and the chat share: an XI on the field, a win-chance meter, a swap
// result and the model's record. Each is built from the values it is given and nothing
// else, and each also says them as text.

/** Where the eleven stand, as [across, down] in percent. Illustrative, not real tactics. */
const PLACES = {
  keeper: [[50, 20]],
  bowl: [[50, 74], [27, 84], [73, 84], [12, 63], [88, 63], [50, 93]],
  field: [[30, 34], [70, 34], [16, 45], [84, 45], [34, 60], [66, 60], [10, 26], [90, 26], [50, 44], [50, 58]],
};
const SHORT_ROLE = { pure_bat: "bat", keeper_bat: "keeper", bat_allrounder: "all-rounder", bowl_allrounder: "all-rounder", pure_bowl: "bowler" };
export const roleClass = (role) =>
  role === "keeper_bat" ? "keeper" : role === "pure_bowl" ? "bowl" : role.endsWith("allrounder") ? "allround" : "bat";

export function el(tag, className = "", text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const surname = (name) => name.split(" ").slice(-1)[0];
const signed = (n) => (n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : "0");

/**
 * The XI standing on a tilted field.
 *
 * :param xi: Players in batting order, each with name, role and overs.
 * :param onPick: Called with a player's name when their token is pressed.
 */
export function fieldView(xi, onPick, label) {
  const box = el("div", "field3d");
  const plane = el("div", "field3d-plane");
  plane.append(el("div", "field3d-turf"));
  const list = el("ul", "field3d-xi");
  list.setAttribute("aria-label", label);
  const free = { bowl: [...PLACES.bowl], field: [...PLACES.field], keeper: [...PLACES.keeper] };
  xi.forEach((p, i) => {
    const kind = p.role === "keeper_bat" && free.keeper.length ? "keeper" : p.role === "pure_bowl" && free.bowl.length ? "bowl" : "field";
    const [x, y] = (free[kind].length ? free[kind] : free.field).shift() ?? [50, 50];
    const li = el("li");
    li.style.setProperty("--x", `${x}%`);
    li.style.setProperty("--y", `${y}%`);
    li.style.setProperty("--i", String(i));
    const b = el("button", `token role-${roleClass(p.role)}`);
    b.type = "button";
    b.setAttribute("aria-label", `${p.name}, ${SHORT_ROLE[p.role] || p.role}, bats at ${i + 1}${p.overs ? `, bowls ${p.overs} overs` : ""}`);
    b.title = p.name;
    b.append(el("span", "token-disc", String(i + 1)), el("span", "token-name", surname(p.name)));
    b.addEventListener("click", () => onPick(p.name, b));
    li.append(b);
    list.append(li);
  });
  plane.append(list);
  box.append(plane);
  return box;
}

/** Both win chances, the meter between them, and the firm call or "too close to call". */
export function forecastCard(f) {
  const card = el("div", "rcard rcard-forecast");
  const head = el("div", "rcard-head");
  head.append(el("span", "eyebrow", "Calibrated forecast"), el("span", `badge ${f.firm_call ? "firm" : "neutral"}`, f.firm_call ? `Firm call: ${f.firm_call}` : "Too close to call"));
  const sides = el("div", "duel");
  const side = (name, chance, cls) => {
    const d = el("div", `duel-side ${cls}`);
    d.append(el("strong", "tnum", chance), el("span", "", name));
    return d;
  };
  sides.append(side(f.team, f.win_chance, "a"), el("span", "duel-v", "v"), side(f.opponent, f.opponent_win_chance, "b"));
  const meter = el("div", "meter");
  meter.setAttribute("role", "img");
  meter.setAttribute("aria-label", `${f.team} ${f.win_chance}, ${f.opponent} ${f.opponent_win_chance}`);
  meter.style.setProperty("--share", f.win_chance);
  meter.append(el("span"));
  card.append(head, sides, meter);
  return card;
}

/** A swap test: the change in win chance on a line, with its 95% range. */
export function swapCard(t) {
  const card = el("div", "rcard rcard-swap");
  const tone = t.verdict === "swap looks better" ? "firm" : t.verdict === "swap looks worse" ? "against" : "neutral";
  const head = el("div", "rcard-head");
  head.append(el("span", "eyebrow", "Swap test"), el("span", `badge ${tone}`, t.verdict));
  const flip = el("div", "swap-flip");
  const who = (cls, label, name) => {
    const d = el("div", cls);
    d.append(el("small", "", label), el("strong", "", name));
    return d;
  };
  flip.append(who("out", "Out", t.out), el("span", "swap-arrow", "⇄"), who("in", "In", t.in));
  const [lo, hi] = t.simulated_range_points;
  const span = Math.max(2, Math.ceil(Math.max(Math.abs(lo), Math.abs(hi)) * 1.25));
  const at = (n) => `${((n + span) / (2 * span)) * 100}%`;
  const line = el("div", `whisker is-${tone}`);
  line.setAttribute("role", "img");
  line.setAttribute("aria-label", `Change ${signed(t.simulated_change_points)} points, 95% range ${lo} to ${hi}`);
  const bar = el("span", "whisker-bar");
  bar.style.left = at(lo);
  bar.style.right = `calc(100% - ${at(hi)})`;
  const dot = el("span", "whisker-dot");
  dot.style.left = at(t.simulated_change_points);
  line.append(el("span", "whisker-zero"), bar, dot, el("small", "l", `−${span}`), el("small", "c", "0"), el("small", "r", `+${span}`));
  const model = t.model_change_points == null ? "" : ` Calibrated model ${signed(t.model_change_points)} points, to ${t.model_win_chance_after}.`;
  card.append(head, flip, line, el("p", "small tnum", `Simulator ${signed(t.simulated_change_points)} points (95% range ${signed(lo)} to ${signed(hi)}) over ${t.simulations.toLocaleString("en")} paired matches.${model}`));
  return card;
}

/** The track of a ring and, over it, the part that fills up (.ring-dial in styles.css). */
function circles() {
  const draw = (tag, values) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(values)) node.setAttribute(name, value);
    return node;
  };
  const svg = draw("svg", { viewBox: "0 0 118 118", "aria-hidden": "true" });
  const ring = { cx: 59, cy: 59, r: 53 };
  svg.append(draw("circle", ring), draw("circle", { ...ring, pathLength: 100 }));
  return svg;
}

/** The model's record on matches it never saw: two rings. */
export function recordCard(r) {
  const card = el("div", "rcard rcard-record");
  const ring = (value, label) => {
    const d = el("div", "ring");
    d.style.setProperty("--v", String(parseFloat(value) / 100));
    const dial = el("div", "ring-dial");
    dial.append(circles(), el("strong", "tnum", value));
    d.append(dial, el("span", "", label));
    return d;
  };
  card.append(ring(r.firm_call_accuracy, "of firm calls right"), ring(r.accuracy, "of all matches right"));
  return card;
}
