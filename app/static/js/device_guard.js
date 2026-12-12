/*
 * Yoklama formu için cihaz yardımcıları.
 *
 * 1) client_device_id: Sunucunun verdiği cihaz kimliği localStorage'da da
 *    saklanır. Çerez silinse bile localStorage'daki kimlik gönderilir ve
 *    sunucu telefonu yine tanır (bkz. services.bind_student_device).
 * 2) device_hint: Tarayıcıdan bağımsız donanım özellikleri (ekran, piksel
 *    oranı, dokunma noktası, çekirdek sayısı, saat dilimi). Aynı telefonun
 *    gizli sekmesi ya da ikinci tarayıcısı aynı değeri üretir; sunucu bunu
 *    yalnızca şüpheli ilk kayıtları görevliye işaretlemek için kullanır.
 */
(function () {
  var key = "yoklama_device_id";

  try {
    var input = document.getElementById("client_device_id");
    if (input) {
      var stored = window.localStorage.getItem(key);
      if (stored && stored.trim()) {
        input.value = stored.trim();
      } else if (input.value && input.value.trim()) {
        window.localStorage.setItem(key, input.value.trim());
      }
    }
  } catch (e) {}

  try {
    var hintInput = document.getElementById("device_hint");
    if (hintInput) {
      var s = window.screen || {};
      var w = s.width || 0;
      var h = s.height || 0;
      // Yön (dikey/yatay) farkı aynı telefonu farklı göstermesin
      var dims = Math.min(w, h) + "x" + Math.max(w, h);
      var tz = "";
      try {
        tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
      } catch (e) {}
      hintInput.value = [
        dims,
        Math.round((window.devicePixelRatio || 1) * 100) / 100,
        navigator.maxTouchPoints || 0,
        navigator.hardwareConcurrency || 0,
        tz
      ].join("|");
    }
  } catch (e) {}
})();
