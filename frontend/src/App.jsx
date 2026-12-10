import { Routes, Route } from "react-router-dom";
import CustomerChat from "./pages/CustomerChat.jsx";
import StaffPage from "./pages/StaffPage.jsx";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<CustomerChat />} />
      <Route path="/staff" element={<StaffPage />} />
    </Routes>
  );
}