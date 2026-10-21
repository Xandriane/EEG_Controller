"""Input sources for single-button games.

Games only ask a ButtonInput "was the button pressed this frame?", so the
spacebar placeholder can later be swapped for an EEG event (e.g. a blink)
without touching any game code.
"""

import pygame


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

# TODO: class EEGBlinkButton(ButtonInput) - read the EEG stream and return True
# when a blink artifact is detected.
# TODO: class EEGLWinkButton(ButtonInput) - read the EEG stream and return True
# when a left wink artifact is detected.
# TODO: class EEGRWinkButton(ButtonInput) - read the EEG stream and return True
# when a right wink artifact is detected.
# TODO: class EEGClenchButton(ButtonInput) - read the EEG stream and return True
# when a jaw clench artifact is detected.