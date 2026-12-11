import {
  Bell, BookOpen, Bot, Boxes, BrainCircuit, ChartNoAxesCombined, Clock3, FileChartColumn,
  Gauge, LayoutDashboard, ListFilter, PackageSearch, Plug, Radar, Rocket, Search,
  Settings, ShieldCheck, Sparkles, Target, Tags, Wallet, Workflow,
} from "lucide-react";

export const groups: { label: string; icon: typeof LayoutDashboard; items: Omit<Module, "group">[] }[] = [
  { label: "Overview", icon: LayoutDashboard, items: [
    { path: "/dashboard", label: "Command Centre", title: "Business Command Centre", icon: LayoutDashboard },
  ] },
  { label: "Advertising", icon: Target, items: [
    { path: "/campaigns", label: "Campaign Manager", icon: Target },
    { path: "/autopilot", label: "AI AutoPilot", icon: Workflow },
    { path: "/campaign-launcher", label: "Campaign Launcher", icon: Rocket },
    { path: "/bid-optimizer", label: "Bid Optimizer", icon: Gauge, prerequisite: "Search term and bid history, backtesting, and proposal storage are required." },
    { path: "/budget-optimizer", label: "Budget Optimizer", icon: Wallet },
    { path: "/negative-keywords", label: "Negative Keywords", title: "Smart Negative Keyword Engine", icon: ListFilter },
    { path: "/dayparting", label: "Dayparting", icon: Clock3 },
  ] },
  { label: "Intelligence", icon: Radar, items: [
    { path: "/keywords", label: "Keyword Intelligence", icon: Search },
    { path: "/reverse-asin", label: "Reverse ASIN Research", icon: PackageSearch },
    { path: "/competitors", label: "Competitor Monitor", icon: Radar },
    { path: "/pricing", label: "Pricing Intelligence", icon: Tags },
    { path: "/marketing-cloud", label: "Amazon Marketing Cloud", icon: ChartNoAxesCombined },
  ] },
  { label: "Business Operations", icon: Boxes, items: [
    { path: "/listings", label: "Listing Builder", icon: BookOpen },
    { path: "/profit", label: "Profit Analytics", title: "Profit Intelligence", icon: ChartNoAxesCombined },
    { path: "/inventory", label: "Inventory Intelligence", icon: Boxes },
  ] },
  { label: "AI Assistant", icon: Bot, items: [
    { path: "/assistant", label: "AI Business Assistant", icon: Bot },
    { path: "/recommendations", label: "Recommendation Centre", icon: Sparkles },
  ] },
  { label: "Reports", icon: FileChartColumn, items: [
    { path: "/imports", label: "Import Centre", icon: FileChartColumn },
    { path: "/reports", label: "Reports & Notifications", icon: Bell },
    { path: "/report-builder", label: "AI Report Builder", icon: BrainCircuit },
  ] },
  { label: "Settings", icon: Settings, items: [
    { path: "/account", label: "Account Settings", icon: Settings },
    { path: "/integrations", label: "API Integration Centre", icon: Plug },
    { path: "/account-security", label: "Security & Audit Centre", icon: ShieldCheck },
  ] },
];

export type Module = {
  path: string;
  label: string;
  title?: string;
  icon: typeof LayoutDashboard;
  prerequisite?: string;
  group: string;
};

export const modules: Module[] = groups.flatMap(({ label, items }) => items.map((item) => ({ ...item, group: label })));

export function moduleTitle(module: Module) {
  return module.title ?? module.label;
}
