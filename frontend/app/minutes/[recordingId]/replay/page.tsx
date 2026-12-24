import ClientPage from "./ClientPage";

export function generateStaticParams() { return [{ recordingId: "1" }]; }
export default function Page() { return <ClientPage />; }
