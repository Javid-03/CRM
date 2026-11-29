if (location.hash.length > 1) {
  document.querySelector('input[name="token"]').value = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
}
