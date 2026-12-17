// [横向像素数, 像元尺寸 (μm), 镜头焦距 (mm)]
const presets = [[2048, 7, 12], [4096, 7, 25], [2448, 3.45, 6]];
const minDistance = 120, maxDistance = 440, defaultDistance = 184;
let serial = 0;

function estimate([pixels, pitch, focal], distance) {
  const resolution = distance * pitch / (1000 * focal);
  return { resolution, field: pixels * resolution };
}

export function initOptics(root) {
  if (!root || root.querySelector('.va-optics')) return;
  const key = `va-optics-${++serial}`;
  const rows = presets.map(([pixels, pitch, focal], i) => `
    <label class="vo-row">
      <input type="radio" name="${key}-preset" value="${i}" ${i === 0 ? 'checked' : ''}
        aria-label="横向 ${pixels} 像素，像元 ${pitch} 微米，焦距 ${focal} 毫米">
      <span>${pixels}</span><span>${pitch}</span><span>${focal}</span>
    </label>`).join('');
  root.innerHTML = `
    <section class="va-optics" aria-labelledby="${key}-title">
      <div class="vo-intro">
        <div>
          <div class="vo-kicker" aria-hidden="true">OPTICS LAB</div>
          <h3 id="${key}-title">横向视野速算</h3>
          <p>结果为估算值，以现场标定为准。</p>
        </div>
        <svg viewBox="0 0 240 168" class="vo-drawing" fill="none" stroke="currentColor" aria-hidden="true">
          <defs>
            <pattern id="${key}-hatch" patternUnits="userSpaceOnUse" width="5" height="5">
              <path d="M-1 1l2-2M0 5l5-5M4 6l2-2" stroke-width=".7"/>
            </pattern>
          </defs>
          <path class="vo-axis" stroke="#899581" stroke-dasharray="8 3 2 3"/>
          <g class="vo-body" stroke-linejoin="round">
            <path d="M-64 80h12v8h-12zM-61 78v12M-58 78v12M-55 78v12"/>
            <rect x="-52" y="62" width="31" height="44" rx="2" stroke-width="1.4"/>
            <path d="M-48 68h9m-9 4h9m-9 4h9m-9 24h9m-9-4h9m-9-4h9M-36 62v44M-25 64v40"/>
            <path d="M-21 73h8v22h-8zM-16 73v22M-13 69h13v30h-13zM-10 69v30M-7 69v30M-4 69v30"/>
            <path d="M-31 71v26" stroke-width="2.5" stroke="#48642b"/>
          </g>
          <path class="vo-rays" fill="#d7ff53" fill-opacity=".56" stroke="#537329" stroke-width="1.4"/>
          <path class="vo-distance"/>
          <text class="vo-wd" x="124" y="9" font-size="11" stroke="none" fill="currentColor" text-anchor="middle">WD</text>
          <g class="vo-target">
            <rect x="0" y="6" width="7" height="156" fill="url(#${key}-hatch)" stroke="none"/>
            <path d="M0 6v156" stroke-width="1.4"/>
            <path class="vo-measure"/>
            <text x="34" y="88" fill="currentColor" stroke="none">FOV</text>
          </g>
        </svg>
      </div>
      <fieldset class="vo-presets">
        <legend>选择相机与镜头组合</legend>
        <div class="vo-row vo-head" aria-hidden="true">
          <span></span><span>横向像素<small>px</small></span><span>像元尺寸<small>μm</small></span><span>焦距<small>mm</small></span>
        </div>
        ${rows}
      </fieldset>
      <div class="vo-panel">
        <output class="vo-readout" for="${key}-range" aria-live="polite" aria-atomic="true">
          <span>横向视野<strong class="vo-field"></strong><small>mm</small></span>
          <span>横向精度<strong class="vo-resolution"></strong><small>mm/px</small></span>
        </output>
        <label class="vo-label" for="${key}-range">工作距离<span><b class="vo-value"></b> mm</span></label>
        <div class="vo-slider">
          <button type="button" class="vo-dec" aria-label="工作距离减小 1 毫米">−</button>
          <input id="${key}-range" type="range" min="${minDistance}" max="${maxDistance}" value="${defaultDistance}" step="1" aria-label="工作距离">
          <button type="button" class="vo-inc" aria-label="工作距离增大 1 毫米">+</button>
        </div>
        <div class="vo-scale" aria-hidden="true"><span>${minDistance}</span><span>${maxDistance} mm</span></div>
      </div>
    </section>`;

  const find = selector => root.querySelector(selector);
  const range = find('input[type="range"]');
  const decrease = find('.vo-dec'), increase = find('.vo-inc');
  const fieldText = find('.vo-field'), resolutionText = find('.vo-resolution');
  const distanceText = find('.vo-value');
  const camera = find('.vo-body'), target = find('.vo-target'), axis = find('.vo-axis');
  const rays = find('.vo-rays'), wd = find('.vo-distance'), fov = find('.vo-measure');

  function render() {
    const distance = range.valueAsNumber;
    const preset = presets[Number(find('input[type="radio"]:checked').value)];
    const { resolution, field } = estimate(preset, distance);
    fieldText.textContent = field.toFixed(2);
    resolutionText.textContent = resolution.toFixed(4);
    distanceText.textContent = distance;
    range.setAttribute('aria-valuetext', `${distance} 毫米`);
    decrease.disabled = distance <= minDistance;
    increase.disabled = distance >= maxDistance;
    const progress = (distance - minDistance) / (maxDistance - minDistance);
    range.style.setProperty('--vo-fill', `${100 * progress}%`);

    // Keep the same scale on both axes of the optical sketch.
    const scale = 0.235;
    const left = 124 - distance * scale / 2, right = 124 + distance * scale / 2;
    const top = 84 - field * scale / 2, bottom = 84 + field * scale / 2;
    camera.setAttribute('transform', `translate(${left} 0)`);
    target.setAttribute('transform', `translate(${right} 0)`);
    axis.setAttribute('d', `M2 84H${right + 28}`);
    rays.setAttribute('d', `M${left} 84 L${right} ${top} V${bottom} Z`);
    wd.setAttribute('d', `M${left} 64V10m-3 7 6-6m-3 3H${right}m-3 3 6-6`);
    fov.setAttribute('d', `M0 ${top}h29M0 ${bottom}h29M22 ${top}V${bottom}m-3-6 3 6 3-6M19 ${top+6}l3-6 3 6`);
  }
  find('.vo-presets').addEventListener('change', render);
  range.addEventListener('input', render);
  decrease.addEventListener('click', () => { range.stepDown(); render(); });
  increase.addEventListener('click', () => { range.stepUp(); render(); });
  render();
}
