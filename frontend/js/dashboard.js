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
  let lastLogKey = '';

  function renderChartStatus(state) {
    const connected = state.device.status === 'connected';
    const text = !connected ? 'No signal' : paused ? 'Paused' : 'Live';
    const tone = !connected ? 'off' : paused ? 'warn' : 'ok';
    refs.chartStatus.textContent = text;
    refs.chartStatus.className = `pill pill--${tone}`;
    // the label says what a press will do, so there's no aria-pressed (it would read "Resume, pressed")
    refs.pauseBtn.textContent = paused ? 'Resume' : 'Pause';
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
