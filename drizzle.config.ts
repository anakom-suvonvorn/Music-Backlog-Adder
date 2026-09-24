import { defineConfig } from "drizzle-kit";

// Drizzle Studio config for browsing the app's SQLite database.
// Launch with:  npx drizzle-kit studio   (or the "Open DB Studio.bat" shortcut)
export default defineConfig({
  dialect: "sqlite",
  schema: "./drizzle/schema.ts",
  out: "./drizzle",
  dbCredentials: {
    url: "./data/backlog.db",
  },
});
