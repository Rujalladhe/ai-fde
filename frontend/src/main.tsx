import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./styles.css";
import Home from "./pages/Home";
import Meet from "./pages/Meet";
import Agent from "./pages/Agent";
import Expert from "./pages/Expert";
import Admin from "./pages/Admin";
import InvoiceFlow from "./pages/InvoiceFlow";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/meet/:sid" element={<Meet />} />
        <Route path="/agent/:sid" element={<Agent />} />
        <Route path="/expert/:qid" element={<Expert />} />
        <Route path="/admin" element={<Admin />} />
        <Route path="/app/*" element={<InvoiceFlow />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>
);
