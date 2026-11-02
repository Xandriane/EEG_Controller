/* Controller engine: owns every timer and enforces the rules between controls.
 *
 * Rules (checked here, not in the views, so every entry point behaves the same):
 *  - Start needs a connected headset and no calibration in progress.
 *  - Calibration needs a connected headset and a stopped controller.
 *  - Disconnecting stops the controller and cancels calibration.
 *  - A prediction triggers a command only if it is at or above the threshold,
 *    its class mapping is enabled, and the mapped command is not "No Action".
 *  - Commands only fire while the controller is running.
 *
 * When the backend is running (hardware.js), connection status, electrode
 * quality and samples come from the headband, and starting the controller
 * starts a session in the backend. Predictions, calibration and commands are still simulated:
 * they are logged and shown in the UI, but no key presses are sent to the
 * operating system.
 */
(function (BCI) {
  'use strict';

  const { CONFIG, CLASSES } = BCI;
  const store = BCI.store;
  const predict = BCI.createClassifier();

  let connectTimer = null;
  let qualityTimer = null;
  let predictionTimer = null;
  let calibrationTimer = null;
  let predictionSeq = 0;

  const rand = (min, max) => min + Math.random() * (max - min);
  const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
  const average = (values) => values.reduce((a, b) => a + b, 0) / values.length;
  const pct = (value) => `${Math.round(value * 100)}%`;

  function averageQuality() {
    return average(store.state.device.quality);
  }

  // ---- Headset connection ---------------------------------------------------

  function connect() {
    if (store.state.device.status !== 'disconnected') return;
    if (BCI.hardware.isAvailable()) {
      BCI.hardware.connect();
      return;
    }

    store.set('device', { status: 'connecting' });
    store.log('system', 'Connecting to EEG headset…');

    connectTimer = setTimeout(() => {
      connectTimer = null;
      store.set('device', {
        status: 'connected',
        quality: CONFIG.channels.map(() => rand(72, 94)),
      });
      store.log('system', 'Headset connected. Electrode contact is being monitored.');
      startQualityMonitor();
    }, 1500);
  }

  function disconnect() {
    if (store.state.device.status !== 'connected') return;

    if (store.state.controller.running) stopController('headset disconnected');
    if (store.state.calibration.status === 'running') cancelCalibration('headset disconnected');

    if (BCI.hardware.isAvailable()) {
      BCI.hardware.disconnect();
      return;
    }

    stopQualityMonitor();
    store.set('device', {
      status: 'disconnected',
      quality: CONFIG.channels.map(() => 0),
    });
    store.setPrediction(null);
    store.log('system', 'Headset disconnected.');
  }

  // Simulated electrode contact drifts a little every second.
  function startQualityMonitor() {
    stopQualityMonitor();
    qualityTimer = setInterval(() => {
      const quality = store.state.device.quality.map((q) => clamp(q + rand(-6, 6), 30, 99));
      store.set('device', { quality });
    }, 1000);
  }

  function stopQualityMonitor() {
    clearInterval(qualityTimer);
    qualityTimer = null;
  }

  // ---- Controller -----------------------------------------------------------

  function start() {
    const { device, controller, calibration } = store.state;
    if (controller.running) return;
    if (device.status !== 'connected') {
      store.log('system', 'Cannot start: connect the headset first.');
      return;
    }
    if (calibration.status === 'running') {
      store.log('system', 'Cannot start: calibration is in progress.');
      return;
    }

    store.set('controller', { running: true, startedAt: Date.now() });
    store.log('system', `Controller started. Predicting every ${CONFIG.predictionIntervalMs / 1000} s.`);
    if (BCI.hardware.isAvailable()) {
      // If the backend refuses (for example the EEG app is not running), go back to stopped.
      BCI.hardware.startRecording().then((started) => {
        if (!started && store.state.controller.running) stopController('the backend could not start a session', false);
      });
    }
    predictionTimer = setInterval(runPrediction, CONFIG.predictionIntervalMs);
    runPrediction();
  }

  function stop() {
    if (!store.state.controller.running) return;
    stopController();
  }

  // Throws away the stopped session in the backend so a new one can start. Only live mode has one.
  function discard() {
    if (!store.state.controller.awaitingDiscard) return;
    BCI.hardware.discardSession();
  }

  // tellBackend is false when the backend never started a session, so there is nothing to stop there.
  function stopController(reason, tellBackend = true) {
    clearInterval(predictionTimer);
    predictionTimer = null;
    store.set('controller', { running: false, startedAt: null });
    store.log(
      'system',
      reason
        ? `Controller stopped: ${reason}. Commands will not execute.`
        : 'Controller stopped. Predictions paused and commands will not execute.'
    );
    if (BCI.hardware.isAvailable() && tellBackend) BCI.hardware.stopRecording();
  }

  // One classifier step: predict, apply the threshold and mapping rules, record the outcome.
  function runPrediction() {
    const { settings, device } = store.state;
    if (!store.state.controller.running || device.status !== 'connected') return;

    const result = predict(averageQuality());
    const cls = BCI.classById(result.classId);
    const mapping = settings.mappings[cls.id];
    const command = BCI.commandById(mapping.command);
    const prev = store.state.prediction;

    let outcome;
    let reason;
    if (result.confidence < settings.threshold) {
      outcome = 'suppressed';
      reason = `Confidence ${pct(result.confidence)} is below the ${pct(settings.threshold)} threshold, so no command was sent.`;
    } else if (!mapping.enabled) {
      outcome = 'skipped';
      reason = `The ${cls.label} mapping is disabled.`;
    } else if (mapping.command === 'none') {
      outcome = 'skipped';
      reason = `${cls.label} is mapped to No Action.`;
    } else {
      outcome = 'executed';
      reason = `Simulated command sent: ${command.label}.`;
    }

    store.setPrediction({
      seq: ++predictionSeq,
      at: Date.now(),
      classId: cls.id,
      confidence: result.confidence,
      probabilities: result.probabilities,
      changed: !prev || prev.classId !== cls.id,
      commandId: mapping.command,
      outcome,
      reason,
    });

    store.log('prediction', `Predicted ${cls.label} at ${pct(result.confidence)} confidence.`);
    if (outcome === 'executed') store.log('executed', `Executed ${command.label} for ${cls.label}.`);
    else if (outcome === 'suppressed') store.log('suppressed', `Suppressed ${cls.label}: confidence below threshold.`);
    else store.log('skipped', reason);
  }

  // ---- Calibration ----------------------------------------------------------

  function calibrate() {
    const { device, controller, calibration } = store.state;
    if (calibration.status === 'running') return;
    if (device.status !== 'connected') {
      store.log('system', 'Cannot calibrate: connect the headset first.');
      return;
    }
    if (controller.running) {
      store.log('system', 'Cannot calibrate while the controller is running. Stop it first.');
      return;
    }

    store.set('calibration', { status: 'running', stepIndex: 0, stepProgress: 0, results: null });
    store.log('calibration', 'Calibration started. Follow the prompts for each class.');
    runCalibrationStep(0);
  }

  function runCalibrationStep(index) {
    const cls = CLASSES[index];
    const durationMs = CONFIG.calibrationStepSec * 1000;
    const startedAt = performance.now();

    store.set('calibration', { stepIndex: index, stepProgress: 0 });
    store.log('calibration', `Step ${index + 1} of ${CLASSES.length}: ${cls.label}. ${cls.prompt}`);

    calibrationTimer = setInterval(() => {
      const progress = Math.min(1, (performance.now() - startedAt) / durationMs);
      store.set('calibration', { stepProgress: progress });
      if (progress < 1) return;

      clearInterval(calibrationTimer);
      calibrationTimer = null;
      if (index + 1 < CLASSES.length) runCalibrationStep(index + 1);
      else finishCalibration();
    }, 100);
  }

  // Simulated per-class accuracy. Poor electrode contact lowers the scores.
  function finishCalibration() {
    const qualityFactor = 0.75 + 0.25 * (averageQuality() / 100);
    const accuracy = {};
    CLASSES.forEach((c) => {
      accuracy[c.id] = clamp(rand(0.7, 0.96) * qualityFactor, 0, 1);
    });

    store.set('calibration', {
      status: 'complete',
      stepIndex: CLASSES.length - 1,
      stepProgress: 1,
      results: {
        accuracy,
        mean: average(Object.values(accuracy)),
        completedAt: Date.now(),
        simulated: true,
      },
    });
    store.log('calibration', 'Calibration complete. Results are simulated for this prototype.');
  }

  function cancelCalibration(reason) {
    if (store.state.calibration.status !== 'running') return;
    clearInterval(calibrationTimer);
    calibrationTimer = null;
    store.set('calibration', { status: 'idle', stepIndex: 0, stepProgress: 0 });
    store.log('calibration', reason ? `Calibration cancelled: ${reason}.` : 'Calibration cancelled.');
  }

  BCI.engine = {
    connect,
    disconnect,
    start,
    stop,
    discard,
    calibrate,
    cancelCalibration: () => cancelCalibration(),
  };
})(window.BCI = window.BCI || {});
