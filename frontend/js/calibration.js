/* Screen 3 (optional): Calibration workflow.
 *
 * Walks through each class with a prompt and a timer. Calibration is simulated,
 * so the results are illustrative and are labelled as such in the UI.
 */
(function (BCI) {
  'use strict';

  const { CONFIG, CLASSES } = BCI;
  const { $, esc, pct } = BCI.ui;
  const store = BCI.store;
  const engine = BCI.engine;

  const refs = {};
  let lastResultsKey = null;

  function buildSteps() {
    refs.steps.innerHTML = CLASSES.map((cls, i) => `
      <li class="step" data-step="${i}">
        <span class="step__index" aria-hidden="true">${i + 1}</span>
        <span class="step__name">${esc(cls.icon)} ${esc(cls.label)}</span>
        <span class="step__state" data-step-state="${i}">Pending</span>
      </li>`).join('');
  }

  function renderSteps(state) {
    const { status, stepIndex } = state.calibration;
    CLASSES.forEach((_, i) => {
      let mode = 'pending';
      if (status === 'complete') mode = 'done';
      else if (status === 'running' && i < stepIndex) mode = 'done';
      else if (status === 'running' && i === stepIndex) mode = 'active';

      const li = refs.steps.querySelector(`[data-step="${i}"]`);
      li.className = `step is-${mode}`;
      refs.steps.querySelector(`[data-step-state="${i}"]`).textContent = {
        pending: 'Pending',
        active: 'In progress',
        done: 'Done',
      }[mode];
    });
  }

  function renderResults(state) {
    const { results } = state.calibration;
    refs.results.hidden = !results;
    if (!results) {
      lastResultsKey = null;
      return;
    }

    const key = String(results.completedAt);
    if (key === lastResultsKey) return;
    lastResultsKey = key;

    refs.resultsBody.innerHTML = CLASSES.map((cls) => {
      const acc = results.accuracy[cls.id];
      return `
        <tr>
          <th scope="row">${esc(cls.icon)} ${esc(cls.label)}</th>
          <td>
            <div class="bar"><div class="bar__fill tone-${acc >= 0.85 ? 'good' : acc >= 0.7 ? 'fair' : 'poor'}" style="width:${Math.round(acc * 100)}%"></div></div>
          </td>
          <td class="num">${pct(acc)}</td>
        </tr>`;
    }).join('');
    refs.resultsMean.textContent = pct(results.mean);
  }

  function render(state) {
    const { device, controller, calibration } = state;
    const connected = device.status === 'connected';
    const calibrating = calibration.status === 'running';
    const complete = calibration.status === 'complete';

    refs.deviceText.textContent = {
      disconnected: 'Headset not connected. Connect it from the dashboard before calibrating.',
      connecting: 'Connecting to the headset…',
      connected: controller.running
        ? 'Stop the controller before calibrating.'
        : calibrating
          ? 'Calibration in progress. Keep still and follow the prompt.'
          : 'Headset connected. Ready to calibrate.',
    }[device.status];
    refs.deviceStatus.className = `pill pill--${connected ? 'ok' : device.status === 'connecting' ? 'warn' : 'off'}`;
    refs.deviceStatus.textContent = connected ? 'Connected' : device.status === 'connecting' ? 'Connecting' : 'Disconnected';

    refs.startBtn.textContent = complete ? 'Recalibrate' : 'Start calibration';
    refs.startBtn.disabled = calibrating || !connected || controller.running;
    refs.cancelBtn.disabled = !calibrating;

    const total = CLASSES.length;
    const index = calibration.stepIndex;
    if (calibrating) {
      const cls = CLASSES[index];
      const remaining = Math.ceil((1 - calibration.stepProgress) * CONFIG.calibrationStepSec);
      refs.stepLabel.textContent = `Step ${index + 1} of ${total}: ${cls.label}`;
      refs.prompt.textContent = cls.prompt;
      refs.fill.style.width = `${Math.round(((index + calibration.stepProgress) / total) * 100)}%`;
      refs.remaining.textContent = `${remaining}s left in this step`;
    } else if (complete) {
      refs.stepLabel.textContent = 'Calibration complete';
      refs.prompt.textContent = 'Review the simulated results below. You can recalibrate at any time.';
      refs.fill.style.width = '100%';
      refs.remaining.textContent = '';
    } else {
      refs.stepLabel.textContent = 'Not started';
      refs.prompt.textContent = `Calibration asks you to hold each mental state for ${CONFIG.calibrationStepSec} seconds, one class at a time.`;
      refs.fill.style.width = '0%';
      refs.remaining.textContent = '';
    }

    renderSteps(state);
    renderResults(state);
  }

  function onClick(event) {
    const button = event.target.closest('[data-action]');
    if (!button || button.disabled) return;
    if (button.dataset.action === 'calibrate') engine.calibrate();
    if (button.dataset.action === 'cancel') engine.cancelCalibration();
  }

  function init() {
    const root = $('#view-calibration');
    if (!root) return;

    refs.deviceStatus = $('[data-cal-device-pill]', root);
    refs.deviceText = $('[data-cal-device-text]', root);
    refs.startBtn = $('[data-action="calibrate"]', root);
    refs.cancelBtn = $('[data-action="cancel"]', root);
    refs.stepLabel = $('[data-cal-step-label]', root);
    refs.prompt = $('[data-cal-prompt]', root);
    refs.fill = $('[data-cal-fill]', root);
    refs.remaining = $('[data-cal-remaining]', root);
    refs.steps = $('[data-cal-steps]', root);
    refs.results = $('[data-cal-results]', root);
    refs.resultsBody = $('[data-cal-results-body]', root);
    refs.resultsMean = $('[data-cal-mean]', root);

    buildSteps();
    root.addEventListener('click', onClick);
    store.subscribe(render);
    render(store.state);
  }

  BCI.calibration = { init };
})(window.BCI = window.BCI || {});
