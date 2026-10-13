# EEG_Controller
For CS 472/Senior Design, EEG Controller describes a project that uses brain scans to then be turned into interpreted data for computer input. 

## UI Prototype

A dependency-free web prototype of the controller lives in `frontend/`.

Open `frontend/index.html` in a browser, or serve the folder locally:

```
cd frontend && python3 -m http.server 8000
```

Screens:
- **Dashboard**: headset connection and signal quality, live 4-channel EEG chart (pause/resume), current classification with class probabilities, confidence meter with threshold, start/stop/calibrate controls, active command status and activity log.
- **Command Mapping**: per-class command dropdowns, enable/disable toggles, confidence threshold, shared-command warnings, save, discard and reset (with confirmation). Saved settings persist in the browser.
- **Calibration**: guided per-class workflow with simulated results.

All EEG data, classifications and command outcomes are simulated. Nothing is sent to the computer's keyboard. Class names, commands and default mappings are defined in `frontend/js/config.js`.
