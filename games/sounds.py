"""Sound effects and background music for the games. The files live in games/audio/.

Call init() once after pygame.init(). Sound effects can overlap: each play() starts a new copy on a
free mixer channel, so a sound can start while another is still playing. Background music is a single
track that plays alongside them. If there is no audio device, or a file can't be loaded, the game
carries on without that sound.
"""

import array
import random
from pathlib import Path

import pygame

AUDIO_DIR = Path(__file__).resolve().parent / "audio"
FILES = {
    "start": "start.wav",
    "pop": "pop.wav",
    "jump": "jump.wav",
    "metronome": "metronome.mp3",
    "ding": "ding.mp3",
    "flappy_crash": "flappy_crash.wav",
    "balloon_inflate": "balloon_inflate.mp3",
    "balloon_deflate": "balloon_deflate.mp3",
}
CHANNELS = 16        # how many sound effects can play at once (pygame's default is 8)

_enabled = False
_cache = {}          # name -> loaded Sound, or None if the file couldn't be loaded
_loop_channel = None  # the channel the current loop is playing on
_loop_name = None     # which sound is looping, or None for silence
_noise_channel = None  # the channel the white noise is playing on, or None
_noise_sound = None    # the generated white noise, made the first time it's needed


def init():
    """Opens the audio device and sets how many sounds can overlap. Without a device, the games stay silent."""
    global _enabled
    try:
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        pygame.mixer.set_num_channels(CHANNELS)
        _enabled = True
    except pygame.error:
        _enabled = False


def _load(name):
    if name not in _cache:
        path = AUDIO_DIR / FILES[name]
        try:
            _cache[name] = pygame.mixer.Sound(str(path))
        except (OSError, pygame.error) as error:
            print(f"Could not load the sound {path}: {error}. The game will carry on without it.", flush=True)
            _cache[name] = None
    return _cache[name]


def play(name, volume=1.0):
    """Plays a named sound once, at a volume from 0.0 to 1.0. A second call starts a second copy alongside the first."""
    if not _enabled:
        return
    sound = _load(name)
    if sound is not None:
        sound.set_volume(max(0.0, min(1.0, volume)))
        sound.play()


def play_music(filename, loops=-1):
    """Plays a music file in the background (mp3 or wav). loops=-1 repeats until stop_music(); loops=0 plays it once.
    Sound effects still play over it."""
    if not _enabled:
        return
    path = AUDIO_DIR / filename
    try:
        pygame.mixer.music.load(str(path))
        pygame.mixer.music.play(loops=loops)
    except (OSError, pygame.error) as error:
        print(f"Could not play the music {path}: {error}. The game will carry on without it.", flush=True)


def stop_music():
    """Stops the background music, if it is playing."""
    if _enabled:
        pygame.mixer.music.stop()


def set_loop(name):
    """Keeps one sound looping: a name from FILES, or None for silence. Switching stops the old loop.
    Calling it again with the same name leaves the loop alone."""
    global _loop_channel, _loop_name
    if not _enabled or name == _loop_name:
        return
    if _loop_channel is not None:
        _loop_channel.stop()
        _loop_channel = None
    _loop_name = name
    if name is None:
        return
    sound = _load(name)
    if sound is not None:
        _loop_channel = sound.play(loops=-1)


def set_music_volume(volume):
    """Sets the background music volume, from 0.0 (silent) to 1.0 (full)."""
    if _enabled:
        pygame.mixer.music.set_volume(max(0.0, min(1.0, volume)))


def _make_noise():
    """Two seconds of white noise, generated in code, as a sound that loops."""
    _rate, _size, channels = pygame.mixer.get_init()
    data = array.array("h")
    for _ in range(2 * _rate * channels):
        data.append(random.randint(-8000, 8000))
    return pygame.mixer.Sound(buffer=data.tobytes())


def start_noise():
    """Starts the white noise looping. Calling it while it's already playing does nothing."""
    global _noise_channel, _noise_sound
    if not _enabled or _noise_channel is not None:
        return
    if _noise_sound is None:
        _noise_sound = _make_noise()
    _noise_channel = _noise_sound.play(loops=-1)


def set_noise_volume(volume):
    """Sets the white noise volume, from 0.0 (silent) to 1.0 (full). It has no effect until start_noise()."""
    if _noise_channel is not None:
        _noise_channel.set_volume(max(0.0, min(1.0, volume)))


def stop_noise():
    """Stops the white noise, if it is playing."""
    global _noise_channel
    if _noise_channel is not None:
        _noise_channel.stop()
        _noise_channel = None


def music_busy():
    """True while background music is still playing, so a game can wait for a clip to finish before the next one."""
    return _enabled and pygame.mixer.music.get_busy()
