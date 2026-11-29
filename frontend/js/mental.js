/* Focus and relaxation card on the dashboard.
 *
 * Shows attention and relaxation from the Emotions library (through the backend), the
 * calibration control, each brain band's share of the power, and a 60-second chart of
 * the band shares. The page reads the store and calls hardware.js for calibration.
 * It owns no timers; the chart redraws when a new estimate arrives.
 */
(function (BCI) {
  'use strict';

  const { $, $$, setText, toast } = BCI.ui;
  const store = BCI.store;

  // Band colours live in styles.css (--band-*), so each theme can keep them readable
  const BANDS = [
    { key: 'delta', label: 'Delta', colorVar: '--band-delta', meaning: 'slow drift, movement' },
    { key: 'theta', label: 'Theta', colorVar: '--band-theta', meaning: 'drowsy, daydreaming' },
    { key: 'alpha', label: 'Alpha', colorVar: '--band-alpha', meaning: 'relaxed, eyes closed' },
    { key: 'beta', label: 'Beta', colorVar: '--band-beta', meaning: 'alert, focused thinking' },
    { key: 'gamma', label: 'Gamma', colorVar: '--band-gamma', meaning: 'often muscle tension' },
  ];
  const TREND_MS = 60 * 1000;

  let refs = {};
  let trend = [];          // { t, bands } for the last 60 seconds
  let lastSeq = 0;
  let ctx = null;
  let canvasWidth = 0;

  const percentText = (value) => (value === null || value === undefined ? '—' : `${Math.round(value)}%`);
  const barWidth = (value) => `${Math.max(0, Math.min(100, value || 0))}%`;

  // Reads a colour token from the current theme
  function themeColor(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function renderPill(text, tone) {
    refs.pill.textContent = text;
    refs.pill.className = `pill pill--${tone}`;
  }

  function render(state) {
    const { device, mental } = state;
    const streaming = device.status === 'connected' && device.mode === 'signal';

    // keep the last 60 seconds of band shares, one point per new estimate
    // the chart holds values from a finished calibration only, and starts again with each new calibration
    if (!mental.calibrated) trend = [];
    if (mental.seq !== lastSeq) {
      lastSeq = mental.seq;
      if (mental.calibrated && mental.bands && mental.at) {
        trend.push({ t: mental.at, bands: mental.bands });
        const cutoff = mental.at - TREND_MS;
        trend = trend.filter((point) => point.t >= cutoff);
      }
    }

    if (!streaming) {
      renderPill('Off', 'off');
      refs.attention.textContent = '—';
      refs.relaxation.textContent = '—';
      refs.attentionFill.style.width = '0%';
      refs.relaxationFill.style.width = '0%';
      setText(refs.note, 'Start the signal (Continue to dashboard) to see attention and relaxation.');
      refs.calibrate.disabled = true;
      refs.calibrate.textContent = 'Calibrate';
      refs.cancel.hidden = true;
      drawBandRows(null);
      drawTrend();
      return;
    }

    // The library counts calibration progress only over clean signal, so it pauses while an artifact is on
    const percent = mental.calibrationPercent || 0;
    const calibrating = !mental.calibrated && mental.calibrationRequested;
    const paused = calibrating && mental.artifact;

    // nothing from the Emotions library is shown until the calibration is done
    const attention = mental.calibrated ? mental.attentionRel : null;
    const relaxation = mental.calibrated ? mental.relaxationRel : null;
    refs.attention.textContent = percentText(attention);
    refs.relaxation.textContent = percentText(relaxation);
    refs.attentionFill.style.width = barWidth(attention);
    refs.relaxationFill.style.width = barWidth(relaxation);

    if (paused) renderPill(`Paused at ${Math.round(percent)}%`, 'warn');
    else if (calibrating) renderPill(`Calibrating ${Math.round(percent)}%`, 'info');
    else if (mental.calibrated && mental.artifact) renderPill('Artifact: values held', 'warn');
    else if (mental.calibrated) renderPill('Calibrated', 'ok');
    else renderPill('Not calibrated', 'warn');

    let note;
    if (paused) {
      note = 'Calibration is paused by an artifact. Keep still with your eyes open, and avoid blinking or jaw movement, until it moves on.';
    } else if (calibrating) {
      note = 'Calibrating. Sit still with your eyes open and think of nothing. Progress counts only clean signal, so it can pause.';
    } else if (mental.calibrated) {
      note = 'Relative to your calibration baseline.';
    } else {
      note = 'Calibrate to see attention, relaxation and band shares. They appear once calibration is done.';
    }
    if (mental.calibrated && mental.artifact) note += ' An artifact is on, so the readings hold their last valid values.';
    setText(refs.note, note);

    refs.calibrate.disabled = calibrating;
    refs.calibrate.textContent = calibrating ? 'Calibrating…' : mental.calibrated ? 'Recalibrate' : 'Calibrate';
    refs.cancel.hidden = !calibrating;

    drawBandRows(mental.calibrated ? mental.bands : null);
    drawTrend();
  }

  // one row per band: name, bar, share
  function drawBandRows(bands) {
    BANDS.forEach((band) => {
      const row = refs.bandRows[band.key];
      const value = bands ? bands[band.key] : null;
      row.fill.style.width = barWidth(value);
      row.value.textContent = percentText(value);
    });
  }

  // a line per band over the last 60 seconds, 0-100%
  function drawTrend() {
    const canvas = refs.canvas;
    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    if (width !== canvasWidth) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvasWidth = width;
    }
    ctx = ctx || canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const pad = { left: 36, right: 8, top: 8, bottom: 20 };
    const x0 = pad.left;
    const x1 = width - pad.right;
    const y0 = pad.top;
    const y1 = height - pad.bottom;

    // gridlines at 0, 25, 50, 75, 100%
    ctx.strokeStyle = themeColor('--grid');
    ctx.fillStyle = themeColor('--text-muted');
    ctx.font = '11px sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    [0, 25, 50, 75, 100].forEach((p) => {
      const y = y1 - (p / 100) * (y1 - y0);
      ctx.beginPath();
      ctx.moveTo(x0, y);
      ctx.lineTo(x1, y);
      ctx.stroke();
      ctx.fillText(`${p}%`, x0 - 6, y);
    });

    if (trend.length < 2) {
      ctx.textAlign = 'center';
      ctx.fillText('The chart fills in once the signal is streaming.', (x0 + x1) / 2, (y0 + y1) / 2);
      return;
    }

    const now = trend[trend.length - 1].t;
    const xFor = (t) => x0 + ((t - (now - TREND_MS)) / TREND_MS) * (x1 - x0);
    const yFor = (v) => y1 - (Math.max(0, Math.min(100, v)) / 100) * (y1 - y0);

    ctx.lineWidth = 1.6;
    ctx.lineJoin = 'round';
    BANDS.forEach((band) => {
      ctx.strokeStyle = themeColor(band.colorVar);
      ctx.beginPath();
      trend.forEach((point, i) => {
        const x = xFor(point.t);
        const y = yFor(point.bands[band.key] || 0);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    });
  }

  function init() {
    const root = $('#view-dashboard');
    if (!root) return;
    refs.pill = $('[data-mental-pill]', root);
    refs.attention = $('[data-mental-attention]', root);
    refs.relaxation = $('[data-mental-relaxation]', root);
    refs.attentionFill = $('[data-mental-attention-fill]', root);
    refs.relaxationFill = $('[data-mental-relaxation-fill]', root);
    refs.note = $('[data-mental-note]', root);
    refs.calibrate = $('[data-mental-calibrate]', root);
    refs.cancel = $('[data-mental-cancel]', root);
    refs.canvas = $('[data-band-canvas]', root);

    // one row per band, built here like the other lists on the dashboard
    const list = $('[data-band-list]', root);
    list.innerHTML = BANDS.map((band) => `
      <li class="band-row">
        <span class="band-row__name"><span class="band-swatch" style="background:var(${band.colorVar})"></span> ${band.label}</span>
        <div class="bar"><div class="bar__fill" data-band-fill="${band.key}" style="background:var(${band.colorVar})"></div></div>
        <span class="band-row__value" data-band-value="${band.key}">—</span>
      </li>`).join('');
    refs.bandRows = {};
    BANDS.forEach((band) => {
      refs.bandRows[band.key] = {
        fill: $(`[data-band-fill="${band.key}"]`, list),
        value: $(`[data-band-value="${band.key}"]`, list),
      };
    });

    refs.cancel.addEventListener('click', () => {
      BCI.hardware.cancelFocusCalibration().then((ok) => {
        if (ok) toast('Calibration cancelled.', 'info');
      });
    });

    refs.calibrate.addEventListener('click', () => {
      BCI.hardware.calibrateFocus().then((ok) => {
        if (ok) toast('Calibration started. Sit still with your eyes open and think of nothing.', 'info');
      });
    });

    // the chart is drawn on a canvas, so it needs a redraw to pick up the new theme's colours
    window.addEventListener('themechange', drawTrend);

    store.subscribe(render);
    render(store.state);
  }

  BCI.mental = { init };
})(window.BCI = window.BCI || {});
