import { notFound } from "next/navigation";
import { WorkspacePage } from "@/components/workspace";
import { modules, moduleTitle } from "@/lib/modules";

export function generateStaticParams() {
  return modules.filter((item) => item.path !== "/").map((item) => ({ module: item.path.slice(1) }));
}

export async function generateMetadata({ params }: { params: Promise<{ module: string }> }) {
  const { module } = await params;
  const item = modules.find(({ path }) => path === "/" + module);
  return item ? { title: moduleTitle(item) + " · SellerPilot AI" } : {};
}

export default async function ModulePage({ params }: { params: Promise<{ module: string }> }) {
  const { module } = await params;
  const path = "/" + module;
  if (!modules.some((item) => item.path === path)) notFound();
  return <WorkspacePage path={path} />;
}
