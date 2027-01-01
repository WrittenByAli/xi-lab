// Motion for the Selection Room. Everything here is decoration: the page reads and
// works the same without it.
//
// - A 3D stadium (scene/stadium.js, built from frontend/src/scene/stadium.ts) sits behind
//   the page. Scrolling flies the camera from section to section, "Bowl a ball" plays a
//   delivery, and the scene answers to what the page does: a pick, an agent talking, a
//   published XI.
// - Blocks marked data-reveal come up the first time they scroll into view, headings turn
//   up word by word, and cards marked data-tilt lean towards the pointer.
//
// With reduced motion there is one still picture of the stadium and nothing moves. When a
// browser is driven by automation (navigator.webdriver) the camera steps without
// animation and reveals are skipped, so checkers and full-page screenshots never meet a
// hidden block. Add ?motion=1 to see the full version in an automated browser. Without
// WebGL, or on a machine too slow for it, the drawn ground stays instead.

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

/** The 3D stadium. Every method is safe to call before it loads, and if it never does. */
export class Stage {
  static scene = null;

  static async raise() {
    const host = document.querySelector("#stage");
    if (!host) return;
    try {
      const { createStadium } = await import("./scene/stadium.js");
      const canvas = document.createElement("canvas");
      host.prepend(canvas);
      Stage.scene = createStadium(canvas, {
        motion: reduced ? "fixed" : automated ? "step" : "full",
        // The first view is from high above; the camera then comes down into the ground.
        view: animated && scrollY < 80 ? "network" : "hero",
        onFail: Stage.lower,
      });
    } catch (error) {
      console.info("The 3D stadium is not shown here:", error?.message || error);
      Stage.lower();
      return;
    }
    root.classList.add("has-stage");
    requestAnimationFrame(() => {
      host.classList.add("is-up");
      Stage.follow();
    });
    addEventListener("resize", () => {
      Stage.scene?.resize();
      Stage.follow();
    });
    addEventListener("scroll", Stage.follow, { passive: true });
    if (animated) {
      addEventListener("pointermove", (e) => Stage.scene?.pointer((e.clientX / innerWidth) * 2 - 1, (e.clientY / innerHeight) * 2 - 1), { passive: true });
      Nets.open();
    }
    new MutationObserver(() => Stage.scene?.busy(document.body.classList.contains("is-busy"))).observe(document.body, { attributeFilter: ["class"] });
    document.addEventListener("xi:published", () => Stage.scene?.cheer());
  }

  /** Take the 3D scene away and leave the drawn ground. */
  static lower() {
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
    SECTIONS.forEach(([id], i) => {
      const el = document.getElementById(id);
      if (!el || i === 0) return;
      const t = (innerHeight * 0.92 - el.getBoundingClientRect().top) / (innerHeight * 0.8);
      if (t > 0) {
        at = i;
        part = Math.min(1, t);
      }
    });
    const from = SECTIONS[Math.max(0, at - 1)][1];
    Stage.scene.blend(at ? from : "hero", SECTIONS[at][1], at ? part : 0);
    root.style.setProperty("--away", String(at > 1 ? 1 : at ? part : 0));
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
    Motion.reveal();
    Motion.scrolling();
    if (reduced) {
      for (const svg of document.querySelectorAll(".hero-art svg")) svg.pauseAnimations?.();
    }
    if (animated) {
      Motion.tilt();
      Motion.headings();
    }
    // The scene is a large file, so it waits until the page itself is ready to use.
    const raise = () => (globalThis.requestIdleCallback || setTimeout)(() => Stage.raise(), { timeout: 1200 });
    if (document.readyState === "complete") raise();
    else addEventListener("load", raise, { once: true });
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
    const update = () => {
      head.classList.toggle("is-scrolled", scrollY > 8);
      const room = document.documentElement.scrollHeight - innerHeight;
      head.style.setProperty("--read", String(room > 0 ? Math.min(1, scrollY / room) : 0));
    };
    addEventListener("scroll", update, { passive: true });
    addEventListener("resize", update);
    update();
  }

  /** Cards lean towards the pointer, with a light that follows it. */
  static tilt() {
    if (!matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    document.addEventListener(
      "pointermove",
      (e) => {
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
        card.style.setProperty("--mx", `${x * 100}%`);
        card.style.setProperty("--my", `${y * 100}%`);
      },
      { passive: true },
    );
  }
}

if (typeof document !== "undefined" && document.querySelector) Motion.start();
