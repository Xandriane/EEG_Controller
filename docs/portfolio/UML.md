# EEG Controller: UML (current prototype)

Diagrams for Design Portfolio III, updated for the current code. Each diagram is Mermaid, so it renders on GitHub and at https://mermaid.live. "Implemented" means it is in the code now. Anything planned but not built is marked as such.

## 1. Component diagram

How the parts run and talk to each other. Each arrow is labelled with what it carries.

```mermaid
flowchart LR
    subgraph Headset["BrainBit 2 headband"]
        HW["Headband (Bluetooth)"]
    end

    subgraph Backend["Backend (FastAPI, port 8001, one Python process)"]
        API["REST and WebSocket routes (main.py)"]
        HS["HeadsetService (controllers/headset_service.py)"]
        DRV["HeadbandDriver (brainbit/driver.py)"]
        DSP["Filter and artifact check (brainbit/dsp.py)"]
        EMO["Emotions library wrapper (brainbit/emotions_model.py)"]
        SES["SessionController and Session"]
        GMS["GamesController"]
        FC["FrontendController (connected browsers and games)"]
        RAW["RawRecorder (brainbit/raw_recording.py)"]
    end

    subgraph Frontend["Dashboard (browser, vanilla JavaScript)"]
        UI["Contact page, dashboard, games page"]
    end

    subgraph Games["Games (pygame, one process per game)"]
        GAME["Game loop and EEGClient (games/controls.py)"]
    end

    FILES[("data-collection/raw_recordings/ (CSV, git-ignored)")]

    HW <-->|"neurosdk: samples, resistance, battery"| DRV
    DRV --> DSP
    DRV --> EMO
    DRV -->|"optional: every raw sample"| RAW
    RAW --> FILES
    HS --> DRV
    HS -->|"messages: samples, quality, mental state, artifacts"| API
    API -->|"status, mode, calibration commands"| HS
    UI -->|"REST: /headset, /mental, /session, /games"| API
    API -->|"WebSocket /ws/stream: live data"| UI
    API -->|"starts the game with --eeg"| GMS
    GMS -.->|"subprocess"| GAME
    GAME -->|"WebSocket /ws/games: artifact press, levels"| FC
    FC --> API
    SES -->|"save: sidecar and recording (planned)"| FILES
```

Implemented: everything in the diagram except the sidecar file, which is planned for the next version. The raw recorder is implemented, and it runs with `EEG_RECORD_RAW=1` only.

## 2. Calibration sequence

The focus and relaxation calibration, from button press to games receiving levels.

```mermaid
sequenceDiagram
    actor User
    participant UI as Dashboard
    participant API as Backend routes
    participant HS as HeadsetService
    participant DRV as HeadbandDriver
    participant EMO as Emotions library
    participant FC as FrontendController
    participant Game as Game (EEGClient)

    User->>UI: Press Calibrate (focus card)
    UI->>API: POST /mental/calibrate
    API->>API: Check connected and mode is signal
    API->>HS: command start_calibration
    HS->>DRV: start_calibration
    DRV->>EMO: new library, start calibration (30 s of clean signal)
    loop Every 0.1 s while streaming
        HS->>DRV: take_samples, take_pairs
        HS->>EMO: feed bipolar pairs, process
    end
    loop Every 0.5 s
        HS->>FC: mental_state (attention, relaxation, calibrated, progress)
        FC->>UI: mental_state: progress bar, then values once calibrated
        FC->>Game: levels (only once calibrated)
    end
    Note over UI,EMO: The library counts only clean windows, so calibration can take longer than 30 s of wall-clock time
    opt User presses Cancel
        UI->>API: POST /mental/calibrate/cancel
        API->>HS: command cancel_calibration
        HS->>DRV: cancel_calibration (fresh library, baseline dropped)
    end
```

## 3. Contact check, signal and headset loss

The electrode check, the switch to the live signal, and what happens when the headband goes quiet.

```mermaid
sequenceDiagram
    actor User
    participant UI as Dashboard
    participant API as Backend routes
    participant HS as HeadsetService
    participant DRV as HeadbandDriver
    participant FC as FrontendController

    User->>UI: Open Electrode Contact page
    UI->>API: POST /headset/contact/start
    API->>HS: command start_contact_check
    HS->>DRV: switch_to_contact (stop signal, start resistance)
    HS->>FC: headset_mode contact
    loop Every 1 s
        HS->>FC: resistance per electrode
    end
    User->>UI: Press Continue to dashboard
    UI->>API: POST /headset/signal/start
    API->>HS: command start_signal
    HS->>DRV: switch_to_signal (stop resistance, start signal)
    HS->>FC: headset_mode signal, then eeg_samples and signal_quality
    Note over HS,DRV: If no samples arrive for 3 s (signal) or no resistance for 1.5 s (contact), the headband is treated as lost
    HS->>DRV: detach callbacks
    HS->>FC: headset disconnected, dashboard shows the reconnect dialog
    HS->>DRV: scan again (every 3 s on error)
```

## 4. Artifact press to a game

How one blink reaches a game as a button press.

```mermaid
sequenceDiagram
    participant HS as HeadsetService
    participant FC as FrontendController
    participant Game as Game EEGClient
    participant Loop as Game loop

    HS->>HS: peak-to-peak over 0.25 s above 300 uV, once per artifact (0.3 s refractory)
    HS->>FC: artifact_event active true
    FC->>Game: artifact_event active true
    Game->>Loop: queued label, read once per frame
    Loop->>Loop: EEGArtifactButton.pressed returns True
    Note over HS,Loop: Only the start of an artifact is a press. The end is sent for the dashboard only
```

## 5. Backend classes

```mermaid
classDiagram
    class FastAPI_app {
        +routes: /status, /session/*, /headset/*, /mental/*, /games, /ws/stream, /ws/games
        +lifespan: starts HeadsetService.run()
    }
    class HeadsetService {
        +connected: bool
        +run()
        +stream()
        +command(name)
        +handle_headset_status(payload)
        +handle_eeg_samples(samples)
        +handle_mental_state(payload)
        +handle_artifact_event(payload)
        +handle_resistance(payload)
        +handle_battery(payload)
        +handle_headset_mode(payload)
        +handle_signal_quality(payload)
    }
    class HeadbandDriver {
        +fs: int
        +mode: contact or signal
        +emotions
        +connect()
        +switch_to_contact()
        +switch_to_signal()
        +start_calibration()
        +cancel_calibration()
        +take_samples()
        +take_pairs()
        +resistance_snapshot()
    }
    class RawRecorder {
        +path
        +count
        +write(volts_by_name)
        +close()
        +discard()
    }
    class SessionController {
        +start_session(participant_id)
        +stop_session()
        +discard_session()
        +save_session()
    }
    class Session {
        +state: idle, running, stopped, saved, discarded
        +recorded_samples
        +add_samples(samples)
    }
    class Headset {
        +connection_status
        +mode
        +channel_quality
        +resistance_ohm
        +battery_percent
        +build_status_summary()
    }
    class GamesController {
        +status()
        +play(game_id)
    }
    class FrontendController {
        +browsers
        +games
        +send_to_all_browsers(msg)
        +send_to_all_games(msg)
    }
    class FrontendMessages {
        +build_*_message()
    }

    FastAPI_app --> HeadsetService
    FastAPI_app --> SessionController
    FastAPI_app --> GamesController
    FastAPI_app --> FrontendController
    HeadsetService --> HeadbandDriver : owns
    HeadbandDriver --> RawRecorder : optional, EEG_RECORD_RAW=1
    HeadsetService --> Headset : updates
    HeadsetService --> FrontendController : sends via
    HeadsetService --> FrontendMessages : builds with
    HeadsetService ..> Session : reads is_recording
    SessionController --> Session : owns
    SessionController ..> HeadsetService : checks connected
```

## 6. Game input classes

Every game reads input through `ButtonInput`, so the keyboard and the headset use the same game code. `EEGArtifactButton` is implemented. The planned wink and clench inputs are not in the code.

```mermaid
classDiagram
    class ButtonInput {
        <<abstract>>
        +pressed(events) bool
    }
    class SpacebarButton {
        +pressed(events)
    }
    class UpButton
    class DownButton
    class LeftButton
    class RightButton
    class EEGArtifactButton {
        +pressed(events)
        -client: EEGClient
    }
    class EEGClient {
        +levels()
        +take_events()
        -queue
        -background thread
    }
    class StartScreen {
        +ready()
        +accept(pressed)
        +draw(screen)
    }
    class Game {
        <<one per game file>>
        +INSTRUCTIONS
        +intro: StartScreen
        +loop()
    }

    ButtonInput <|-- SpacebarButton
    ButtonInput <|-- UpButton
    ButtonInput <|-- DownButton
    ButtonInput <|-- LeftButton
    ButtonInput <|-- RightButton
    ButtonInput <|-- EEGArtifactButton
    EEGArtifactButton --> EEGClient
    Game --> ButtonInput : reads press
    Game --> StartScreen : first start
    Game --> EEGClient : levels, when EEG is used
```

## 7. Planned but not implemented

These appear in the earlier design (Portfolio II) and are not in the code. Either build them or remove them from the final design.

- Classifier: motor imagery or other mental-command classification (the ML pipeline in `ML-pipeline/` is offline analysis only).
- Input mapping screen and saved mappings.
- Session sidecar file with the event log and contact values (planned; see `docs/PROJECT_NOTES.md`).
- Wink and clench inputs (`EEGLWinkButton`, `EEGRWinkButton`, `EEGClenchButton`).
- Database (SQLite) and hosting (Vercel). Neither is used.
