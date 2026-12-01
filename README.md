# EEG_Controller
For CS 472/Senior Design, EEG Controller describes a project that uses brain scans to then be turned into interpreted data for computer input.

The system uses a BrainBit 2 headband. It checks electrode contact, shows a live EEG signal and a focus and relaxation estimate, and drives a set of games with blinks and with attention or relaxation. Working notes, decisions and known limits are in [`docs/PROJECT_NOTES.md`](docs/PROJECT_NOTES.md).

## Running it

Install the dependencies from the repo root:

```
pip install -r requirements.txt
```

Start the backend. It connects to the headband itself, so the headband needs to be on and nearby:

```
cd backend
uvicorn main:app --host 127.0.0.1 --port 8001
```

Set `EEG_HEADSET=off` to run without a headband, and `EEG_RECORD_RAW=1` to save the raw input to `data-collection/raw_recordings/` for offline replay.

Serve the frontend in another terminal, then open the page in a browser:

```
cd frontend
python3 -m http.server 8000
```

Open `http://127.0.0.1:8000`.

## Screens

- **Electrode Contact Quality**: measures the resistance at each electrode. A light turns green when the contact is good enough. Press **Continue to dashboard** once all four are good or fair. That starts the signal.
- **Dashboard**: the live four-channel EEG chart, the focus and relaxation card (calibrate it first; it sits still with eyes open for about 35 seconds), and the activity log. The header has the artifact light, the recording button, the headset status and the battery.
- **Games**: seven games, each in its own window on this computer. A blink counts as the spacebar.

Add `?dev` to the address (for example `http://127.0.0.1:8000/?dev`) to open every screen without a headset. Live EEG and calibration still need one.

## Layout

- `backend/`: the FastAPI backend. `brainbit/` talks to the headband, and `controllers/headset_service.py` sends its data on to the dashboard and the games.
- `frontend/`: the dashboard, the contact check and the games page. Plain HTML, CSS and JavaScript, no build step.
- `games/`: the pygame games. The backend starts them with `--eeg`.
- `data-collection/`: older scripts, and the folder for saved recordings (git-ignored).
- `ML-pipeline/`: analysis scripts for earlier recordings.
- `docs/`: project notes.
