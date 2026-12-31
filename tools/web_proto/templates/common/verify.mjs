// Standalone browser check of dist/. Build first, or use `npm run verify`.
import { fileURLToPath } from "node:url";
import { main } from "./scripts/verify_browser.mjs";

process.exitCode = await main(fileURLToPath(new URL(".", import.meta.url)));
