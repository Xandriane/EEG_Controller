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
# levels older than this are treated as missing, so a game doesn't keep acting on a stale reading
LEVELS_STALE_SECONDS = 2.0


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
        self._levels = None          # newest attention and relaxation from the backend
        self._levels_at = 0.0
        self._lock = threading.Lock()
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
        payload = message.get("payload", {})
        if message.get("type") == "levels":
            # attention and relaxation (0-100, relative to the calibration), about twice a second once streaming
            with self._lock:
                self._levels = payload
                self._levels_at = time.monotonic()
            return
        label = payload.get("label")
        if not isinstance(label, str):
            return
        if message.get("type") == "artifact_event" and payload.get("active", True):
            # an artifact started (active true, or an older message with no flag). Each start is one press
            self.events.put(label)

    def levels(self):
        """The newest levels, or None if nothing has arrived recently.

        A dict with calibrated (bool), attention and relaxation. Both levels are None until the calibration is done.
        """
        with self._lock:
            if self._levels is None or time.monotonic() - self._levels_at > LEVELS_STALE_SECONDS:
                return None
            return dict(self._levels)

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


def wants_quit(events):
    """True when the window is closed or Escape is pressed. Every game checks this, so Escape exits any game."""
    return any(e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE) for e in events)


# ---------------------------------------------------------------------------
# Window. Each game draws on a canvas of its own fixed size (its WIDTH x HEIGHT),
# and present() scales that canvas to fill the screen, keeping its shape.
# Games start full screen. Pass --windowed to get a larger window instead.
# ---------------------------------------------------------------------------
_window = None
_canvas = None


def open_game_window(width, height, caption):
    """Opens the game window and returns the canvas to draw on."""
    global _window, _canvas
    pygame.init()
    pygame.display.set_caption(caption)
    if "--windowed" in sys.argv:
        _window = pygame.display.set_mode((width * 2, height * 2))
    else:
        info = pygame.display.Info()
        _window = pygame.display.set_mode((info.current_w, info.current_h), pygame.FULLSCREEN)
    _canvas = pygame.Surface((width, height))
    return _canvas


def present():
    """Scales the game canvas to fill the window, keeping its shape, and shows it. Call this instead of display.flip()."""
    window_w, window_h = _window.get_size()
    scale = min(window_w / _canvas.get_width(), window_h / _canvas.get_height())
    size = (int(_canvas.get_width() * scale), int(_canvas.get_height() * scale))
    # Nearest-neighbour scaling keeps edges sharp. Smooth scaling blends moving edges differently on each frame
    # when the scale is not a whole number (fullscreen), which shows up as shimmer on the pipes.
    scaled = pygame.transform.scale(_canvas, size)
    _window.fill((0, 0, 0))
    _window.blit(scaled, ((window_w - size[0]) // 2, (window_h - size[1]) // 2))
    pygame.display.flip()

# What the popup says. The same two lines suit every game that needs calibration.
CALIBRATION_LINES = [
    "Press Calibrate on the Focus card on the dashboard.",
    "Then sit still with your eyes open for about 35 seconds.",
]
_shade_cache = {}


def draw_calibration_popup(screen, title, title_font, text_font, lines=CALIBRATION_LINES):
    """A box in the middle of the screen saying calibration is needed, over a dimmed game.
    Draw it last, just before present()."""
    size = screen.get_size()
    if size not in _shade_cache:
        shade = pygame.Surface(size, pygame.SRCALPHA)
        shade.fill((0, 0, 0, 150))
        _shade_cache[size] = shade
    screen.blit(_shade_cache[size], (0, 0))

    box = pygame.Rect(0, 0, 640, 230)
    box.center = screen.get_rect().center
    pygame.draw.rect(screen, (30, 30, 45), box, border_radius=14)
    pygame.draw.rect(screen, (255, 200, 60), box, 4, border_radius=14)

    heading = title_font.render(title, True, (255, 200, 60))
    screen.blit(heading, heading.get_rect(center=(box.centerx, box.top + 42)))
    for i, line in enumerate(lines):
        text = text_font.render(line, True, (240, 240, 240))
        screen.blit(text, text.get_rect(center=(box.centerx, box.top + 100 + i * 34)))
