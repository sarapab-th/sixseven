import type { MetadataRoute } from "next";
import { site } from "~/config/site";

export default function robots(): MetadataRoute.Robots {
  // Temporary *.workers.dev address: keep every crawler out (see site.indexable)
  if (!site.indexable) {
    return { rules: [{ userAgent: "*", disallow: "/" }] };
  }

  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        // Uploaded customer files must never be indexed
        disallow: ["/api/"],
      },
    ],
    sitemap: `${site.url}/sitemap.xml`,
    host: site.url,
  };
}
