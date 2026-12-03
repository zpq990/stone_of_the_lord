import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { videoStatusLabel } from "@/lib/format";

const styles: Record<string, string> = {
  queued: "border-transparent bg-muted text-muted-foreground",
  running:
    "border-transparent bg-sky-100 text-sky-900 dark:bg-sky-500/15 dark:text-sky-300",
  completed:
    "border-transparent bg-emerald-100 text-emerald-900 dark:bg-emerald-500/15 dark:text-emerald-300",
  failed:
    "border-transparent bg-destructive/10 text-destructive dark:bg-destructive/20",
};

export function VideoStatusBadge({ status }: { status: string }) {
  return <Badge className={cn(styles[status] ?? "")}>{videoStatusLabel(status)}</Badge>;
}
