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
import OnCall from "./pages/OnCall";
import Teach, { TeachStart } from "./pages/Teach";
import Learning from "./pages/Learning";
import Login from "./pages/Login";
import Onboarding from "./pages/Onboarding";
import Landing from "./pages/Landing";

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
        <Route path="/oncall" element={<OnCall />} />
        <Route path="/teach" element={<TeachStart />} />
        <Route path="/teach/:sid" element={<Teach />} />
        <Route path="/learning" element={<Learning />} />
        <Route path="/login" element={<Login />} />
        <Route path="/onboarding" element={<Onboarding />} />
        <Route path="/welcome" element={<Landing />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>
);
