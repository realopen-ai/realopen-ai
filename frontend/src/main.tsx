import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "./index.css";
import App from "./App";
import { AppDialogs } from "@/components/ui/AppDialogs";
import { shareSettings } from "@/lib/sharedSettings";
import { ErrorBoundary } from "@/components/ui/ErrorBoundary";

void shareSettings();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <ErrorBoundary size="app">
        <App />
      </ErrorBoundary>
      <AppDialogs />
    </BrowserRouter>
  </StrictMode>,
);
