import { defineCloudflareConfig } from "@opennextjs/cloudflare";
import staticAssetsIncrementalCache from "@opennextjs/cloudflare/overrides/incremental-cache/static-assets-incremental-cache";

// Every page is prerendered at build time and nothing revalidates, so the
// prerendered HTML can be served straight from Workers static assets.
// Switch to the R2 incremental cache if you ever add ISR or revalidate().
export default defineCloudflareConfig({
  incrementalCache: staticAssetsIncrementalCache,
});
