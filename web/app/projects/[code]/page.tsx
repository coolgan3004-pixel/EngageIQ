import { notFound } from "next/navigation";

import { ProjectDetailView } from "@/components/ProjectDetailView";
import { ApiError, getProject } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function ProjectPage({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  try {
    const data = await getProject(decodeURIComponent(code));
    return <ProjectDetailView data={data} />;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) notFound();
    throw err;
  }
}
