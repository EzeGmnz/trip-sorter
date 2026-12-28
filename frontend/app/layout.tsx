import type { Metadata, Viewport } from "next";
import { Suspense } from "react";
import { App } from "@/components/App";
import { Loading } from "@/components/States";
import "./globals.css";

export const metadata: Metadata = {
  title: "Trip Sorter",
  description: "Sort trip photos and videos together.",
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "Trip Sorter", statusBarStyle: "black-translucent" },
  formatDetection: { telephone: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#141414",
  colorScheme: "dark",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>
        <Suspense fallback={<Loading />}>
          <App>{children}</App>
        </Suspense>
      </body>
    </html>
  );
}
