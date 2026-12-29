let initialized = false;

function chapters(motion) {
  if (motion.matches || !("IntersectionObserver" in window)) return;
  const scrub = window.CSS?.supports("animation-timeline: view()") &&
    window.CSS.supports("animation-range: entry 0% cover 18%");
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      observer.unobserve(entry.target);
      if (motion.matches) continue;
      entry.target.classList.add("vmx-arrive");
      const element = entry.target;
      const settled = event => {
        if (event.target !== element || event.animationName !== "vmx-arrive") return;
        element.classList.remove("vmx-arrive");
        element.removeEventListener("animationend", settled);
      };
      element.addEventListener("animationend", settled);
    }
  });
  for (const el of document.querySelectorAll("[data-reveal]")) {
    const rect = el.getBoundingClientRect();
    if (rect.top <= window.innerHeight) continue;
    // Fixed-time entrances near the document end avoid a half-faded footer
    // when there isn't enough remaining scroll distance to finish a timeline.
    const remaining = document.documentElement.scrollHeight - (window.scrollY + rect.top);
    if (scrub && remaining > (window.innerHeight + rect.height) * .2) {
      el.classList.add("vmx-chapter");
    } else {
      observer.observe(el);
    }
  }
}

function sceneChanges(motion) {
  let previous = document.querySelector(".stage")?.dataset?.mode;
  let active, expiry;
  window.addEventListener("va:mode", event => {
    const mode = event.detail?.mode;
    if (mode == null || mode === previous) return;
    previous = mode;
    const stage = document.querySelector(".stage");
    if (!stage || motion.matches || document.hidden ||
        document.querySelector('#pause-rig[aria-pressed="true"]')) return;
    if (getComputedStyle(stage).position === "static") stage.classList.add("vmx-anchor");
    clearTimeout(expiry);
    active?.remove();
    const pass = document.createElement("div");
    pass.className = "vmx-pass";
    pass.setAttribute("aria-hidden", "true");
    stage.append(pass);
    active = pass;
    expiry = setTimeout(() => pass.remove(), 740);
  });
}

export function initMotion() {
  if (initialized) return;
  if (!document.body) {
    document.addEventListener("DOMContentLoaded", initMotion, {once: true});
    return;
  }
  initialized = true;
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  sceneChanges(motion);
  chapters(motion);
}
