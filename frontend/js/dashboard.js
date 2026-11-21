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

  // What each channel label from the bridge means (channel_quality in data-collection/eeg_app_bridge.py).
  // tone is the bar colour class.
  const CHANNEL_LABEL = {
    good: { text: 'Good', tone: 'good' },
    noisy: { text: 'Noisy', tone: 'fair' },
    flat: { text: 'Flat', tone: 'poor' },
  };

  function buildLists(root) {
    refs.qualityList = $('[data-quality-list]', root);
    refs.qualityList.innerHTML = CONFIG.channels
      .map((name, i) => `
        <li class="quality__row">
          <span class="quality__name">${esc(name)}</span>
          <div class="bar"><div class="bar__fill" data-q-fill="${i}"></div></div>
          <span class="quality__label" data-q-label="${i}">—</span>
        </li>`)
      .join('');
    refs.qualityFills = $$('[data-q-fill]', root);
    refs.qualityLabels = $$('[data-q-label]', root);

  }

  function renderDevice(state) {
    const { status, qualityLabels } = state.device;
    const connected = status === 'connected';

    const pillText = { disconnected: 'Disconnected', connecting: 'Connecting', connected: 'Connected' }[status];
    const pillTone = { disconnected: 'off', connecting: 'warn', connected: 'ok' }[status];
    refs.devicePill.textContent = pillText;
    refs.devicePill.className = `pill pill--${pillTone}`;

    refs.deviceRing.className = `status-ring is-${status}`;
    refs.deviceTitle.textContent = pillText;
    refs.deviceText.textContent = {
      disconnected: 'Headset not connected. Start the EEG app to connect it.',
      connecting: 'Pairing with the headset and checking electrode contact…',
      connected: `${CONFIG.channels.length}-channel headset streaming at ${CONFIG.sampleRate} Hz.`,
    }[status];

    const battery = state.device.battery;
    refs.batteryLine.textContent = connected && typeof battery === 'number' ? `Battery ${battery}%` : 'Battery not reported';

    CONFIG.channels.forEach((_, i) => {
      const label = connected ? qualityLabels[i] : null;
      const shown = CHANNEL_LABEL[label] || { text: '—', tone: 'none' };
      refs.qualityFills[i].style.width = label ? '100%' : '0%';
      refs.qualityFills[i].className = `bar__fill tone-${shown.tone}`;
      refs.qualityLabels[i].textContent = shown.text;
    });

  }

  function controllerHint(state) {
    const { device, controller } = state;
    if (device.status === 'connecting') return 'Waiting for the headset to connect…';
    if (device.status !== 'connected') return 'Connect the headset to enable the controller.';
    if (controller.awaitingDiscard) return 'Discard the stopped session to start a new one.';
    if (controller.running) return 'Controller running. Stop it to end the session.';
    return 'Ready to start.';
  }

  function renderController(state) {
    const { device, controller } = state;
    const connected = device.status === 'connected';

    const pillText = controller.running ? 'Running' : 'Stopped';
    const pillTone = controller.running ? 'ok' : 'off';
    refs.controllerPill.textContent = pillText;
    refs.controllerPill.className = `pill pill--${pillTone}`;

    refs.startBtn.disabled = controller.running || !connected || controller.awaitingDiscard;
    refs.stopBtn.disabled = !controller.running;
    refs.discardBtn.hidden = !controller.awaitingDiscard;
    refs.controllerHint.textContent = controllerHint(state);
  }

  function renderPrediction(state) {
    const p = state.prediction;
    const { controller, settings } = state;
    const cls = p ? BCI.classById(p.classId) : null;
    const isNew = p && p.seq !== lastPredictionSeq;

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

  function render(state) {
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
      case 'start':
        engine.start();
        break;
      case 'stop':
        engine.stop();
        break;
      case 'discard':
        engine.discard();
        break;
      case 'toggle-pause':
        paused = !paused;
        chart.setPaused(paused);
        renderChartStatus(store.state);
        break;
      case 'clear-log':
        store.clearLog();
        break;
      default:
        break;
    }
  }

  function init() {
    const root = $('#view-dashboard');
    if (!root) return;

    refs.devicePill = $('[data-device-pill]', root);
    refs.deviceRing = $('[data-device-ring]', root);
    refs.deviceTitle = $('[data-device-title]', root);
    refs.deviceText = $('[data-device-text]', root);
    buildLists(root);

    refs.chartStatus = $('[data-chart-status]', root);
    refs.pauseBtn = $('[data-action="toggle-pause"]', root);

    // EEG channel visibility controls
    refs.channelToggles = $$('[data-channel-toggle]', root);

    refs.controllerPill = $('[data-controller-pill]', root);
    refs.startBtn = $('[data-action="start"]', root);
    refs.stopBtn = $('[data-action="stop"]', root);
    refs.discardBtn = $('[data-action="discard"]', root);
    refs.controllerHint = $('[data-controller-hint]', root);
    refs.batteryLine = $('[data-battery-line]', root);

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
