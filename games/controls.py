"""Input sources for single-button games.

Games only ask a ButtonInput "was the button pressed this frame?", so the
spacebar placeholder can be swapped for an EEG event (e.g. a blink)
without touching any game code.

Run a game with --eeg to use the headset, e.g.  py flappy_bird.py --eeg
Without it, the game uses the spacebar as before.
"""

import json
import queue
import sys
import threading
import time

import pygame

# where the backend sends artifact events to games (see backend/main.py)
GAMES_URL = "ws://127.0.0.1:8001/ws/games"
RECONNECT_SECONDS = 3


class ButtonInput:
    """Base class: one logical button."""

    def pressed(self, events):
        """Return True if the button was pressed (rising edge) this frame."""
        raise NotImplementedError


class SpacebarButton(ButtonInput):
    """Placeholder button: the spacebar."""

    def pressed(self, events):
        return any(e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE for e in events)

class UpButton(ButtonInput):
    """Placeholder button: the up arrow key."""

    def pressed(self, events):
        return any(e.type == pygame.KEYDOWN and e.key in (pygame.K_UP, pygame.K_w) for e in events)

class DownButton(ButtonInput):
    """Placeholder button: the down arrow key."""

    def pressed(self, events):
        return any(e.type == pygame.KEYDOWN and e.key in (pygame.K_DOWN, pygame.K_s) for e in events)

class RightButton(ButtonInput):
    """Placeholder button: the right arrow key."""

    def pressed(self, events):
        return any(e.type == pygame.KEYDOWN and e.key in (pygame.K_RIGHT, pygame.K_d) for e in events)

class LeftButton(ButtonInput):
    """Placeholder button: the left arrow key."""

    def pressed(self, events):
        return any(e.type == pygame.KEYDOWN and e.key in (pygame.K_LEFT, pygame.K_a) for e in events)


class EEGClient:
    """Listens to the backend for artifact events on a background thread.

    pygame runs on the main thread and can't wait on a network connection, so a
    background thread does the waiting and drops each event's label into a queue.
    The game then empties the queue once per frame with take_events().
    If the backend isn't running, it keeps retrying every few seconds.
    """

    def __init__(self, url=GAMES_URL):
        # imported here so the games still run with the keyboard without websockets installed
        from websockets.sync.client import connect
        self._connect = connect
        self.url = url
        self.events = queue.Queue()
        self.connected = False
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        warned = False
        while True:
            try:
                with self._connect(self.url) as ws:
                    self.connected = True
                    warned = False
                    print(f"Connected to the EEG backend at {self.url}", flush=True)
                    for text in ws:
                        self._handle(text)
            except Exception as error:
                # backend not running, or it went away. Say so once, not every retry
                if self.connected or not warned:
                    print(f"EEG backend not reachable ({error}). Retrying every {RECONNECT_SECONDS} s.", flush=True)
                    warned = True
            self.connected = False
            time.sleep(RECONNECT_SECONDS)

    def _handle(self, text):
        try:
            message = json.loads(text)
        except ValueError:
            return
        if message.get("type") == "artifact_event":
            label = message.get("payload", {}).get("label")
            if isinstance(label, str):
                self.events.put(label)

    def take_events(self):
        """Return every artifact label received since the last call, oldest first."""
        labels = []
        while True:
            try:
                labels.append(self.events.get_nowait())
            except queue.Empty:
                return labels


class EEGArtifactButton(ButtonInput):
    """Any artifact the EEG app detects counts as a press.

    Every label counts, both the catch-all "artifact" and specific ones like
    "clench" if they're added later. The spacebar still works too, as a backup
    if the headset misbehaves.
    Each button should have its own EEGClient, because take_events() empties the queue.
    """

    def __init__(self, client, backup=None):
        self.client = client
        self.backup = backup or SpacebarButton()

    def pressed(self, events):
        # several artifacts in one frame still count as one press
        eeg_pressed = len(self.client.take_events()) > 0
        return eeg_pressed or self.backup.pressed(events)


def use_eeg():
    """True when the game was started with --eeg."""
    return "--eeg" in sys.argv


def single_button():
    """The button for a single-button game: EEG artifacts with --eeg, otherwise the spacebar."""
    if use_eeg():
        return EEGArtifactButton(EEGClient())
    return SpacebarButton()