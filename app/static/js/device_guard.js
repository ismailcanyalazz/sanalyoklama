(function () {
  try {
    var key = "yoklama_device_id";
    var input = document.getElementById("client_device_id");
    if (!input) return;
    var stored = window.localStorage.getItem(key);
    if (stored && stored.trim()) {
      input.value = stored.trim();
    } else if (input.value && input.value.trim()) {
      window.localStorage.setItem(key, input.value.trim());
    }
  } catch (e) {}
})();
