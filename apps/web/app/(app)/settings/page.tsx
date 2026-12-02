"use client";

import { PageHeader } from "@/components/common/page-header";
import { AccountPanel } from "@/components/settings/account-panel";
import { ApiKeysPanel } from "@/components/settings/api-keys-panel";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export default function SettingsPage() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="设置"
        description="管理账号安全与 CLI 使用的 API Key。"
      />
      <Tabs defaultValue="account" className="space-y-4">
        <TabsList>
          <TabsTrigger value="account">账号</TabsTrigger>
          <TabsTrigger value="apikeys">API Key</TabsTrigger>
        </TabsList>
        <TabsContent value="account">
          <AccountPanel />
        </TabsContent>
        <TabsContent value="apikeys">
          <ApiKeysPanel />
        </TabsContent>
      </Tabs>
    </div>
  );
}
