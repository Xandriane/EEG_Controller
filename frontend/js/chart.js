/* Live EEG waveform chart drawn on a <canvas>.
 *
 * While the headset is connected and not paused, the chart draws samples from
 * the EEG bridge when it is running, or from the simulated EEG source otherwise.
 * It only animates while its host view is active.
 */
(function (BCI) {
  'use strict';

  const { CONFIG } = BCI;
  const MARGIN = { top: 14, right: 16, bottom: 44, left: 66 };
  const CHANNEL_VARS = ['--ch-0', '--ch-1', '--ch-2', '--ch-3'];

  BCI.createEEGChart = function (canvas) {
    const ctx = canvas.getContext('2d');
    const channels = CONFIG.channels;
    const windowSec = CONFIG.displayWindowSec;
    const rangeUv = CONFIG.displayRangeUv;
    const sampleRate = CONFIG.sampleRate;
    const N = Math.round(sampleRate * windowSec);

    const buffers = channels.map(() => new Float32Array(N));

    // Track which EEG channels are visible
    const visibleChannels = channels.map(() => true);

    const source = BCI.createEEGSource(channels.length);

    let head = 0;               // index where the next sample is written
    let sampleIndex = 0;
    let pending = 0;            // fractional samples carried between frames
    let paused = false;
    let active = false;
    let frameId = null;
    let lastTs = null;
    let size = { w: 0, h: 0, dpr: 1 };
    let colors = null;

    function readColors() {
      const style = getComputedStyle(document.documentElement);
      const read = (name) => style.getPropertyValue(name).trim();
      return {
        channels: CHANNEL_VARS.map(read),
        grid: read('--grid'),
        axis: read('--border-strong'),
        muted: read('--text-muted'),
        text: read('--text'),
        mono: read('--mono'),
      };
    }

    function resize() {
      const rect = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      size = { w: rect.width, h: rect.height, dpr };
      canvas.width = Math.round(rect.width * dpr);
      canvas.height = Math.round(rect.height * dpr);
    }

    // Writes one sample (one µV value per channel) into the rolling buffers.
    function pushFrame(values) {
      for (let c = 0; c < buffers.length; c++) buffers[c][head] = values[c];
      head = (head + 1) % N;
      sampleIndex++;
    }

    function pushSimulated(dt, noiseLevel) {
      pending += dt * sampleRate;
      const count = Math.floor(pending);
      pending -= count;
      for (let k = 0; k < count; k++) {
        pushFrame(source(sampleIndex / sampleRate, noiseLevel));
      }
    }

    function clearBuffers() {
      buffers.forEach((buf) => buf.fill(0));
      head = 0;
      pending = 0;
    }

    function frame(ts) {
      frameId = requestAnimationFrame(frame);
      const dt = lastTs === null ? 0 : Math.min(0.1, (ts - lastTs) / 1000);
      lastTs = ts;

      const { device } = BCI.store.state;
      const connected = device.status === 'connected';
      if (BCI.hardware.isAvailable()) {
        // Real samples from the bridge. Drain them even while paused so they do not pile up.
        const incoming = BCI.hardware.drain();
        if (connected && !paused) incoming.forEach(pushFrame);
      } else if (connected && !paused) {
        const avgQuality = device.quality.reduce((a, b) => a + b, 0) / device.quality.length;
        // Poorer contact adds more noise to the drawn signal.
        pushSimulated(dt, 1 + (100 - avgQuality) / 35);
      }
      draw(device.status);
    }

    function drawGrid(x0, x1, y0, y1, rowH) {
      ctx.lineWidth = 1;
      ctx.strokeStyle = colors.grid;
      channels.forEach((_, c) => {
        const top = y0 + c * rowH;
        const mid = top + rowH / 2;
        [-rangeUv / 2, rangeUv / 2].forEach((uv) => {
          const y = mid - (uv / rangeUv) * (rowH / 2);
          ctx.beginPath();
          ctx.moveTo(x0, y);
          ctx.lineTo(x1, y);
          ctx.stroke();
        });
        ctx.beginPath();
        ctx.moveTo(x0, mid);
        ctx.lineTo(x1, mid);
        ctx.stroke();
      });

      // Row separators and the time axis line
      ctx.strokeStyle = colors.axis;
      for (let c = 1; c < channels.length; c++) {
        const y = y0 + c * rowH;
        ctx.beginPath();
        ctx.moveTo(x0, y);
        ctx.lineTo(x1, y);
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.moveTo(x0, y1);
      ctx.lineTo(x1, y1);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x0, y1);
      ctx.stroke();
    }

    function drawLabels(x0, x1, y0, y1, rowH) {
      ctx.font = `11px ${colors.mono}`;
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'right';
      ctx.fillStyle = colors.muted;
      channels.forEach((_, c) => {
        const mid = y0 + c * rowH + rowH / 2;
        ctx.fillText(`+${rangeUv / 2}`, x0 - 8, mid - rowH / 4);
        ctx.fillText('0', x0 - 8, mid);
        ctx.fillText(`−${rangeUv / 2}`, x0 - 8, mid + rowH / 4);
      });

      ctx.textBaseline = 'top';
      ctx.textAlign = 'center';
      for (let k = 0; k <= windowSec; k++) {
        const x = x0 + (k / windowSec) * (x1 - x0);
        const label = k === windowSec ? '0' : `−${windowSec - k}`;
        ctx.fillText(label, x, y1 + 6);
      }
      ctx.fillStyle = colors.text;
      ctx.fillText('Time (s, relative to now)', (x0 + x1) / 2, y1 + 22);

      ctx.save();
      ctx.translate(16, (y0 + y1) / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'center';
      ctx.fillText('Amplitude (µV)', 0, 0);
      ctx.restore();

      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      channels.forEach((name, c) => {
        ctx.fillStyle = colors.channels[c];
        ctx.fillText(name, x0 + 8, y0 + c * rowH + 6);
      });
    }

    function drawTraces(x0, x1, y0, rowH, live) {
      ctx.lineWidth = 1.4;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      channels.forEach((_, c) => {
        if (!visibleChannels[c]) return;

        const mid = y0 + c * rowH + rowH / 2;
        const scale = (rowH / 2) / rangeUv;
        ctx.strokeStyle = colors.channels[c];
        ctx.globalAlpha = live ? 1 : 0.35;
        ctx.beginPath();
        for (let i = 0; i < N; i++) {
          const v = live ? buffers[c][(head + i) % N] : 0;
          const x = x0 + (i / (N - 1)) * (x1 - x0);
          const y = mid - Math.max(-rangeUv, Math.min(rangeUv, v)) * scale;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      });
      ctx.globalAlpha = 1;
    }

    function drawOverlay(text, x0, x1, y0, y1) {
      ctx.fillStyle = colors.text;
      // Shrink the message on narrow screens so it stays inside the plot area
      let fontPx = 14;
      ctx.font = `600 ${fontPx}px ${colors.mono}`;
      while (fontPx > 10 && ctx.measureText(text).width > x1 - x0 - 16) {
        fontPx -= 1;
        ctx.font = `600 ${fontPx}px ${colors.mono}`;
      }
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, (x0 + x1) / 2, (y0 + y1) / 2);
    }

    function draw(status) {
      if (!size.w || !size.h) return;
      if (!colors) colors = readColors();

      const { w, h, dpr } = size;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const x0 = MARGIN.left;
      const x1 = w - MARGIN.right;
      const y0 = MARGIN.top;
      const y1 = h - MARGIN.bottom;
      const rowH = (y1 - y0) / channels.length;
      const live = status === 'connected';

      drawGrid(x0, x1, y0, y1, rowH);
      drawLabels(x0, x1, y0, y1, rowH);
      drawTraces(x0, x1, y0, rowH, live);

      if (status === 'disconnected') drawOverlay('No signal: connect the headset', x0, x1, y0, y1);
      else if (status === 'connecting') drawOverlay('Connecting…', x0, x1, y0, y1);
    }

    function start() {
      if (frameId !== null) return;
      lastTs = null;
      frameId = requestAnimationFrame(frame);
    }

    function stop() {
      if (frameId === null) return;
      cancelAnimationFrame(frameId);
      frameId = null;
    }

    // Colours are cached after the first draw, so re-read them when the theme changes.
    window.addEventListener('themechange', () => {
      colors = null;
      if (!active) draw(BCI.store.state.device.status);
    });

    new ResizeObserver(() => {
      resize();
      if (!active) draw(BCI.store.state.device.status);
    }).observe(canvas);
    resize();

    // Clear the trace whenever the headset drops, so a reconnect starts fresh.
    BCI.store.subscribe((state) => {
      if (state.device.status === 'disconnected') clearBuffers();
    });

    return {
      setActive(value) {
        active = value;
        if (active) start();
        else stop();
      },
      setPaused(value) {
        paused = value;
      },
      setChannelVisible(index, visible) {
       visibleChannels[index] = visible;
},
    };
  };
})(window.BCI = window.BCI || {});
