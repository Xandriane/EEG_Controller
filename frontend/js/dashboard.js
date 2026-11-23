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
    renderPrediction(state);
    renderArtifact(state);
    renderChartStatus(state);
    renderLog(state);
  }

  function onClick(event) {
    const button = event.target.closest('[data-action]');
    if (!button || button.disabled) return;

    switch (button.dataset.action) {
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


    refs.chartStatus = $('[data-chart-status]', root);
    refs.pauseBtn = $('[data-action="toggle-pause"]', root);

    // EEG channel visibility controls
    refs.channelToggles = $$('[data-channel-toggle]', root);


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
