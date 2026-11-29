import { PublicSummary } from "../../../components/report-pages";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <PublicSummary id={(await params).id} />;
}
