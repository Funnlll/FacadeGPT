import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import AppShell from "./pages/AppShell.jsx";
import ProjectChatPage from "./pages/ProjectChatPage.jsx";
import ProjectPerformancePage from "./pages/ProjectPerformancePage.jsx";
import ProjectVisualPage from "./pages/ProjectVisualPage.jsx";
import LegacySchemeRedirect from "./pages/LegacySchemeRedirect.jsx";
import WorkspaceEntryPage from "./pages/WorkspaceEntryPage.jsx";
import "./styles.css";

document.documentElement.dataset.facadegptBuild = "agent-runtime-20261014";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<WorkspaceEntryPage />} />
          <Route path="/project/:id/chat" element={<ProjectChatPage />} />
          <Route path="/project/:id/results" element={<ProjectChatPage />} />
          <Route path="/project/:id/visuals" element={<ProjectVisualPage />} />
          <Route path="/project/:id/performance" element={<ProjectPerformancePage />} />
          <Route path="/scheme/:id" element={<LegacySchemeRedirect />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </React.StrictMode>
);
