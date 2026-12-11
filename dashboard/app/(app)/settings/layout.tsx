import { headers } from "next/headers";
import { SettingsTabs } from "@/components/settings-tabs";

export default async function SettingsLayout({ children }: { children: React.ReactNode }) {
  const user = (await headers()).get("x-foreman-user") ?? "";
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p>
            Signed in as {user}. Everyone who can sign in can change these, and every change is logged with who made it.
          </p>
        </div>
      </div>
      <SettingsTabs />
      <div className="settings-body">{children}</div>
    </div>
  );
}
