/* Connection to the local backend (backend/main.py).
 *
 * When the backend is running and the EEG app is sending to it, the headset
 * status, electrode quality and EEG samples come from the BrainBit 2 headband.
 * When the backend is not running, no headset is available and the app shows
 * it as disconnected. Nothing is simulated.
 *
 * There is no classifier yet, so predictions, calibration and commands are not
 * produced. See engine.js.
 */
(function (BCI) {
  'use strict';

  const BASE_URL = 'http://127.0.0.1:8001';
  const STREAM_URL = 'ws://127.0.0.1:8001/ws/stream';
  const DETECT_TIMEOUT_MS = 800;
  const MAX_QUEUED_SAMPLES = BCI.CONFIG.sampleRate * 10; // keep at most 10 s for the chart

  const store = BCI.store;
  let available = false;
  let stream = null;
  let queue = [];

  function request(path, method) {
    return fetch(BASE_URL + path, { method }).then(async (res) => {
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || `Backend responded with ${res.status}`);
      return body;
    });
  }

  function reportFailure(action) {
    return (err) => {
      store.log('system', `Could not ${action}: ${err.message}`);
      BCI.ui.toast(`Could not ${action}. ${err.message}`, 'danger');
    };
  }

  // Applies a status snapshot from the backend and logs status changes once.
  function applyStatus(snapshot) {
    const previous = store.state.device.status;
    const status = snapshot.status;
    const qualityLabels = status === 'connected' && snapshot.quality.length
      ? snapshot.quality
      : BCI.CONFIG.channels.map(() => null);

    const resistance = status === 'connected' && snapshot.resistance ? snapshot.resistance : null;
    const mode = snapshot.mode || 'contact';
    const battery = status === 'connected' && typeof snapshot.battery === 'number' ? snapshot.battery : null;
    store.set('device', { status, qualityLabels, resistance, mode, battery });
    // the signal was already streaming (for example after a page reload), so Continue was already pressed
    if (status === 'connected' && mode === 'signal') store.set('flow', { continued: true });

    if (status !== 'connected') queue = [];

    if (status === 'connected' && previous !== 'connected') {
      store.log('system', 'Headset connected. Live EEG is streaming from the BrainBit.');
      if (snapshot.sampleRate !== BCI.CONFIG.sampleRate) {
        store.log('system', `Headset sample rate is ${snapshot.sampleRate} Hz; the chart assumes ${BCI.CONFIG.sampleRate} Hz.`);
      }
    }

    if (status === 'disconnected' && previous !== 'disconnected') {
      store.setPrediction(null);
      if (previous === 'connected') {
        store.log('system', 'Headset disconnected.');
        // the session can't go on without the headset, so lock the other screens until the electrode check is passed again
        store.set('flow', { continued: false });
        BCI.ui.choose({
          title: 'Headset disconnected',
          message: 'The headset was disconnected. Reconnect it, then go to the electrode check to start again.',
          actions: [{ label: 'Go to electrode check', value: 'contact' }],
        }).then(() => {
          location.hash = '#/contact';
        });
      }
      if (store.state.controller.running) BCI.engine.stop();
      if (store.state.calibration.status === 'running') BCI.engine.cancelCalibration();
    }
  }

  // Every message from the backend is { type, payload }.
  function handleMessage(type, payload) {
    if (type === 'headset_status') {
      applyStatus(payload);
    } else if (type === 'signal_quality') {
      if (store.state.device.status !== 'connected') return;
      store.set('device', { qualityLabels: payload.quality });
    } else if (type === 'battery') {
      if (store.state.device.status !== 'connected') return;
      store.set('device', { battery: payload.percent });
    } else if (type === 'resistance') {
      if (store.state.device.status !== 'connected') return;
      store.set('device', { resistance: payload });
    } else if (type === 'mental_state') {
      // attention and relaxation estimates from the Emotions library, sent about twice a second while streaming
      if (store.state.device.status !== 'connected') return;
      // calibrationRequested stays true from the press until the library reports the calibration finished
      const requested = store.state.mental.calibrationRequested && !payload.calibrated;
      store.set('mental', { ...payload, at: Date.now(), seq: store.state.mental.seq + 1, calibrationRequested: requested });
    } else if (type === 'artifact_event') {
      // the headset detected a blink, movement or jaw artifact. Shown on the dashboard's Active command card
      if (store.state.device.status !== 'connected') return;
      const now = Date.now();
      store.set('artifact', {
        label: payload.label,
        active: payload.active,
        at: payload.active ? now : store.state.artifact.at,   // when the artifact last started
        seq: store.state.artifact.seq + 1,
      });
    } else if (type === 'eeg_samples') {
      for (let i = 0; i < payload.length; i++) queue.push(payload[i]);
      if (queue.length > MAX_QUEUED_SAMPLES) queue.splice(0, queue.length - MAX_QUEUED_SAMPLES);
    } else if (type === 'activity_log') {
      store.log('system', payload.message);
    } else if (type === 'error') {
      store.log('system', payload.message);
      BCI.ui.toast(payload.message, 'danger');
    }
  }

  function listen() {
    if (stream) return;
    stream = new WebSocket(STREAM_URL);

    stream.onmessage = (e) => {
      const { type, payload } = JSON.parse(e.data);
      handleMessage(type, payload);
    };

    // Until the backend answers again, show the headset as disconnected.
    stream.onclose = () => {
      stream = null;
      available = false;
      if (store.state.device.status !== 'disconnected') {
        store.log('system', 'Lost connection to the backend. Trying again every 2 s.');
        applyStatus({ status: 'disconnected', quality: [] });
      }
      scheduleRetry();
    };
  }

  // While the backend is missing, check again every few seconds, so the page reconnects without a reload.
  const RETRY_MS = 2000;
  let retryTimer = null;

  function scheduleRetry() {
    if (retryTimer !== null) return;
    retryTimer = setTimeout(() => {
      retryTimer = null;
      detect();
    }, RETRY_MS);
  }

  // Resolves true when the backend answers. Called on page load, and again by scheduleRetry() until it does.
  function detect() {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), DETECT_TIMEOUT_MS);
    return fetch(`${BASE_URL}/status`, { cache: 'no-store', signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .finally(() => clearTimeout(timer))
      .then((snapshot) => {
        if (!snapshot) {
          scheduleRetry();
          return false;
        }
        available = true;
        listen();
        applyStatus(snapshot);
        return true;
      });
  }

  BCI.hardware = {
    detect,
    isAvailable: () => available,

    // The EEG app finds and connects to the headband on its own, so there is
    // nothing to ask the backend here. The status updates when the EEG app reports it.
    connect() {
      store.log('system', 'The EEG app connects to the headset on its own. Start it and the status will update here.');
      BCI.ui.toast('Start the EEG app to connect the headset.', 'info');
    },

    disconnect() {
      store.log('system', 'The EEG app controls the headset connection. Close the EEG app to disconnect it.');
      BCI.ui.toast('Close the EEG app to disconnect the headset.', 'info');
    },

    // Resolves true when the backend started a session, false when it refused.
    startRecording() {
      return request('/session/start', 'POST')
        .then(() => true)
        .catch((err) => {
          reportFailure('start recording')(err);
          return false;
        });
    },

    // The backend keeps the stopped session until it's discarded, so Start is blocked until then.
    stopRecording() {
      return request('/session/stop', 'POST')
        .then(() => store.set('controller', { awaitingDiscard: true }))
        .catch(reportFailure('stop recording'));
    },

    // Leaves the electrode check and starts streaming the signal. Resolves true when the backend accepted it.
    // The mode change itself arrives through the stream (headset_status), once the EEG app has switched.
    startSignalStream() {
      return request('/headset/signal/start', 'POST')
        .then(() => true)
        .catch((err) => {
          reportFailure('start the signal')(err);
          return false;
        });
    },

    // Goes back to the electrode check, which stops the signal. Refused while a session is recording.
    startContactCheck() {
      return request('/headset/contact/start', 'POST')
        .then(() => true)
        .catch((err) => {
          reportFailure('check electrode contact')(err);
          return false;
        });
    },

    // Starts the calibration (about 30 s, sitting still with eyes open). The backend refuses it unless the signal is running.
    calibrateFocus() {
      // the progress starts again from 0% at once, and the values stay hidden until the calibration finishes
      store.set('mental', { calibrationRequested: true, calibrated: false, calibrationPercent: 0, artifact: false });
      return request('/mental/calibrate', 'POST')
        .then(() => true)
        .catch((err) => {
          store.set('mental', { calibrationRequested: false });
          reportFailure('start calibration')(err);
          return false;
        });
    },

    // Stops a calibration in progress. The backend starts the library again, so nothing is calibrated afterwards.
    cancelFocusCalibration() {
      return request('/mental/calibrate/cancel', 'POST')
        .then(() => {
          store.set('mental', { calibrationRequested: false, calibrated: false, calibrationPercent: 0, artifact: false });
          return true;
        })
        .catch((err) => {
          reportFailure('cancel calibration')(err);
          return false;
        });
    },

    discardSession() {
      return request('/session/discard', 'POST')
        .then(() => store.set('controller', { awaitingDiscard: false }))
        .catch(reportFailure('discard the session'));
    },

    // Writes the stopped recording to a CSV file on this computer. Resolves true when it was saved.
    saveSession() {
      return request('/session/save', 'POST')
        .then((body) => {
          store.set('controller', { awaitingDiscard: false });
          store.log('system', `Recording saved to ${body.file}.`);
          BCI.ui.toast(`Recording saved: ${body.file}`, 'success');
          return true;
        })
        .catch((err) => {
          reportFailure('save the recording')(err);
          return false;
        });
    },

    // Returns the samples received since the last call, oldest first.
    // Each sample is one array of µV values, one per channel.
    drain() {
      const out = queue;
      queue = [];
      return out;
    },
  };
})(window.BCI = window.BCI || {});
