import { PortfolioView } from "@/components/PortfolioView";
import { getPortfolio } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const data = await getPortfolio();
  return <PortfolioView data={data} />;
}
