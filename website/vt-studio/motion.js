// VA Toolkit • optical opening, chapter entrances and mode changes.
// Independent of the WebGL renderer: nothing here gates UI readiness.
const sessionKey = "va-toolkit:aperture:v1";
let initialized = false;

function marks(count, radius, length) {
  // One path per weight keeps the rotating scales cheap to paint.
  let path = "";
  for (let i = 0; i < count; ++i) {
    const a = Math.PI * 2 * i / count;
    const x = Math.cos(a), y = Math.sin(a);
    const point = r => (x*r).toFixed(2) + " " + (y*r).toFixed(2);
    path += "M" + point(radius) + "L" + point(radius + length);
  }
  return path;
}

function aperture() {
  const repeat = (n, shape) => Array.from({length: n}, (_, i) =>
    '<g transform="rotate(' + (360 * i / n) + ')">' + shape + '</g>').join("");
  return `
    <div class="vmx-cover" aria-hidden="true">
      <div class="vmx-instrument">
        <svg class="vmx-dial" viewBox="-280 -280 560 560" fill="none" focusable="false">
          <defs>
            <linearGradient id="vmx-rim" x1="0" y1="0" x2=".3" y2="1">
              <stop stop-color="#52585b"/><stop offset=".28" stop-color="#13161a"/>
              <stop offset=".7" stop-color="#07090a"/><stop offset="1" stop-color="#34373a"/>
            </linearGradient>
            <linearGradient id="vmx-blade" gradientUnits="userSpaceOnUse" x1="99" y1="-15" x2="120" y2="114">
              <stop stop-color="#3d4144"/><stop offset=".1" stop-color="#25292b"/>
              <stop offset=".8" stop-color="#111315"/><stop offset="1" stop-color="#090a0b"/>
            </linearGradient>
            <radialGradient id="vmx-glass">
              <stop offset=".25" stop-color="#080a0b"/><stop offset=".62" stop-color="#080a0b" stop-opacity=".82"/>
              <stop offset=".86" stop-color="#101215" stop-opacity=".16"/><stop offset="1" stop-color="#050607" stop-opacity=".8"/>
            </radialGradient>
          </defs>
          <circle r="222" fill="url(#vmx-rim)" stroke="#060708" stroke-width="2"/>
          <circle r="219.5" fill="#101214" stroke="#181b1e"/>
          <circle r="212" stroke="#34363a" stroke-width=".7"/>
          <circle r="195" stroke="#000" stroke-width="4"/>
          <circle r="191" stroke="url(#vmx-rim)" stroke-width="6"/>
          <g class="vmx-rotor">
            ${repeat(8, '<path d="M0 0 Q94 -25 186 0 A186 186 0 0 1 131.52 131.52 Q84.146 48.79 0 0Z" fill="url(#vmx-blade)" stroke="#07080b" stroke-width="1.2"/>')}
          </g>
          <circle r="187" fill="url(#vmx-glass)"/>
          <g class="vmx-scale">
            <path d="${marks(160, 201, 4)}" stroke="#676b6b" stroke-width=".8"/>
            <path d="${marks(32, 199, 10)}" stroke="#c0c3bf" stroke-width="1.1"/>
            <path d="${marks(4, 198, 13)}" stroke="#d7ff53" stroke-width="2"/>
          </g>
          <g class="vmx-index">
            <path d="${marks(64, 232, 3)}" stroke="#686a6a" stroke-width=".65"/>
            <path d="${marks(8, 230, 11)}" stroke="#888c89" stroke-width="1"/>
            <circle r="247" stroke="#f0eee7" stroke-opacity=".22" stroke-width=".6"/>
            ${repeat(4, '<path d="M-4 -258H4L0 -251Z" fill="#d7ff53"/>')}
          </g>
          <g class="vmx-brackets" stroke="#d7ff53" stroke-width="1.6">
            <path d="M-112 -33V-47H-98 M98 -47H112V-33 M112 33V47H98 M-98 47H-112V33"/>
          </g>
          <path d="M-6 -119H6M0 -125V-113 M-6 119H6M0 125V113" stroke="#f0eee7" stroke-opacity=".6"/>
        </svg>
        <div class="vmx-brand">
          <span class="vmx-word"><b>VA</b> Toolkit</span>
          <span class="vmx-sub">VISION &amp; AUTOMATION</span>
        </div>
      </div>
    </div>
    <button class="vmx-skip" type="button" aria-label="跳过开场动画">
      跳过
      <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
        <path d="M3 3L13 13M3 13L13 3"/>
      </svg>
    </button>`;
}

function intro(motion) {
  const layer = document.querySelector(".boot-overlay") || document.createElement("div");
  layer.classList.add("boot-overlay", "vmx-intro");
  layer.hidden = true;
  if (!layer.isConnected) document.body.append(layer);
  let timer, source;
  const close = () => {
    if (layer.hidden) return;
    clearTimeout(timer);
    const restore = layer.contains(document.activeElement);
    layer.hidden = true;
    if (restore && source?.isConnected) source.focus({preventScroll: true});
    source = null;
  };
  const play = (button = null) => {
    if (!layer.hidden || (!button && motion.matches)) return;
    // A missing stylesheet must never leave an unstyled overlay in the page.
    if (!getComputedStyle(layer).getPropertyValue("--vmx-ready")) return;
    if (!layer.querySelector(".vmx-cover")) layer.innerHTML = aperture();
    source = button;
    timer = setTimeout(close, motion.matches ? 1100 : 1850);
    layer.hidden = false;
    if (button) layer.querySelector(".vmx-skip")?.focus({preventScroll: true});
  };
  layer.addEventListener("click", close);
  layer.addEventListener("animationend", event => {
    if (event.target === layer && event.animationName === "vmx-lifetime") close();
  });
  for (const type of ["wheel", "scroll", "touchmove", "pagehide"]) {
    window.addEventListener(type, close, { passive: true });
  }
  window.addEventListener("keydown", event => {
    if (layer.hidden) return;
    if (layer.contains(event.target) && ["Escape", "Enter", " "].includes(event.key)) {
      event.preventDefault();
    }
    close();
  }, true);
  document.addEventListener("visibilitychange", () => { if (document.hidden) close(); });
  motion.addEventListener?.("change", close);
  document.querySelectorAll("[data-replay-intro]").forEach(button => {
    button.addEventListener("click", event => {
      event.preventDefault();
      play(button);
    });
  });
  if (location.hash || window.scrollY > 8 || document.hidden || motion.matches) return;
  try {
    if (sessionStorage.getItem(sessionKey)) return;
    sessionStorage.setItem(sessionKey, "1");
  } catch { /* Storage may be unavailable on a local preview. */ }
  play();
}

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
  intro(motion);
}
