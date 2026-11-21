/* Small shared UI helpers: DOM lookup, escaping, toasts and confirmation dialogs. */
(function (BCI) {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (value) => String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);

  const pct = (value) => `${Math.round(value * 100)}%`;

  const timeOfDay = (ts) =>
    new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

  function toast(message, tone = 'info') {
    const container = $('#toasts');
    if (!container) return;
    const item = document.createElement('div');
    item.className = `toast toast--${tone}`;
    item.textContent = message;
    container.appendChild(item);
    setTimeout(() => {
      item.classList.add('is-leaving');
      setTimeout(() => item.remove(), 300);
    }, 3200);
  }

  // Resolves true if the user confirms, false if they cancel or press Escape.
  function confirm({ title, message, confirmLabel = 'Confirm', tone = 'primary' }) {
    return new Promise((resolve) => {
      const dialog = document.createElement('dialog');
      dialog.className = 'modal';
      dialog.setAttribute('aria-labelledby', 'modal-title');
      dialog.innerHTML = `
        <form method="dialog" class="modal__body">
          <h2 class="modal__title" id="modal-title">${esc(title)}</h2>
          <p class="modal__text">${esc(message)}</p>
          <div class="modal__actions">
            <button value="cancel" class="btn btn--ghost">Cancel</button>
            <button value="confirm" class="btn btn--${tone === 'danger' ? 'danger' : 'primary'}">${esc(confirmLabel)}</button>
          </div>
        </form>`;
      document.body.appendChild(dialog);
      dialog.addEventListener('close', () => {
        const ok = dialog.returnValue === 'confirm';
        dialog.remove();
        resolve(ok);
      });
      dialog.showModal();
      dialog.querySelector('button[value="cancel"]').focus();
    });
  }

  // Shows a dialog with one button per action. Resolves with the chosen action's value, or null if it was closed.
  // Dialogs queue, so two never sit on top of each other.
  let dialogQueue = Promise.resolve();

  function choose({ title, message, actions }) {
    const shown = dialogQueue.then(() => new Promise((resolve) => {
      const dialog = document.createElement('dialog');
      dialog.className = 'modal';
      dialog.setAttribute('aria-labelledby', 'modal-title');
      const buttons = actions
        .map((action, i) => `<button value="${i}" class="btn btn--${action.tone || 'primary'}">${esc(action.label)}</button>`)
        .join('');
      dialog.innerHTML = `
        <form method="dialog" class="modal__body">
          <h2 class="modal__title" id="modal-title">${esc(title)}</h2>
          <p class="modal__text">${esc(message)}</p>
          <div class="modal__actions">${buttons}</div>
        </form>`;
      document.body.appendChild(dialog);
      dialog.addEventListener('close', () => {
        // Escape leaves returnValue empty, which maps to no choice
        const index = dialog.returnValue === '' ? -1 : Number(dialog.returnValue);
        dialog.remove();
        resolve(actions[index] ? actions[index].value : null);
      });
      dialog.showModal();
      dialog.querySelector('.modal__actions button:last-child').focus();
    }));
    dialogQueue = shown.catch(() => {});
    return shown;
  }

  BCI.ui = { $, $$, esc, pct, timeOfDay, toast, confirm, choose };
})(window.BCI = window.BCI || {});
