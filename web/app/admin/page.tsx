import { AdminView } from "@/components/AdminView";
import { ApiError, getAdminAccess } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function AdminPage() {
  try {
    return <AdminView initial={await getAdminAccess()} />;
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) {
      return <div className="panel muted">Only admins can manage users and access.</div>;
    }
    throw err;
  }
}
