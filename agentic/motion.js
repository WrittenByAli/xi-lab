// Motion for the Selection Room. Everything here is decoration: the page reads and
// works the same without it.
//
// - Blocks marked data-reveal fade up the first time they scroll into view.
// - The masthead gains a shadow once the page scrolls.
// - The ground illustration's ball stops when motion is reduced.
//
// Reveals are skipped, and every block stays visible, when the visitor asks for
// reduced motion and when a browser is driven by automation (navigator.webdriver),
// so checkers and full-page screenshots never meet a hidden block.

const root = document.documentElement;
const reduced = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const automated = Boolean(globalThis.navigator?.webdriver);

function revealOnScroll() {
  const blocks = [...document.querySelectorAll("[data-reveal]")];
  if (reduced || automated || !("IntersectionObserver" in globalThis) || blocks.length === 0) return;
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

function mastheadShadow() {
  const head = document.querySelector(".masthead");
  if (!head) return;
  const update = () => head.classList.toggle("is-scrolled", scrollY > 8);
  addEventListener("scroll", update, { passive: true });
  update();
}

function calmGround() {
  if (!reduced) return;
  for (const svg of document.querySelectorAll(".hero-art svg")) svg.pauseAnimations?.();
}

revealOnScroll();
mastheadShadow();
calmGround();
