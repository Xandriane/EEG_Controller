/* Games page: one box per game, each with a Play button.
 *
 * Play asks the backend to start the game on this computer (POST /games/{id}/play).
 * The game opens in its own window and connects to the backend itself, so artifacts
 * reach it as the spacebar. The page polls GET /games while it's open, so the Play
 * buttons follow whether each game is running.
 */
(function (BCI) {
  'use strict';

  const { $, $$, toast } = BCI.ui;
  const store = BCI.store;
  const BASE_URL = 'http://127.0.0.1:8001';
  const POLL_MS = 2000;

  let root = null;
  let note = null;
  let pollTimer = null;
  let backendUp = false;
  let statuses = {};   // game id -> { ready, running, title }

  function renderNote() {
    if (!note) return;
    if (!backendUp) {
      note.textContent = 'The backend isn\'t running, so games can\'t be started. Start the backend, then reload.';
      return;
    }
    const { device } = store.state;
    if (device.status === 'connected' && device.mode === 'signal') {
      note.textContent = 'The headset is streaming, so artifacts will count as the spacebar.';
    } else {
      note.textContent = 'Artifacts need the headset streaming. Go to Electrode Contact Quality and press Continue to dashboard first. The spacebar works either way.';
    }
  }

  function renderButtons() {
    $$('[data-game-play]', root).forEach((button) => {
      const id = button.dataset.gamePlay;
      const game = statuses[id];
      if (!game) {
        // backend not reachable: keep the button off and its label as it is in the page
        button.disabled = true;
        return;
      }
      if (!game.ready) {
        button.disabled = true;
        button.textContent = 'Coming soon';
        return;
      }
      button.disabled = !backendUp || game.running;
      button.textContent = game.running ? 'Playing' : 'Play';
    });
  }

  function refresh() {
    return fetch(`${BASE_URL}/games`, { cache: 'no-store' })
      .then((res) => {
        if (!res.ok) throw new Error(`Backend responded with ${res.status}`);
        return res.json();
      })
      .then((body) => {
        backendUp = true;
        statuses = {};
        body.games.forEach((game) => { statuses[game.id] = game; });
      })
      .catch(() => {
        backendUp = false;
        statuses = {};
      })
      .then(() => {
        renderNote();
        renderButtons();
      });
  }

  function play(id) {
    fetch(`${BASE_URL}/games/${id}/play`, { method: 'POST' })
      .then(async (res) => {
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(body.detail || `Backend responded with ${res.status}`);
        toast(`${statuses[id] ? statuses[id].title : 'Game'} is starting.`, 'info');
      })
      .catch((err) => {
        toast(`Could not start the game. ${err.message}`, 'danger');
      })
      .then(refresh);
  }

  function onClick(event) {
    const button = event.target.closest('[data-game-play]');
    if (!button || button.disabled) return;
    play(button.dataset.gamePlay);
  }

  // Polls the backend only while the Games page is on screen
  function setActive(active) {
    if (active && pollTimer === null) {
      refresh();
      pollTimer = setInterval(refresh, POLL_MS);
    } else if (!active && pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function init() {
    root = $('#view-games');
    if (!root) return;
    note = $('[data-games-note]', root);
    root.addEventListener('click', onClick);
    store.subscribe(renderNote);
    renderNote();
  }

  BCI.games = { init, setActive };
})(window.BCI = window.BCI || {});
