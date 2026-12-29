import type { Metadata } from "next";
import "./styles.css";
export const metadata: Metadata = { title: "QueryPilot · AI data search", description: "Self-hosted AI search and reports for your application data" };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
