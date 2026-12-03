import subprocess
import sys
from pathlib import Path

# the games folder at the repo root, where each game script lives
GAMES_DIR: Path = Path(__file__).resolve().parents[2] / "games"

# Only these games can be started from the UI. The script name is fixed here, never taken from a request.
# "ready" games can be played now. The others are shown on the Games page but can't be started yet.
GAMES: dict[str, dict] = {
    "wall_dodge": {"title": "Wall Dodge", "script": "wall_dodge.py", "ready": True},
    "balloon_pop": {"title": "Balloon Pop!", "script": "balloon_pop.py", "ready": True},
    "flappy_bird": {"title": "Flappy Bird", "script": "flappy_bird.py", "ready": True},
    "relaxation_tree": {"title": "Relaxation Tree", "script": "relaxation_tree.py", "ready": True},
    "simon": {"title": "Simon's Music School", "script": "simon.py", "ready": True},
    "juggling_around": {"title": "Juggling Around!", "script": "juggling_around.py", "ready": True},
    "calm_down": {"title": "Calm Down!", "script": "calm_down.py", "ready": True},
}


class GamesController:
    """Starts games from the UI. Each game runs as its own pygame window on this computer.

    The game connects to /ws/games itself. With --eeg, an artifact counts as a spacebar press.
    """

    def __init__(self):
        self.processes: dict[str, subprocess.Popen] = {}

    def is_running(self, game_id: str) -> bool:
        process = self.processes.get(game_id)
        return process is not None and process.poll() is None

    def status(self) -> list[dict]:
        return [
            {"id": game_id, "title": game["title"], "ready": game["ready"], "running": self.is_running(game_id)}
            for game_id, game in GAMES.items()
        ]

    def play(self, game_id: str) -> dict:
        # the caller has already checked that game_id is known and the request came from this computer
        game = GAMES[game_id]
        if self.is_running(game_id):
            raise RuntimeError(f"{game['title']} is already running.")
        # --eeg makes the game use artifacts as the button (the spacebar still works too)
        self.processes[game_id] = subprocess.Popen(
            [sys.executable, game["script"], "--eeg"], cwd=GAMES_DIR)
        return {"ok": True, "id": game_id, "running": True}
