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
 * Connection status, electrode quality and EEG samples come only from the
 * BrainBit headband, through the backend (hardware.js). Starting the controller
 * starts a session in the backend.
 *
 * There is no classifier yet. Nothing here makes up a prediction, a calibration
 * result or an electrode reading. Predictions enter through applyPrediction()
 * once a real classifier is connected. Until then, no commands are sent, and
 * no key presses are sent to the operating system.
 */
(function (BCI) {
  'use strict';

  const store = BCI.store;

  const NO_CLASSIFIER = 'No classifier is connected yet, so there are no predictions or commands.';

  const pct = (value) => `${Math.round(value * 100)}%`;
  let predictionSeq = 0;

  // ---- Headset connection ---------------------------------------------------

  function connect() {
    if (store.state.device.status !== 'disconnected') return;
    if (!BCI.hardware.isAvailable()) {
      store.log('system', 'Cannot connect: start the backend and the EEG app first.');
      BCI.ui.toast('Start the backend and the EEG app to connect the headset.', 'info');
      return;
    }
    BCI.hardware.connect();
  }

  function disconnect() {
    if (store.state.device.status !== 'connected') return;

    if (store.state.controller.running) stopController('headset disconnected');
    if (store.state.calibration.status === 'running') cancelCalibration('headset disconnected');
    BCI.hardware.disconnect();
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
    store.log('system', `Controller started. ${NO_CLASSIFIER}`);
    // If the backend refuses (for example the EEG app is not running), go back to stopped.
    BCI.hardware.startRecording().then((started) => {
      if (!started && store.state.controller.running) stopController('the backend could not start a session', false);
    });
  }

  function stop() {
    if (!store.state.controller.running) return;
    stopController();
  }

  // Throws away the stopped session in the backend so a new one can start.
  function discard() {
    if (!store.state.controller.awaitingDiscard) return;
    BCI.hardware.discardSession();
  }

  // tellBackend is false when the backend never started a session, so there is nothing to stop there.
  function stopController(reason, tellBackend = true) {
    store.set('controller', { running: false, startedAt: null });
    store.log(
      'system',
      reason
        ? `Controller stopped: ${reason}. Commands will not execute.`
        : 'Controller stopped. Predictions paused and commands will not execute.'
    );
    if (tellBackend) BCI.hardware.stopRecording();
  }

  // Applies one classifier result: checks the threshold and mapping rules, then records the outcome.
  // Called only by a real classifier. result is { classId, confidence, probabilities }.
  function applyPrediction(result) {
    const { settings, device } = store.state;
    if (!store.state.controller.running || device.status !== 'connected') return;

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
      reason = `Command would be sent: ${command.label}. Key presses are not wired up yet.`;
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

  // Calibration needs a classifier to score the recordings. Without one, it can't produce results.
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
    store.log('calibration', 'Calibration is not available yet: it needs a classifier, which is not connected.');
    BCI.ui.toast('Calibration needs a classifier, which is not connected yet.', 'info');
  }

  function cancelCalibration(reason) {
    if (store.state.calibration.status !== 'running') return;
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
    applyPrediction,
    cancelCalibration: () => cancelCalibration(),
  };
})(window.BCI = window.BCI || {});
