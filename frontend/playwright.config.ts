import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL: process.env.SELLERPILOT_WEB_URL ?? "http://127.0.0.1:3000",
    ...(process.env.SELLERPILOT_E2E_STORAGE_STATE ? { storageState: process.env.SELLERPILOT_E2E_STORAGE_STATE } : {}),
    ...(process.env.SELLERPILOT_BROWSER_CHANNEL ? { channel: process.env.SELLERPILOT_BROWSER_CHANNEL } : {}),
  },
});
