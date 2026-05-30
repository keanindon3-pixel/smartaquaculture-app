(function () {
  const bannerId = "offline-banner";

  const ensureBanner = () => {
    let banner = document.getElementById(bannerId);
    if (banner) {
      return banner;
    }
    banner = document.createElement("div");
    banner.id = bannerId;
    banner.style.cssText = [
      "position:fixed",
      "left:12px",
      "right:12px",
      "bottom:12px",
      "padding:10px 12px",
      "background:#fff7ed",
      "color:#9a3412",
      "border:1px solid rgba(154,52,18,0.2)",
      "border-radius:10px",
      "font-size:12px",
      "font-family:Arial, sans-serif",
      "z-index:9999",
      "box-shadow:0 10px 24px rgba(0,0,0,0.12)",
      "display:none",
    ].join(";");
    document.body.appendChild(banner);
    return banner;
  };

  const updateBanner = () => {
    const banner = ensureBanner();
    const offline = !navigator.onLine;
    if (offline) {
      banner.textContent = "Offline mode: viewing cached data. Some actions will sync when online.";
      banner.style.display = "block";
    } else {
      banner.style.display = "none";
    }
  };

  const setupEvents = () => {
    window.addEventListener("online", updateBanner);
    window.addEventListener("offline", updateBanner);
    updateBanner();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setupEvents);
  } else {
    setupEvents();
  }

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {
        return;
      });
    });
  }
})();
