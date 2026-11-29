import { AppShell } from "@/components/AppShell";
import { AuthGuard } from "@/components/AuthGuard";
import { ChatView } from "@/components/ChatView";

export default function HomePage() {
  return (
    <AuthGuard>
      <AppShell>
        <ChatView />
      </AppShell>
    </AuthGuard>
  );
}
