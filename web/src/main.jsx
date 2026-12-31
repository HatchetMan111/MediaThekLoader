import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";

createRoot(document.getElementById("root")).render(<App />);

// Service Worker nur im Produktions-Build registrieren (HTTPS oder localhost).
// Im LAN-HTTP ist kein Secure Context – dann schlägt die Registrierung fehl
// und wird bewusst still übergangen; die App funktioniert trotzdem.
if ("serviceWorker" in navigator && import.meta.env.PROD) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
