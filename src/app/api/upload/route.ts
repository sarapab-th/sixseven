import { getCloudflareContext } from "@opennextjs/cloudflare";
import { handleUpload } from "@/lib/uploads";

export const dynamic = "force-dynamic";

/**
 * Local development only. In production worker.ts answers /api/upload before
 * Next.js is involved and streams the body to R2; reaching this route there
 * would mean buffering the whole file, so it refuses.
 */
export async function PUT(request: Request) {
  if (process.env.NODE_ENV === "production") {
    return Response.json({ error: "Not found" }, { status: 404 });
  }
  const { env } = await getCloudflareContext({ async: true });
  return handleUpload(request, env, await request.arrayBuffer());
}
