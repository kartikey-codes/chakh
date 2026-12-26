import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    // Makes the site installable as an app on Android, iOS and desktop.
    VitePWA({
      disable: !!process.env.VITE_API_URL, // the phone app carries its own files
      registerType: "autoUpdate",
      manifest: {
        name: "Chakh",
        short_name: "Chakh",
        description: "Order food by asking for it",
        display: "standalone",
        background_color: "#ffffff",
        theme_color: "#ffffff",
        icons: [
          { src: "icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "icon-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      // Only the app's own files are kept offline. Carts and orders always come from the server.
      workbox: { globPatterns: ["**/*.{js,css,html,woff2,png}"], navigateFallbackDenylist: [/^\/(api|mcp|docs|healthz)/] },
    }),
  ],
  server: { proxy: { "/api": "http://localhost:8000" } },
});
