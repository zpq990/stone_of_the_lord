import {
  Bot,
  CalendarClock,
  NotebookPen,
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
  if (pathname.startsWith("/sales/cards/")) return "名片详情";
  if (pathname === "/sales/cards") return "客户名片";
  if (pathname.startsWith("/sales/visits/")) return "拜访详情";
  if (pathname === "/sales/visits") return "拜访计划";
  if (pathname === "/sales/records") return "拜访记录";
  if (pathname === "/settings") return "设置";
  return "Stone Agent";
}
