import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// During development the API of a locally running bot is proxied, so no CORS setup is needed.
// Set WEB_UI_PORT if the bot does not listen on the default port 8080.
const botPort = process.env.WEB_UI_PORT ?? "8080";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": `http://127.0.0.1:${botPort}`,
    },
  },
});
