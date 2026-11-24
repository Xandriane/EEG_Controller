# EEG_Controller
For CS 472/Senior Design, EEG Controller describes a project that uses brain scans to then be turned into interpreted data for computer input. 

## UI Prototype

A dependency-free web prototype of the controller lives in `frontend/`.

Open `frontend/index.html` in a browser, or serve the folder locally:

```
cd frontend && python3 -m http.server 8000
```

Screens:
- **Dashboard**: headset connection and per-electrode signal quality, an overall signal quality indicator (Good/Fair/Poor with a strength meter, a poor-signal warning and a tooltip on how it affects classification), live 4-channel EEG chart (pause/resume), current classification with class probabilities, confidence meter with threshold, start/stop/calibrate controls, active command status and activity log.
- **Command Mapping**: per-class command dropdowns, enable/disable toggles, confidence threshold, shared-command warnings, save, discard and reset (with confirmation). Saved settings persist in the browser.
- **Calibration**: guided per-class workflow. It needs a classifier, which is not connected yet, so it cannot start.

The UI shows no EEG data until the backend is running and the headset is connected. Nothing is simulated. There is no classifier yet, so no predictions or commands are produced, and nothing is sent to the computer's keyboard. Class names, commands and default mappings are defined in `frontend/js/config.js`.

### Live headband mode

With a BrainBit 2 headband, start the backend before opening the UI. The backend connects to the headband itself (it needs the headband on and nearby) and serves its data to the browser on `http://127.0.0.1:8001`. Set `EEG_HEADSET=off` to run without a headband.

```
cd backend
uvicorn main:app --host 127.0.0.1 --port 8001
```

Then open the UI as above. If the backend is running when the page loads, the dashboard uses the real headset:
- **Connect / Disconnect**: the backend connects to the headband on its own, so these only show a reminder.
- **Live EEG** and **Signal quality** come from the headband. Quality is a per-channel label (good, noisy or flat) from the backend.
- **Start** begins a session in the backend. **Stop** ends it.

There is no classifier yet, so predictions, confidence, calibration and command outcomes are not produced in live mode. If the backend is not running, the headset shows as disconnected.
