import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ReadinessBanner } from "@/components/ReadinessBanner";
import "./globals.css";

export const metadata: Metadata = {
  title: "RAG Chatbot",
  description: "Document question answering with citations",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="vi" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: "try{var s=localStorage;document.documentElement.dataset.theme=s.getItem('rag_theme')==='light'?'light':'dark';document.documentElement.lang=s.getItem('rag_locale')==='en'?'en':'vi'}catch(e){}",
          }}
        />
      </head>
      <body className="antialiased">
        <ReadinessBanner />
        {children}
      </body>
    </html>
  );
}
