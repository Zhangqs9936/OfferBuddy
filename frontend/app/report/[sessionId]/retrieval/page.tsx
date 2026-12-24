import ClientPage from "./ClientPage";

export function generateStaticParams() {
  return [{ sessionId: "1" }, { sessionId: "2" }, { sessionId: "3" }];
}

export default function Page() { return <ClientPage />; }
