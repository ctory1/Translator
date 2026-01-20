import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import VoiceTranslator from "./VoiceTranslator.tsx";

const root = document.getElementById("voice-root");
if (root) {
  ReactDOM.createRoot(root).render(
    <React.StrictMode>
      <VoiceTranslator />
    </React.StrictMode>
  );
}

