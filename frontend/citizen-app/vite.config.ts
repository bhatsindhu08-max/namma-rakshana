import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { loadEnv } from "vite";

function phoneDemoAccess() {
  const password = process.env.PHONE_DEMO_PASSWORD;
  return {
    name: "phone-demo-access",
    configureServer(server: { middlewares: { use: (handler: (req: any, res: any, next: () => void) => void) => void } }) {
      if (!password) return;
      const expected = `Basic ${Buffer.from(`demo:${password}`).toString("base64")}`;
      server.middlewares.use((request, response, next) => {
        const path = request.url?.split("?", 1)[0] ?? "";
        // Provider-facing endpoints validate their own signature/token in
        // FastAPI; the provider cannot use browser Basic Auth credentials.
        if (
          path.startsWith("/api/v1/media/")
          || path === "/api/v1/webhooks/twilio/status"
          || path === "/api/v1/webhooks/exotel/status"
          || path === "/api/v1/webhooks/exotel/announcement"
        ) {
          next();
          return;
        }
        if (request.headers.authorization === expected) {
          next();
          return;
        }
        response.statusCode = 401;
        response.setHeader("WWW-Authenticate", 'Basic realm="Namma Rakshane phone demo"');
        response.end("Enter the demo username and password to open this prototype.");
      });
    },
  };
}

function syntheticPhoneDemoGuard() {
  return {
    name: "synthetic-phone-demo-guard",
    configureServer(server: { middlewares: { use: (handler: (req: any, res: any, next: () => void) => void) => void } }) {
      if (process.env.SYNTHETIC_PHONE_DEMO !== "true") return;
      server.middlewares.use((request, response, next) => {
        const path = request.url?.split("?", 1)[0] ?? "";
        if (request.method === "GET" && path === "/") {
          response.statusCode = 302;
          response.setHeader("Location", "/recipient");
          response.end();
          return;
        }
        if (request.method === "POST" && path.startsWith("/api/v1/incidents")) {
          response.statusCode = 403;
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify({ detail: "This password-protected phone demo accepts synthetic sample data only." }));
          return;
        }
        next();
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  // Read only the demo recipient from the backend's root .env and inject just
  // that value. API and provider secrets remain on the server.
  const projectEnv = loadEnv(mode, resolve(process.cwd(), "../.."), "");
  const configuredDemoContact = projectEnv.DEMO_TEST_CONTACT?.trim() ?? "";
  const digits = configuredDemoContact.replace(/[\s()-]/g, "");
  const normalizedDemoContact = /^\d{10}$/.test(digits)
    ? `+91${digits}`
    : /^0\d{10}$/.test(digits)
      ? `+91${digits.slice(1)}`
      : digits;
  const safeDemoContact = /^\+[1-9][0-9]{7,14}$/.test(normalizedDemoContact)
    ? normalizedDemoContact
    : "";
  return {
    plugins: [react(), phoneDemoAccess(), syntheticPhoneDemoGuard()],
    define: {
      "import.meta.env.VITE_DEMO_CONTACT": JSON.stringify(safeDemoContact),
    },
    server: {
      host: "127.0.0.1",
      allowedHosts: [".trycloudflare.com"],
      hmr: process.env.PHONE_DEMO_PASSWORD ? false : undefined,
      proxy: {
        "/api": {
          target: process.env.CITIZEN_API_PROXY_TARGET?.trim() || "http://127.0.0.1:8000",
          changeOrigin: true,
        },
      },
    },
  };
});
