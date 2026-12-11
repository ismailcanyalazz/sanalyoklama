(function () {
  function fnv1a(str, seed) {
    var h = seed >>> 0;
    for (var i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return ("00000000" + h.toString(16)).slice(-8);
  }

  function computeFingerprint() {
    var parts = [];
    try {
      parts.push(screen.width + "x" + screen.height + "x" + (screen.colorDepth || 0));
      parts.push(String(window.devicePixelRatio || 1));
      parts.push(navigator.platform || "");
      parts.push(String(navigator.hardwareConcurrency || ""));
      parts.push(String(navigator.maxTouchPoints || 0));
      parts.push(navigator.language || "");
      parts.push(Intl.DateTimeFormat().resolvedOptions().timeZone || "");
    } catch (e) {}

    try {
      var canvas = document.createElement("canvas");
      canvas.width = 240;
      canvas.height = 48;
      var ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.textBaseline = "top";
        ctx.font = "14px Arial, sans-serif";
        ctx.fillStyle = "#1a73e8";
        ctx.fillRect(10, 8, 60, 20);
        ctx.fillStyle = "#111";
        ctx.fillText("YoklamaCihazKilidi-2026", 4, 10);
        parts.push(canvas.toDataURL());
      }
    } catch (e) {}

    try {
      var glCanvas = document.createElement("canvas");
      var gl = glCanvas.getContext("webgl") || glCanvas.getContext("experimental-webgl");
      if (gl) {
        var dbg = gl.getExtension("WEBGL_debug_renderer_info");
        if (dbg) {
          parts.push(String(gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) || ""));
          parts.push(String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || ""));
        } else {
          parts.push(String(gl.getParameter(gl.RENDERER) || ""));
        }
      }
    } catch (e) {}

    var raw = parts.join("|");
    return (
      fnv1a(raw, 2166136261) +
      fnv1a(raw + "#1", 3735928559) +
      fnv1a(raw + "#2", 305419896) +
      fnv1a(raw + "#3", 2271560481)
    );
  }

  try {
    var key = "yoklama_device_id";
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
    var fpInput = document.getElementById("device_fp");
    if (fpInput) {
      fpInput.value = computeFingerprint();
    }
  } catch (e) {}
})();
