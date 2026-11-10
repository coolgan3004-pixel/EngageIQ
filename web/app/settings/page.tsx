import { SettingsView } from "@/components/SettingsView";
import { ApiError, getSettings } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  try {
    return <SettingsView data={await getSettings()} />;
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) {
      return <div className="panel muted">Settings are available to Engagement Managers and Admins.</div>;
    }
    throw err;
  }
}
