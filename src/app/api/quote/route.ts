import { getCloudflareContext } from "@opennextjs/cloudflare";
import { NextResponse } from "next/server";
import { z } from "zod";

import { canSendMail, sendToShop } from "@/lib/mailer";
import { renderQuoteEmail } from "@/lib/quote-email";
import { makeReference } from "@/lib/reference";
import { clientIp, isToken, safeFilename, uploadKey } from "@/lib/uploads";

export const dynamic = "force-dynamic";

// Rate limiting happens in worker.ts (the QUOTE_LIMITER binding), before the
// request reaches Next.js. Files arrive separately via PUT /api/upload; this
// route only receives the token that upload returned.

const lineSchema = z.object({
  label: z.string().max(120),
  value: z.string().max(240),
});

const schema = z.object({
  kind: z.enum(["3d", "print", "contact"]),
  locale: z.string().max(8),
  name: z.string().trim().min(1).max(120),
  email: z.string().trim().max(160).refine((v) => v === "" || /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v), "invalid email"),
  phone: z.string().trim().max(60),
  notes: z.string().trim().max(4000),
  total: z.coerce.number().min(0).max(10_000_000),
  lines: z.array(lineSchema).max(40),
  fileToken: z.string().max(64),
  fileName: z.string().max(160),
});

export async function POST(request: Request) {
  const { env } = await getCloudflareContext({ async: true });

  // Refuse rather than pretend. Without a mail provider nobody at the shop
  // would ever see the request, yet the customer would get a reference number.
  // A 503 makes the form fall back to "message us on LINE" instead.
  if (!canSendMail(env)) {
    console.error("[sixseven] quote refused: RESEND_API_KEY is not set");
    return NextResponse.json({ error: "Quote requests are not set up yet" }, { status: 503 });
  }

  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return NextResponse.json({ error: "Could not read the form" }, { status: 400 });
  }

  // Spam traps. Both answer with a plausible reference so a bot learns nothing,
  // but nothing is stored and no mail goes out.
  const honeypot = String(form.get("website") ?? "");
  const elapsed = Number(form.get("elapsed") ?? 0);
  if (honeypot.trim() !== "" || (Number.isFinite(elapsed) && elapsed > 0 && elapsed < 1500)) {
    return NextResponse.json({ reference: makeReference() });
  }

  let data: z.infer<typeof schema>;
  try {
    data = schema.parse({
      kind: form.get("kind"),
      locale: form.get("locale"),
      name: form.get("name"),
      email: form.get("email") ?? "",
      phone: form.get("phone") ?? "",
      notes: form.get("notes") ?? "",
      total: form.get("total"),
      lines: JSON.parse(String(form.get("lines") ?? "[]")),
      fileToken: form.get("fileToken") ?? "",
      fileName: form.get("fileName") ?? "",
    });
  } catch {
    return NextResponse.json({ error: "Invalid submission" }, { status: 422 });
  }

  if (!data.email && !data.phone) {
    return NextResponse.json({ error: "A contact method is required" }, { status: 422 });
  }

  const reference = makeReference();

  /* ---------------- the uploaded file, if there is one ---------------- */
  let file: { url: string; name: string; sizeBytes: number } | null = null;

  if (data.fileToken) {
    // Never trust the client's word that an upload exists: check R2.
    const head =
      isToken(data.fileToken) && data.fileName === safeFilename(data.fileName) && env.UPLOADS
        ? await env.UPLOADS.head(uploadKey(data.fileToken, data.fileName))
        : null;
    if (!head) {
      return NextResponse.json({ error: "Uploaded file not found" }, { status: 422 });
    }

    const origin = new URL(request.url).origin;
    file = {
      url: `${origin}/api/files/${data.fileToken}/${encodeURIComponent(data.fileName)}`,
      name: head.customMetadata?.originalName || data.fileName,
      sizeBytes: head.size,
    };
  }

  /* ---------------- tell the shop ---------------- */
  const payload = {
    reference,
    kind: data.kind,
    locale: data.locale,
    name: data.name,
    email: data.email,
    phone: data.phone,
    notes: data.notes,
    total: data.total,
    lines: data.lines,
    fileUrl: file?.url,
    fileName: file?.name,
    fileSizeMb: file ? (file.sizeBytes / (1024 * 1024)).toFixed(2) : undefined,
    receivedAt: new Date().toISOString(),
    ip: clientIp(request),
  };

  // A copy in R2 first, so even a failed email leaves a record of the order.
  // The bucket is private; the record holds customer contact details.
  try {
    await env.UPLOADS?.put(`requests/${reference}.json`, JSON.stringify(payload, null, 2), {
      httpMetadata: { contentType: "application/json" },
    });
  } catch (error) {
    console.error(`[sixseven] ${reference} could not be saved to R2:`, error);
  }

  const result = await sendToShop(
    { ...renderQuoteEmail(payload), replyTo: data.email || undefined },
    env,
  );

  if (!result.delivered) {
    // Tell the customer, so they retry or use LINE instead of waiting for a
    // reply that will never come.
    console.error(`[sixseven] ${reference} was not emailed: ${result.error}`);
    return NextResponse.json({ error: "Could not send the request" }, { status: 502 });
  }

  return NextResponse.json({ reference });
}
