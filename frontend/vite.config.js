import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/chat": "http://127.0.0.1:8000",
      "/staff/reviews": "http://127.0.0.1:8000",
      "/staff/notifications": "http://127.0.0.1:8000",
      "/staff/review": "http://127.0.0.1:8000",
      "/staff/stock": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
      "/inventory": "http://127.0.0.1:8000",
    },
  },
});