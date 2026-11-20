/* Screen 1: EEG Controller Dashboard.
 *
 * Renders from the shared store. Updates are targeted (text, widths, classes)
 * rather than full re-renders, so per-second quality ticks do not restart
 * animations or disturb the user.
 */
(function (BCI) {
  'use strict';

  const { CONFIG, CLASSES } = BCI;
  const { $, $$, esc, pct, timeOfDay, toast } = BCI.ui;
  const store = BCI.store;
  const engine = BCI.engine;

  const LEVEL_CLASSES = ['level-high', 'level-medium', 'level-low'];
  const TAG_LABELS = {
    prediction: 'Prediction',
    executed: 'Command',
    suppressed: 'Suppressed',
    skipped: 'Skipped',
    system: 'System',
    calibration: 'Calibration',
  };

  const refs = {};
  let chart = null;
  let paused = false;
  let lastPredictionSeq = 0;
  let lastLogKey = '';

  const retrigger = (el, className) => {
    el.classList.remove(className);
    void el.offsetWidth; // force reflow so the animation restarts
    el.classList.add(className);
  };

  // Same good/fair/poor cut-offs as the signal quality card, kept in one place.
  const qualityTone = (q) => BCI.signalQuality.levelFor(q);

  function buildLists(root) {
    refs.qualityList = $('[data-quality-list]', root);
    refs.qualityList.innerHTML = CONFIG.channels
      .map((name, i) => `
        <li class="quality__row">
          <span class="quality__name">${esc(name)}</span>
          <div class="bar"><div class="bar__fill" data-q-fill="${i}"></div></div>
          <span class="quality__value" data-q-value="${i}">—</span>
          <span class="quality__label" data-q-label="${i}">—</span>
        </li>`)
      .join('');
    refs.qualityFills = $$('[data-q-fill]', root);
    refs.qualityValues = $$('[data-q-value]', root);
    refs.qualityLabels = $$('[data-q-label]', root);

    refs.probList = $('[data-prob-list]', root);
    refs.probList.innerHTML = CLASSES
      .map((cls) => `
        <li class="prob-row" data-prob-row="${cls.id}">
          <span class="prob-row__name"><span aria-hidden="true">${cls.icon}</span> ${esc(cls.label)}</span>
          <div class="bar"><div class="bar__fill" data-prob-fill="${cls.id}"></div></div>
          <span class="prob-row__value" data-prob-value="${cls.id}">0%</span>
        </li>`)
      .join('');
  }

  function renderDevice(state) {
    const { status, quality } = state.device;
    const connected = status === 'connected';

    const pillText = { disconnected: 'Disconnected', connecting: 'Connecting', connected: 'Connected' }[status];
    const pillTone = { disconnected: 'off', connecting: 'warn', connected: 'ok' }[status];
    refs.devicePill.textContent = pillText;
    refs.devicePill.className = `pill pill--${pillTone}`;

    refs.deviceRing.className = `status-ring is-${status}`;
    refs.deviceTitle.textContent = pillText;
    refs.deviceText.textContent = {
      disconnected: 'Headset not connected. Connect to begin streaming EEG.',
      connecting: 'Pairing with the headset and checking electrode contact…',
      connected: `${CONFIG.channels.length}-channel headset streaming at ${CONFIG.sampleRate} Hz.`,
    }[status];

    const avg = connected ? quality.reduce((a, b) => a + b, 0) / quality.length : null;
    refs.qualityAvg.textContent = avg === null ? '—' : `${Math.round(avg)}%`;
    CONFIG.channels.forEach((_, i) => {
      const q = connected ? quality[i] : 0;
      const tone = qualityTone(q);
      refs.qualityFills[i].style.width = `${q}%`;
      refs.qualityFills[i].className = `bar__fill tone-${tone}`;
      refs.qualityValues[i].textContent = connected ? `${Math.round(q)}%` : '—';
      refs.qualityLabels[i].textContent = connected
  ? tone === 'good'
    ? 'Good'
    : tone === 'fair'
      ? 'Fair'
      : 'Poor'
  : '—';
    });

    const btn = refs.connectBtn;
    btn.disabled = status === 'connecting';
    btn.textContent = { disconnected: 'Connect headset', connecting: 'Connecting…', connected: 'Disconnect' }[status];
    btn.className = `btn btn--block ${connected ? 'btn--ghost-danger' : 'btn--primary'}`;
  }

  function controllerHint(state) {
    const { device, controller, calibration } = state;
    if (device.status === 'connecting') return 'Waiting for the headset to connect…';
    if (device.status !== 'connected') return 'Connect the headset to enable the controller.';
    if (controller.awaitingDiscard) return 'Discard the stopped session to start a new one.';
    if (calibration.status === 'running') return 'Calibration is in progress. The controller can start when it finishes.';
    if (controller.running) return `Predicting every ${CONFIG.predictionIntervalMs / 1000} s. Stop to pause command output.`;
    if (calibration.results) return 'Ready. Calibrated this session.';
    return 'Ready. Calibrating first is recommended for better accuracy.';
  }

  function renderController(state) {
    const { device, controller, calibration } = state;
    const connected = device.status === 'connected';
    const calibrating = calibration.status === 'running';

    const pillText = controller.running ? 'Running' : calibrating ? 'Calibrating' : 'Stopped';
    const pillTone = controller.running ? 'ok' : calibrating ? 'info' : 'off';
    refs.controllerPill.textContent = pillText;
    refs.controllerPill.className = `pill pill--${pillTone}`;

    refs.startBtn.disabled = controller.running || !connected || calibrating || controller.awaitingDiscard;
    refs.stopBtn.disabled = !controller.running;
    refs.discardBtn.hidden = !controller.awaitingDiscard;
    refs.calibrateBtn.textContent = calibrating ? 'Cancel calibration' : 'Calibrate headset';
    refs.calibrateBtn.disabled = !calibrating && (!connected || controller.running);
    refs.controllerHint.textContent = controllerHint(state);

    refs.calibrationBlock.hidden = !calibrating;
    if (calibrating) {
      const total = CLASSES.length;
      const index = calibration.stepIndex;
      const overall = (index + calibration.stepProgress) / total;
      refs.calibrationLabel.textContent = `Calibrating ${CLASSES[index].label} (${index + 1} of ${total})`;
      refs.calibrationFill.style.width = `${Math.round(overall * 100)}%`;
      refs.calibrationPrompt.textContent = CLASSES[index].prompt;
    }
  }

  function renderPrediction(state) {
    const p = state.prediction;
    const { controller, settings, device } = state;
    const threshold = settings.threshold;
    const cls = p ? BCI.classById(p.classId) : null;
    const isNew = p && p.seq !== lastPredictionSeq;

    // Classification card
    refs.classCard.classList.toggle('is-stale', !!p && !controller.running);
    if (cls) {
      refs.classIcon.textContent = cls.icon;
      refs.classLabel.textContent = cls.label;
      refs.classHint.textContent = controller.running ? cls.hint : 'Paused. Start the controller to resume predictions.';
    } else {
      refs.classIcon.textContent = '·';
      refs.classLabel.textContent = 'No prediction';
      refs.classHint.textContent = device.status === 'connected'
        ? 'Start the controller to see predictions.'
        : 'Connect the headset, then start the controller.';
    }
    if (isNew && p.changed) retrigger(refs.classCard, 'is-changed');

    CLASSES.forEach((c) => {
      const prob = p ? p.probabilities[c.id] : 0;
      refs.probFills[c.id].style.width = `${Math.round(prob * 100)}%`;
      refs.probValues[c.id].textContent = pct(prob);
      refs.probRows[c.id].classList.toggle('is-top', !!p && p.classId === c.id);
    });

    // Confidence card
    const level = p ? BCI.confidenceLevel(p.confidence, threshold) : null;
    refs.confCard.classList.remove(...LEVEL_CLASSES);
    refs.confCard.classList.toggle('is-stale', !!p && !controller.running);
    if (level) refs.confCard.classList.add(`level-${level}`);
    refs.confValue.textContent = p ? pct(p.confidence) : '—';
    refs.confFill.style.width = p ? `${Math.round(p.confidence * 100)}%` : '0%';
    refs.thresholdMarker.style.left = `${Math.round(threshold * 100)}%`;
    refs.thresholdText.textContent = pct(threshold);
    refs.confLevel.textContent = {
      high: 'High confidence',
      medium: 'Medium confidence',
      low: 'Low confidence',
    }[level] || 'Waiting';
    refs.confNote.textContent = {
      high: 'Well above threshold. Commands can fire.',
      medium: 'Above threshold. Commands can fire.',
      low: `Too low to trigger a command. Commands only fire at or above ${pct(threshold)}.`,
    }[level] || 'No prediction yet.';

    // Active command card
    const mapping = cls ? settings.mappings[cls.id] : null;
    const command = mapping ? BCI.commandById(mapping.command) : null;
    refs.mapText.textContent = cls
      ? `${cls.label} → ${command.label}${mapping.enabled ? '' : ' (mapping disabled)'}`
      : 'No command mapped yet';
    refs.keycap.textContent = command ? command.icon : '·';

    let outcome = { label: 'Idle', tone: 'off' };
    let reason = 'No command yet. Connect the headset and start the controller.';
    if (p) {
      if (!controller.running) {
        outcome = { label: 'Not executed', tone: 'off' };
        reason = 'Controller stopped. Commands are not executed.';
      } else {
        outcome = {
          executed: { label: 'Executed', tone: 'ok' },
          suppressed: { label: 'Suppressed', tone: 'warn' },
          skipped: { label: 'Not executed', tone: 'off' },
        }[p.outcome];
        reason = p.reason;
      }
    }
    refs.outcome.textContent = outcome.label;
    refs.outcome.className = `pill pill--${outcome.tone}`;
    refs.outcomeReason.textContent = reason;
    if (isNew && p.outcome === 'executed' && controller.running) retrigger(refs.keycap, 'is-pressed');

    if (isNew) lastPredictionSeq = p.seq;
  }

  // Shows the headset's artifact state on the Active command card. Runs after renderPrediction,
  // so while an artifact is on it replaces the mapping text, and when it ends the mapping text comes back.
  function renderArtifact(state) {
    const { artifact } = state;
    if (artifact.active) refs.mapText.textContent = 'Artifact Detected';
    refs.keycap.classList.toggle('is-artifact', !!artifact.active);
    refs.artifactLine.textContent = artifact.at
      ? `Last artifact started at ${timeOfDay(artifact.at)}.`
      : 'No artifact detected yet.';
  }

  function renderChartStatus(state) {
    const connected = state.device.status === 'connected';
    const text = !connected ? 'No signal' : paused ? 'Paused' : 'Live';
    const tone = !connected ? 'off' : paused ? 'warn' : 'ok';
    refs.chartStatus.textContent = text;
    refs.chartStatus.className = `pill pill--${tone}`;
    refs.pauseBtn.textContent = paused ? 'Resume' : 'Pause';
    refs.pauseBtn.setAttribute('aria-pressed', String(paused));
  }

  function renderLog(state) {
    const key = `${state.log.length}:${state.log[0] ? state.log[0].id : 0}`;
    if (key === lastLogKey) return;
    lastLogKey = key;

    refs.logList.innerHTML = state.log.length
      ? state.log
          .map((entry) => `
            <li class="log__item log__item--${entry.type}">
              <time datetime="${new Date(entry.at).toISOString()}">${timeOfDay(entry.at)}</time>
              <span class="log__tag">${esc(TAG_LABELS[entry.type] || entry.type)}</span>
              <span class="log__text">${esc(entry.message)}</span>
            </li>`)
          .join('')
      : '<li class="log__empty">No activity yet. Connect the headset to begin.</li>';
  }

  // ---------- Setup progress added for guided workflow ----------
  function renderSetup(state) {
    const connected = state.device.status === 'connected';

    const signalReady =
      connected && state.device.quality.every((q) => q >= 60);

    const calibrated = state.calibration.status === 'complete';
    const running = state.controller.running;

    refs.setupConnect.textContent =
      `${connected ? '✓' : '○'} Connect headset`;

    refs.setupSignal.textContent =
      `${signalReady ? '✓' : '○'} Signal ready`;

    refs.setupCalibrate.textContent =
      `${calibrated ? '✓' : '○'} Calibrate headset`;

    refs.setupStart.textContent =
      `${running ? '✓' : '○'} Start controller`;

    refs.setupConnect.classList.toggle('is-complete', connected);
    refs.setupSignal.classList.toggle('is-complete', signalReady);
    refs.setupCalibrate.classList.toggle('is-complete', calibrated);
    refs.setupStart.classList.toggle('is-complete', running);

    // Highlight the next setup step
    refs.setupConnect.classList.toggle('is-current', !connected);
    refs.setupSignal.classList.toggle('is-current', connected && !signalReady);
    refs.setupCalibrate.classList.toggle('is-current', signalReady && !calibrated);
    refs.setupStart.classList.toggle('is-current',connected && signalReady && calibrated && !running);

    // Update Ready / Not ready status
    const ready = connected && signalReady && calibrated;

    refs.setupStatus.textContent = ready ? 'Ready' : 'Not ready';
    refs.setupStatus.className = `pill pill--${ready ? 'ok' : 'off'}`;
  }
// ---------- End setup progress ----------

  function render(state) {
    renderSetup(state);
    renderDevice(state);
    renderController(state);
    renderPrediction(state);
    renderArtifact(state);
    renderChartStatus(state);
    renderLog(state);
  }

  function onClick(event) {
    const button = event.target.closest('[data-action]');
    if (!button || button.disabled) return;

    switch (button.dataset.action) {
      case 'toggle-connection':
        if (store.state.device.status === 'connected') engine.disconnect();
        else engine.connect();
        break;
      case 'start':
        engine.start();
        break;
      case 'stop':
        engine.stop();
        break;
      case 'discard':
        engine.discard();
        break;
      case 'calibrate':
        if (store.state.calibration.status === 'running') engine.cancelCalibration();
        else engine.calibrate();
        break;
      case 'toggle-pause':
        paused = !paused;
        chart.setPaused(paused);
        renderChartStatus(store.state);
        break;
      case 'clear-log':
        store.clearLog();
        break;
      case 'open-calibration':
        location.hash = '#/calibration';
        break;
      default:
        break;
    }
  }

  function init() {
    const root = $('#view-dashboard');
    if (!root) return;

    // ---------- Setup progress added for guided workflow ----------
    refs.setupStatus = $('[data-setup-status]', root);
    refs.setupConnect = $('[data-setup-connect]', root);
    refs.setupSignal = $('[data-setup-signal]', root);
    refs.setupCalibrate = $('[data-setup-calibrate]', root);
    refs.setupStart = $('[data-setup-start]', root);
    // ---------- End setup progress ----------

    refs.devicePill = $('[data-device-pill]', root);
    refs.deviceRing = $('[data-device-ring]', root);
    refs.deviceTitle = $('[data-device-title]', root);
    refs.deviceText = $('[data-device-text]', root);
    refs.qualityAvg = $('[data-quality-avg]', root);
    refs.connectBtn = $('[data-connect-btn]', root);
    buildLists(root);

    refs.classCard = $('[data-class-card]', root);
    refs.classIcon = $('[data-class-icon]', root);
    refs.classLabel = $('[data-class-label]', root);
    refs.classHint = $('[data-class-hint]', root);
    refs.probRows = Object.fromEntries(CLASSES.map((c) => [c.id, $(`[data-prob-row="${c.id}"]`, root)]));
    refs.probFills = Object.fromEntries(CLASSES.map((c) => [c.id, $(`[data-prob-fill="${c.id}"]`, root)]));
    refs.probValues = Object.fromEntries(CLASSES.map((c) => [c.id, $(`[data-prob-value="${c.id}"]`, root)]));

    refs.confCard = $('[data-conf-card]', root);
    refs.confValue = $('[data-confidence]', root);
    refs.confLevel = $('[data-confidence-level]', root);
    refs.confFill = $('[data-conf-fill]', root);
    refs.thresholdMarker = $('[data-threshold-marker]', root);
    refs.thresholdText = $('[data-threshold-text]', root);
    refs.confNote = $('[data-confidence-note]', root);

    refs.chartStatus = $('[data-chart-status]', root);
    refs.pauseBtn = $('[data-action="toggle-pause"]', root);

    // EEG channel visibility controls
    refs.channelToggles = $$('[data-channel-toggle]', root);

    refs.controllerPill = $('[data-controller-pill]', root);
    refs.startBtn = $('[data-action="start"]', root);
    refs.stopBtn = $('[data-action="stop"]', root);
    refs.discardBtn = $('[data-action="discard"]', root);
    refs.calibrateBtn = $('[data-action="calibrate"]', root);
    refs.controllerHint = $('[data-controller-hint]', root);
    refs.calibrationBlock = $('[data-calibration-block]', root);
    refs.calibrationLabel = $('[data-calibration-label]', root);
    refs.calibrationFill = $('[data-calibration-fill]', root);
    refs.calibrationPrompt = $('[data-calibration-prompt]', root);

    refs.mapText = $('[data-map-text]', root);
    refs.keycap = $('[data-keycap]', root);
    refs.outcome = $('[data-outcome]', root);
    refs.outcomeReason = $('[data-outcome-reason]', root);
    refs.artifactLine = $('[data-artifact-line]', root);

    refs.logList = $('[data-log]', root);

    chart = BCI.createEEGChart($('[data-eeg-canvas]', root));

    // Connect channel checkboxes to the EEG chart
    refs.channelToggles.forEach((toggle) => {
      toggle.addEventListener('change', () => {
        const index = Number(toggle.dataset.channelToggle);
        chart.setChannelVisible(index, toggle.checked);
      });
    });

    root.addEventListener('click', onClick);
    store.subscribe(render);
    render(store.state);
  }

  BCI.dashboard = {
    init,
    setActive(active) {
      if (chart) chart.setActive(active);
    },
  };
})(window.BCI = window.BCI || {});
