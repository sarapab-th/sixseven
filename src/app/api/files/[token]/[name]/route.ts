import { getCloudflareContext } from "@opennextjs/cloudflare";
import { handleDownload } from "@/lib/uploads";

export const dynamic = "force-dynamic";

/**
 * Local development only — production downloads are answered by worker.ts,
 * which streams straight from R2. Same handler, same checks.
 */
export async function GET(
  request: Request,
  { params }: { params: Promise<{ token: string; name: string }> },
) {
  if (process.env.NODE_ENV === "production") {
    return Response.json({ error: "Not found" }, { status: 404 });
  }
  const { token, name } = await params;
  const { env } = await getCloudflareContext({ async: true });
  return handleDownload(request, env, token, name);
}
