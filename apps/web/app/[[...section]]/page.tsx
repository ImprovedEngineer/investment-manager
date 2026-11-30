import { redirect } from "next/navigation";
import { Workspace } from "@/components/workspace";
export default async function Page({
  params,
}: {
  params: Promise<{ section?: string[] }>;
}) {
  const { section } = await params;
  if (section?.[0] === "activity") redirect("/history");
  if (
    section?.length &&
    (section.length !== 1 ||
      !["portfolio", "watchlist", "history"].includes(section[0]))
  )
    redirect("/");
  return <Workspace />;
}
