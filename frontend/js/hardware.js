/* Connection to the local EEG bridge (backend/eeg_bridge.py).
 *
 * When the bridge is running, the headset status, electrode quality and EEG
 * samples come from the BrainBit 2 headband. When it is not running, the
 * prototype keeps using the simulated source, and this module does nothing.
 *
 * Classification, calibration and command outcomes are still simulated.
 */
(function (BCI) {
  'use strict';

  const BASE_URL = 'http://127.0.0.1:8765';
  const DETECT_TIMEOUT_MS = 800;
  const MAX_QUEUED_SAMPLES = BCI.CONFIG.sampleRate * 10; // keep at most 10 s for the chart

  const store = BCI.store;
  let available = false;
  let events = null;
  let queue = [];

  function request(path, method) {
    return fetch(BASE_URL + path, { method }).then(async (res) => {
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || `Bridge responded with ${res.status}`);
      return body;
    });
  }

  function reportFailure(action) {
    return (err) => {
      store.log('system', `Could not ${action}: ${err.message}`);
      BCI.ui.toast(`Could not ${action}. ${err.message}`, 'danger');
    };
  }

  // Applies a status snapshot from the bridge and logs status changes once.
  function applyStatus(snapshot) {
    const previous = store.state.device.status;
    const status = snapshot.status;
    const quality = status === 'connected' && snapshot.quality.length
      ? snapshot.quality
      : BCI.CONFIG.channels.map(() => 0);

    store.set('device', { status, quality });

    if (status !== 'connected') queue = [];

    if (status === 'connected' && previous !== 'connected') {
      store.log('system', 'Headset connected. Live EEG is streaming from the BrainBit.');
      if (snapshot.sampleRate !== BCI.CONFIG.sampleRate) {
        store.log('system', `Headset sample rate is ${snapshot.sampleRate} Hz; the chart assumes ${BCI.CONFIG.sampleRate} Hz.`);
      }
    }

    if (status === 'disconnected' && previous !== 'disconnected') {
      store.setPrediction(null);
      if (previous === 'connected') store.log('system', 'Headset disconnected.');
      if (store.state.controller.running) BCI.engine.stop();
      if (store.state.calibration.status === 'running') BCI.engine.cancelCalibration();
    }
  }

  function listen() {
    if (events) return;
    events = new EventSource(`${BASE_URL}/events`);

    events.addEventListener('status', (e) => applyStatus(JSON.parse(e.data)));

    events.addEventListener('quality', (e) => {
      if (store.state.device.status !== 'connected') return;
      store.set('device', { quality: JSON.parse(e.data).quality });
    });

    events.addEventListener('samples', (e) => {
      const rows = JSON.parse(e.data);
      for (let i = 0; i < rows.length; i++) queue.push(rows[i]);
      if (queue.length > MAX_QUEUED_SAMPLES) queue.splice(0, queue.length - MAX_QUEUED_SAMPLES);
    });

    events.addEventListener('log', (e) => store.log('system', JSON.parse(e.data).message));

    events.addEventListener('problem', (e) => {
      const { message } = JSON.parse(e.data);
      store.log('system', message);
      BCI.ui.toast(message, 'danger');
    });

    // EventSource retries on its own. Until the bridge answers again, show the headset as disconnected.
    events.onerror = () => {
      if (store.state.device.status === 'disconnected') return;
      store.log('system', 'Lost connection to the EEG bridge. Start it again and reload the page.');
      applyStatus({ status: 'disconnected', quality: [] });
    };
  }

  // Resolves true when the bridge answers. Called once on page load.
  function detect() {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), DETECT_TIMEOUT_MS);
    return fetch(`${BASE_URL}/status`, { cache: 'no-store', signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .finally(() => clearTimeout(timer))
      .then((snapshot) => {
        if (!snapshot) return false;
        available = true;
        listen();
        applyStatus(snapshot);
        return true;
      });
  }

  BCI.hardware = {
    detect,
    isAvailable: () => available,

    connect() {
      // Show the scan right away. The bridge's status event confirms it.
      store.set('device', { status: 'connecting' });
      return request('/connect', 'POST').catch((err) => {
        // Ask the bridge what state it is really in, since a refusal may mean it is already busy.
        request('/status', 'GET')
          .then(applyStatus)
          .catch(() => applyStatus({ status: 'disconnected', quality: [] }));
        reportFailure('connect to the headset')(err);
      });
    },

    disconnect() {
      return request('/disconnect', 'POST').catch(reportFailure('disconnect the headset'));
    },

    startRecording() {
      return request('/start', 'POST')
        .then((res) => store.log('system', `Recording to ${res.path}`))
        .catch(reportFailure('start recording'));
    },

    stopRecording() {
      return request('/stop', 'POST')
        .then((res) => {
          if (res.path) store.log('system', `Saved ${res.rows.toLocaleString()} samples to ${res.path}`);
        })
        .catch(reportFailure('stop recording'));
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
