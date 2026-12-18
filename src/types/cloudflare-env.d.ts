import type { RateLimiter, UploadBucket } from "@/lib/uploads";

// The bindings and secrets this site adds on top of what OpenNext declares.
// Keep in step with wrangler.jsonc and the secrets listed in .env.example.
declare global {
  interface CloudflareEnv {
    UPLOADS?: UploadBucket;
    UPLOAD_LIMITER?: RateLimiter;
    QUOTE_LIMITER?: RateLimiter;
    RESEND_API_KEY?: string;
    MAIL_TO?: string;
    MAIL_FROM?: string;
  }
}

export {};
