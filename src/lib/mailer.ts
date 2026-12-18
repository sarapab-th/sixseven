/**
 * How a quote request reaches the shop: an email sent through Resend.
 *
 * Resend is a plain HTTPS API, so it works inside a Cloudflare Worker (SMTP
 * libraries need raw sockets and do not). Set, as Worker secrets:
 *   RESEND_API_KEY  — from resend.com
 *   MAIL_TO         — where notifications go
 *   MAIL_FROM       — optional; a sender on a domain you verified in Resend.
 *                     Until then the default onboarding@resend.dev sender can
 *                     only deliver to the address you signed up to Resend with.
 *
 * The quote route also keeps a JSON copy of every request in R2, so a failed
 * email never means a lost order.
 */

import { site } from "~/config/site";

export interface MailMessage {
  subject: string;
  html: string;
  text: string;
  replyTo?: string;
}

export type MailResult = { delivered: true } | { delivered: false; error: string };

/**
 * Read from the Worker's env (secrets in production, .dev.vars locally), the
 * same place /api/upload looks, so the two can never disagree.
 */
export interface MailEnv {
  RESEND_API_KEY?: string;
  MAIL_TO?: string;
  MAIL_FROM?: string;
}

export function canSendMail(env: MailEnv): boolean {
  return Boolean(env.RESEND_API_KEY);
}

export async function sendToShop(message: MailMessage, env: MailEnv): Promise<MailResult> {
  const apiKey = env.RESEND_API_KEY;
  if (!apiKey) return { delivered: false, error: "RESEND_API_KEY is not set" };

  const from = env.MAIL_FROM || "SixSeven Website <onboarding@resend.dev>";
  const to = env.MAIL_TO || site.contact.orders;

  try {
    const response = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        from,
        to: [to],
        subject: message.subject,
        html: message.html,
        text: message.text,
        ...(message.replyTo ? { reply_to: message.replyTo } : {}),
      }),
    });

    if (response.ok) return { delivered: true };
    // Resend explains itself in the body (e.g. an unverified sender domain)
    const detail = (await response.text()).slice(0, 300);
    return { delivered: false, error: `Resend ${response.status}: ${detail}` };
  } catch (error) {
    return { delivered: false, error: String(error) };
  }
}
