import { createRoot } from "react-dom/client";
import { BrowserRouter, Routes, Route } from "react-router";
import { lazy, Suspense } from "react";
import "./services/callback";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./styles/app.css";
import { App } from "./app/App";

const client = new QueryClient();
const Identity = lazy(() => import("./features/identity/Identity"));
createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <QueryClientProvider client={client}>
      <Routes>
        <Route
          path="/auth/*"
          element={
            <Suspense fallback={<main role="status">Opening account…</main>}>
              <Identity />
            </Suspense>
          }
        />
        <Route path="*" element={<App />} />
      </Routes>
    </QueryClientProvider>
  </BrowserRouter>,
);
