import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import Notes from "./Notes";

const root = document.getElementById("root");
if (root) {
  ReactDOM.createRoot(root).render(
    <React.StrictMode>
      <Notes />
    </React.StrictMode>
  );
}
