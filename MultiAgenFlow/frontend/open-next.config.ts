import { defineCloudflareConfig } from "@opennextjs/cloudflare";

export default defineCloudflareConfig({
  // Default OpenNext Cloudflare configuration.
  // Optional R2 incremental cache can be added later by binding NEXT_INC_CACHE_R2_BUCKET.
});
