// Motion for the Selection Room. Everything here is decoration: the page reads and
// works the same without it.
//
// - A 3D stadium (scene/stadium.js, built from frontend/src/scene/stadium.ts) sits behind
//   the page. It runs in a worker, which index.html starts as early as it can, so drawing it
//   does not hold up the page. The loading screen (index.html) stays until it is ready.
//   Scrolling flies the camera from section to section, "Bowl a ball" plays a delivery, and
//   the scene answers to what the page does: a pick, an agent talking, a published XI.
// - Blocks marked data-reveal come up the first time they scroll into view, headings turn
//   up word by word, and cards marked data-tilt lean towards the pointer.
//
// With reduced motion there is one still picture of the stadium and nothing moves. When a
// browser is driven by automation (navigator.webdriver) the camera steps without
// animation and reveals are skipped, so checkers and full-page screenshots never meet a
// hidden block. Add ?motion=1 to see the full version in an automated browser. Without
// WebGL, or on a machine too slow for it, the drawn ground stays instead.

import { openStadium, perFrame } from "./scene/client.js";

const root = document.documentElement;
export const reduced = Boolean(globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
const forced = new URLSearchParams(globalThis.location?.search || "").get("motion") === "1";
const automated = Boolean(globalThis.navigator?.webdriver) && !forced;
/** True when things may move. */
export const animated = !reduced && !automated;

const SECTIONS = [
  ["hero", "hero"],
  ["room", "room"],
  ["assistant", "meeting"],
  ["limits", "limits"],
  ["for-agents", "network"],
];
const CALLS = { 0: "Dot ball", 1: "One run", 2: "Two runs", 4: "Four", 6: "Six", W: "Bowled" };

/** Settles when the loading screen goes, or at once when there is none. */
const opened = new Promise((done) => (root.classList.contains("loading") ? addEventListener("xi:open", done, { once: true }) : done()));

/** Where things are on the page. Read once when the page changes size, not on every scroll:
    reading it makes the browser lay the page out again. */
class Layout {
  static tops = [];
  static room = 0;
  static listeners = [];

  static watch() {
    const read = perFrame(() => {
      Layout.tops = SECTIONS.map(([id]) => {
        const el = document.getElementById(id);
        return el ? el.getBoundingClientRect().top + scrollY : null;
      });
      Layout.room = root.scrollHeight - innerHeight;
      for (const tell of Layout.listeners) tell();
    });
    addEventListener("resize", read);
    if ("ResizeObserver" in globalThis) new ResizeObserver(read).observe(document.body);
    read();
  }
}

/** The 3D stadium. Every method is safe to call before it loads, and if it never does. */
export class Stage {
  static scene = null;

  static async raise() {
    const host = document.querySelector("#stage");
    if (!host) return;
    try {
      Stage.scene = await openStadium(host, {
        worker: Stage.worker,
        scene: () => import("./scene/stadium.js"),
        onStep: (step) => globalThis.xiLoader?.step(step),
        motion: reduced ? "fixed" : automated ? "step" : "full",
        // The first view is from high above; the camera then comes down into the ground.
        view: animated && scrollY < 80 ? "network" : "hero",
        onFail: Stage.lower,
      });
    } catch (error) {
      console.info("The 3D stadium is not shown here:", error?.message || error);
      Stage.lower();
      globalThis.xiLoader?.done();
      return;
    }
    root.classList.add("has-stage");
    for (const svg of host.ownerDocument.querySelectorAll(".hero-art svg")) svg.pauseAnimations?.();
    requestAnimationFrame(() => {
      host.classList.add("is-up");
      globalThis.xiLoader?.done();
      Stage.scene?.start();
      Stage.follow();
    });
    addEventListener("resize", perFrame(() => Stage.scene?.resize()));
    Layout.listeners.push(Stage.follow);
    addEventListener("scroll", perFrame(Stage.follow), { passive: true });
    if (animated) {
      addEventListener("pointermove", perFrame((e) => Stage.scene?.pointer((e.clientX / innerWidth) * 2 - 1, (e.clientY / innerHeight) * 2 - 1)), { passive: true });
      Nets.open();
    }
    new MutationObserver(() => Stage.scene?.busy(document.body.classList.contains("is-busy"))).observe(document.body, { attributeFilter: ["class"] });
    document.addEventListener("xi:published", () => Stage.scene?.cheer());
  }

  /** The scene's thread: the one index.html started, or a new one when there is none. */
  static worker() {
    const early = globalThis.xiScene;
    globalThis.xiScene = null;
    return early || new Worker(new URL("./scene/stadium.js", import.meta.url), { type: "module" });
  }

  /** Take the 3D scene away and leave the drawn ground. */
  static lower() {
    Stage.scene?.dispose();
    Stage.scene = null;
    root.classList.remove("has-stage");
    document.querySelector("#stage")?.classList.remove("is-up");
    document.querySelector("#stage canvas")?.remove();
    const nets = document.querySelector("#nets");
    if (nets) nets.hidden = true;
  }

  /** Point the camera at the section on screen, part way between two while they pass. */
  static follow() {
    if (!Stage.scene) return;
    let at = 0;
    let part = 0;
    Layout.tops.forEach((top, i) => {
      if (top === null || i === 0) return;
      const t = (innerHeight * 0.92 - (top - scrollY)) / (innerHeight * 0.8);
      if (t > 0) {
        at = i;
        part = Math.min(1, t);
      }
    });
    const from = SECTIONS[Math.max(0, at - 1)][1];
    Stage.scene.blend(at ? from : "hero", SECTIONS[at][1], at ? part : 0);
    const away = at > 1 ? 1 : at ? Math.round(part * 100) / 100 : 0;
    if (away === Stage.away) return;
    Stage.away = away;
    // On the stage itself: set on <html>, it would restyle the whole page on every scroll.
    document.querySelector("#stage").style.setProperty("--away", String(away));
    Stage.scene.veil(away);
  }

  static speaker(who) {
    Stage.scene?.speaker(who);
  }
}

/** "Bowl a ball": six deliveries to an over, just for fun. */
class Nets {
  static over = [];

  static open() {
    const nets = document.querySelector("#nets");
    if (!nets) return;
    nets.hidden = false;
    document.querySelector("#bowl").addEventListener("click", Nets.bowl);
    Nets.show();
  }

  static async bowl() {
    const button = document.querySelector("#bowl");
    if (button.disabled) return;
    button.disabled = true;
    if (Nets.over.length === 6) Nets.over = [];
    Nets.show();
    scrollTo({ top: 0, behavior: "smooth" });
    document.body.classList.add("is-playing");
    const outcome = await Stage.scene?.bowl();
    if (outcome) {
      Nets.over.push(outcome);
      Nets.show();
      Nets.call(outcome);
      await new Promise((done) => setTimeout(done, 1700));
    }
    document.body.classList.remove("is-playing");
    // The scene finishes its delivery before it takes another.
    const ready = setInterval(() => {
      if (Stage.scene?.playing()) return;
      clearInterval(ready);
      button.disabled = false;
      button.querySelector("span").textContent = Nets.over.length === 6 ? "Bowl another over" : "Bowl a ball";
    }, 120);
  }

  static show() {
    const runs = Nets.over.reduce((n, o) => n + (Number(o) || 0), 0);
    document.querySelector("#over").replaceChildren(
      ...Array.from({ length: 6 }, (_, i) => {
        const o = Nets.over[i];
        const li = document.createElement("li");
        li.className = o === undefined ? "" : `is-${o}`;
        li.textContent = o === undefined ? "" : o === "0" ? "•" : o;
        return li;
      }),
    );
    const out = Nets.over.filter((o) => o === "W").length;
    document.querySelector("#over-total").textContent = Nets.over.length ? `${runs} run${runs === 1 ? "" : "s"}${out ? `, ${out} wicket${out === 1 ? "" : "s"}` : ""}` : "New over";
  }

  static call(outcome) {
    const box = document.querySelector("#call");
    box.className = `call is-${outcome}`;
    box.setAttribute("aria-label", CALLS[outcome]);
    box.replaceChildren(
      ...[...CALLS[outcome]].map((c, i) => {
        const s = document.createElement("span");
        s.setAttribute("aria-hidden", "true");
        s.textContent = c === " " ? "\u00a0" : c;
        s.style.setProperty("--i", String(i));
        return s;
      }),
    );
    setTimeout(() => box.replaceChildren(), 1900);
  }
}

class Motion {
  static start() {
    // Not before the page is open: behind the loading screen all of it is drawn, and small.
    opened.then(() => {
      Motion.reveal();
      Layout.watch();
    });
    Motion.scrolling();
    if (reduced) {
      for (const svg of document.querySelectorAll(".hero-art svg")) svg.pauseAnimations?.();
    }
    if (animated) {
      Motion.tilt();
      Motion.headings();
    }
    Stage.raise();
  }

  static reveal() {
    const blocks = [...document.querySelectorAll("[data-reveal], .section-head")];
    if (!animated || !("IntersectionObserver" in globalThis) || blocks.length === 0) return;
    root.classList.add("motion");
    const seen = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.classList.add("is-in");
          seen.unobserve(entry.target);
        }
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.08 },
    );
    for (const block of blocks) seen.observe(block);
    // A link to #room or #assistant jumps past blocks; show anything above the fold too.
    addEventListener("hashchange", () => blocks.forEach((b) => b.getBoundingClientRect().top < innerHeight && b.classList.add("is-in")));
  }

  /** Section headings turn up word by word. The text itself does not change. */
  static headings() {
    for (const h of document.querySelectorAll(".section-head h2")) {
      const words = h.textContent.trim().split(/\s+/);
      h.replaceChildren(
        ...words.flatMap((w, i) => {
          const s = document.createElement("span");
          s.className = "word";
          s.textContent = w;
          s.style.setProperty("--i", String(i));
          return i ? [" ", s] : [s];
        }),
      );
    }
  }

  /** The masthead's shadow, and the ball that rolls along it as the page scrolls. */
  static scrolling() {
    const head = document.querySelector(".masthead");
    if (!head) return;
    const line = head.querySelector(".read-line");
    const ball = head.querySelector(".read-ball");
    const update = () => {
      head.classList.toggle("is-scrolled", scrollY > 8);
      const read = Layout.room > 0 ? Math.min(1, scrollY / Layout.room) : 0;
      line.style.transform = `scaleX(${read})`;
      ball.style.transform = `translateX(${read * (innerWidth - 12)}px) rotate(${read * 2400}deg)`;
    };
    addEventListener("scroll", perFrame(update), { passive: true });
    Layout.listeners.push(update);
  }

  /** Cards lean towards the pointer, with a light that follows it. */
  static tilt() {
    if (!matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    document.addEventListener(
      "pointermove",
      perFrame((e) => {
        const card = e.target.closest?.("[data-tilt]");
        if (Motion.leaning && Motion.leaning !== card) Motion.leaning.classList.remove("is-leaning");
        Motion.leaning = card;
        if (!card) return;
        const r = card.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width;
        const y = (e.clientY - r.top) / r.height;
        card.classList.add("is-leaning");
        card.style.setProperty("--ry", `${(x - 0.5) * 11}deg`);
        card.style.setProperty("--rx", `${(0.5 - y) * 9}deg`);
        card.style.setProperty("--mx", String(x));
        card.style.setProperty("--my", String(y));
      }),
      { passive: true },
    );
  }
}

if (typeof document !== "undefined" && document.querySelector) Motion.start();
