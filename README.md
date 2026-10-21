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
- **Calibration**: guided per-class workflow with simulated results.

Without the EEG bridge, all EEG data, classifications and command outcomes are simulated. Nothing is sent to the computer's keyboard. Class names, commands and default mappings are defined in `frontend/js/config.js`.

### Live headband mode

With a BrainBit 2 headband, run the EEG bridge before opening the UI. It connects to the headband with the BrainBit SDK and serves the data to the browser on `http://127.0.0.1:8765`.

```
pip install neurosdk
python3 backend/eeg_bridge.py
```

Then open the UI as above. If the bridge is running when the page loads, the dashboard uses the real headset:
- **Connect / Disconnect** scan for the headband and stop it.
- **Live EEG** and **Signal quality** come from the headband. Quality is a rough per-channel score (good, noisy or flat) from the last second of signal.
- **Start** begins a recording CSV in `backend/recordings/` (time, pack, marker and µV per channel). **Stop** closes it.

Predictions, confidence, calibration and command outcomes are still simulated in live mode. If the bridge is not running, the UI falls back to simulated data.
