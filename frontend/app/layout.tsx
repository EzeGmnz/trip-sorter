import type { Metadata, Viewport } from "next";
import { Suspense } from "react";
import { App } from "@/components/App";
import { Loading } from "@/components/States";
import "./globals.css";

export const metadata: Metadata = {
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
      <head>
        {/* Until a page says its own. In the metadata, Next would put it back at each link. */}
        <title>Trip Sorter</title>
      </head>
      <body>
        <Suspense fallback={<Loading />}>
          <App>{children}</App>
        </Suspense>
      </body>
    </html>
  );
}
