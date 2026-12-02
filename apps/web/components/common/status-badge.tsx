import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import {
  apiKeyStatusLabel,
  visitStatusLabel,
} from "@/lib/format";

const visitStyles: Record<string, string> = {
  planned:
    "border-transparent bg-amber-100 text-amber-900 dark:bg-amber-500/15 dark:text-amber-300",
  visited:
    "border-transparent bg-emerald-100 text-emerald-900 dark:bg-emerald-500/15 dark:text-emerald-300",
  cancelled:
    "border-transparent bg-muted text-muted-foreground",
};

const apiKeyStyles: Record<string, string> = {
  active:
    "border-transparent bg-emerald-100 text-emerald-900 dark:bg-emerald-500/15 dark:text-emerald-300",
  revoked:
    "border-transparent bg-destructive/10 text-destructive dark:bg-destructive/20",
  expired:
    "border-transparent bg-muted text-muted-foreground",
};

export function VisitStatusBadge({ status }: { status: string }) {
  return (
    <Badge className={cn(visitStyles[status] ?? "")}>
      {visitStatusLabel(status)}
    </Badge>
  );
}

export function ApiKeyStatusBadge({ status }: { status: string }) {
  return (
    <Badge className={cn(apiKeyStyles[status] ?? "")}>
      {apiKeyStatusLabel(status)}
    </Badge>
  );
}

export function SourceBadge({ source }: { source: string }) {
  return (
    <Badge variant="outline">{source === "ocr" ? "OCR" : "手动"}</Badge>
  );
}
