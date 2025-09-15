import React from "react";
import ReactDOM from "react-dom/client";
import LiveTranslator from "./LiveTranslator.tsx";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <LiveTranslator />
  </React.StrictMode>
);
