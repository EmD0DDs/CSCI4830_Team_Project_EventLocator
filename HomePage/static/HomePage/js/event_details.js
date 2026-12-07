document.addEventListener('click', (event) => {
  const trigger = event.target.closest('[data-event-dialog]');
  if (!trigger) return;
  const dialog = document.getElementById(trigger.dataset.eventDialog);
  if (!dialog || typeof dialog.showModal !== 'function') return;
  event.preventDefault();
  if (!dialog.open) dialog.showModal();
});
