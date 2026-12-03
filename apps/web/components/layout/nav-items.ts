import {
  Bot,
  CalendarClock,
  Clapperboard,
  FilePenLine,
  NotebookPen,
  Search,
  Settings,
  Users,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  exact?: boolean;
}

export interface NavSection {
  label: string;
  items: NavItem[];
}

export const NAV_SECTIONS: NavSection[] = [
  {
    label: "总览",
    items: [{ href: "/", label: "全局 Agent", icon: Bot, exact: true }],
  },
  {
    label: "销售 Agent",
    items: [
      { href: "/sales/cards", label: "客户名片", icon: Users },
      { href: "/sales/visits", label: "拜访计划", icon: CalendarClock },
      { href: "/sales/records", label: "拜访记录", icon: NotebookPen },
    ],
  },
  {
    label: "内容 Agent",
    items: [
      { href: "/research", label: "调研", icon: Search },
      { href: "/copywriting", label: "文案", icon: FilePenLine },
      { href: "/video", label: "视频", icon: Clapperboard },
    ],
  },
  {
    label: "系统",
    items: [{ href: "/settings", label: "设置", icon: Settings }],
  },
];

export function isNavActive(pathname: string, item: NavItem): boolean {
  if (item.exact) return pathname === item.href;
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

export function pageTitle(pathname: string): string {
  if (pathname === "/") return "全局 Agent";
  if (pathname.startsWith("/research/")) return "调研报告";
  if (pathname === "/research") return "调研 Agent";
  if (pathname.startsWith("/copywriting/")) return "文案详情";
  if (pathname === "/copywriting") return "文案 Agent";
  if (pathname.startsWith("/video/runs/")) return "编排任务详情";
  if (pathname === "/video/orchestrate") return "客户数据生成";
  if (pathname.startsWith("/video/")) return "视频任务详情";
  if (pathname === "/video") return "视频 Agent";
  if (pathname.startsWith("/sales/cards/")) return "名片详情";
  if (pathname === "/sales/cards") return "客户名片";
  if (pathname.startsWith("/sales/visits/")) return "拜访详情";
  if (pathname === "/sales/visits") return "拜访计划";
  if (pathname === "/sales/records") return "拜访记录";
  if (pathname === "/settings") return "设置";
  return "Stone Agent";
}
