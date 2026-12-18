/**
 * Customer file uploads, stored in Cloudflare R2.
 *
 * Why this lives outside Next.js in production: the OpenNext adapter reads
 * every request body fully into memory before Next sees it, and a Worker has
 * 128 MB shared by every request in the isolate. A 100 MB STL would crash it.
 * So worker.ts answers /api/upload and /api/files/* itself, streaming bytes
 * between the browser and R2 without ever holding a whole file.
 *
 * The Next routes under src/app/api/upload and src/app/api/files call the same
 * functions so `next dev` keeps working; in production they are never reached.
 *
 * Only web-standard APIs here, so this runs in workerd and in Node alike.
 */

import { site } from "~/config/site";

/* ---------- the slice of the Workers runtime this file relies on ---------- */

export interface UploadObject {
  size: number;
  body: ReadableStream;
  customMetadata?: Record<string, string>;
}

export interface UploadBucket {
  put(
    key: string,
    value: ReadableStream | ArrayBuffer | string,
    options?: { httpMetadata?: { contentType?: string }; customMetadata?: Record<string, string> },
  ): Promise<unknown>;
  get(key: string): Promise<UploadObject | null>;
  head(key: string): Promise<{ size: number; customMetadata?: Record<string, string> } | null>;
}

export interface RateLimiter {
  limit(options: { key: string }): Promise<{ success: boolean }>;
}

export interface UploadEnv {
  UPLOADS?: UploadBucket;
  UPLOAD_LIMITER?: RateLimiter;
  QUOTE_LIMITER?: RateLimiter;
  RESEND_API_KEY?: string;
}

/* ---------------------------------- rules ---------------------------------- */

export const MAX_UPLOAD_BYTES = site.upload.maxFileSizeMb * 1024 * 1024;
const ALLOWED_EXTENSIONS: readonly string[] = [
  ...site.upload.model3dExtensions,
  ...site.upload.documentExtensions,
];
const TOKEN_PATTERN = /^[a-f0-9]{32}$/;

export function uploadKey(token: string, filename: string) {
  return `uploads/${token}/${filename}`;
}

export function isToken(value: string) {
  return TOKEN_PATTERN.test(value);
}

/** An unguessable 128-bit token. It is the only thing protecting a download link. */
export function makeToken(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * Reduce any client-supplied name to one safe path segment.
 * \p{M} matters: Thai tone marks and many vowels are combining marks, and
 * without it "โลโก้" would become "โลโก_".
 */
export function safeFilename(name: string): string {
  const base = name.normalize("NFC").split(/[\\/]/).pop() ?? "";
  const cleaned = base
    .replace(/[\u0000-\u001f]/g, "")
    .replace(/[^\p{L}\p{M}\p{N}._-]+/gu, "_")
    .replace(/^\.+/, "");
  return cleaned.slice(0, 120) || "upload.bin";
}

export function extensionOf(name: string) {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot).toLowerCase();
}

/** The visitor's IP. Cloudflare sets cf-connecting-ip and strips any spoofed copy. */
export function clientIp(request: Request): string {
  return (
    request.headers.get("cf-connecting-ip") ??
    request.headers.get("x-forwarded-for")?.split(",")[0].trim() ??
    "unknown"
  );
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

/** Passes when no limiter is bound (local dev); otherwise asks Cloudflare. */
export async function withinLimit(limiter: RateLimiter | undefined, key: string) {
  if (!limiter) return true;
  try {
    return (await limiter.limit({ key })).success;
  } catch {
    return true; // never turn a customer away because the limiter hiccuped
  }
}

/* ------------------------------ PUT /api/upload ----------------------------- */

/**
 * Body: the raw file bytes (not multipart). Query: ?name=<original filename>.
 * Content-Length is required, which is also what lets R2 accept the stream.
 *
 * `body` is the request stream in production. `next dev` passes an ArrayBuffer
 * because the local R2 emulator cannot take a stream of unknown length.
 */
export async function handleUpload(
  request: Request,
  env: UploadEnv,
  body: ReadableStream | ArrayBuffer | null = request.body,
): Promise<Response> {
  if (request.method !== "PUT") {
    return json({ error: "Method not allowed" }, 405);
  }

  // Refuse before reading a single byte if the quote could never be delivered.
  if (!env.UPLOADS || !env.RESEND_API_KEY) {
    return json({ error: "Uploads are not set up yet" }, 503);
  }

  if (!(await withinLimit(env.UPLOAD_LIMITER, `upload:${clientIp(request)}`))) {
    return json({ error: "Too many uploads, please wait a minute" }, 429);
  }

  const originalName = new URL(request.url).searchParams.get("name") ?? "";
  const filename = safeFilename(originalName);
  const extension = extensionOf(filename);
  if (!ALLOWED_EXTENSIONS.includes(extension)) {
    return json({ error: `File type ${extension || "(none)"} is not accepted` }, 415);
  }

  const length = Number(request.headers.get("content-length"));
  if (!Number.isFinite(length) || length <= 0) {
    return json({ error: "Content-Length is required" }, 411);
  }
  if (length > MAX_UPLOAD_BYTES) {
    return json({ error: "File is too large" }, 413);
  }
  if (!body) {
    return json({ error: "Empty upload" }, 400);
  }

  const token = makeToken();
  try {
    await env.UPLOADS.put(uploadKey(token, filename), body, {
      httpMetadata: { contentType: "application/octet-stream" },
      customMetadata: { originalName: originalName.slice(0, 200), uploadedAt: new Date().toISOString() },
    });
  } catch (error) {
    console.error("[sixseven] R2 upload failed:", error);
    return json({ error: "Could not store the file" }, 500);
  }

  return json({ token, name: filename, size: length });
}

/* ------------------------- GET /api/files/:token/:name ---------------------- */

/**
 * Streams a stored upload back to the shop. The link only ever appears in the
 * notification email; the 128-bit token is what makes it unguessable.
 */
export async function handleDownload(
  request: Request,
  env: UploadEnv,
  token: string,
  rawName: string,
): Promise<Response> {
  if (request.method !== "GET" && request.method !== "HEAD") {
    return json({ error: "Method not allowed" }, 405);
  }
  if (!env.UPLOADS) return json({ error: "Not found" }, 404);

  let name: string;
  try {
    name = decodeURIComponent(rawName);
  } catch {
    return json({ error: "Not found" }, 404);
  }

  // The stored name is always safeFilename() output, so anything else is a probe.
  if (!isToken(token) || name !== safeFilename(name)) {
    return json({ error: "Not found" }, 404);
  }

  const key = uploadKey(token, name);
  let body: ReadableStream | null = null;
  let size: number;
  if (request.method === "HEAD") {
    const meta = await env.UPLOADS.head(key);
    if (!meta) return json({ error: "Not found" }, 404);
    size = meta.size;
  } else {
    const object = await env.UPLOADS.get(key);
    if (!object) return json({ error: "Not found" }, 404);
    body = object.body;
    size = object.size;
  }

  // safeFilename() leaves only letters, digits, "._-", so swapping non-ASCII
  // letters for "_" gives a fallback that is safe inside the quotes.
  const asciiName = name.replace(/[^\x20-\x7e]/g, "_");

  return new Response(body, {
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Length": String(size),
      // RFC 6266: filename* keeps Thai names readable in the download dialog
      "Content-Disposition": `attachment; filename="${asciiName}"; filename*=UTF-8''${encodeURIComponent(name)}`,
      "Cache-Control": "private, no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Robots-Tag": "noindex, nofollow",
    },
  });
}

/** Matches /api/files/<token>/<name> and returns the two segments. */
export function matchDownloadPath(pathname: string): [string, string] | null {
  const match = /^\/api\/files\/([^/]+)\/([^/]+)$/.exec(pathname);
  return match ? [match[1], match[2]] : null;
}
