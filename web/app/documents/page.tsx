import { AppShell } from "@/components/AppShell";
import { AuthGuard } from "@/components/AuthGuard";
import { DocumentsView } from "@/components/DocumentsView";

export default function DocumentsPage() {
  return (
    <AuthGuard>
      <AppShell>
        <DocumentsView />
      </AppShell>
    </AuthGuard>
  );
}
