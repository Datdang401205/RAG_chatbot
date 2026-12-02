"use client";

import { useCallback, useEffect, useRef, useState, type ChangeEvent, type ReactNode } from "react";
import dynamic from "next/dynamic";
import { Activity, FileText, Info, RotateCcw, Trash2, UploadCloud } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { useHealthProfile } from "@/lib/health";
import { translate, useLocale } from "@/lib/i18n";
import type { DocumentOut, StatsOut } from "@/lib/types";
import { Dialog } from "@/components/Dialog";
import { ErrorToast } from "@/components/ErrorToast";
import { StatusBadge } from "@/components/StatusBadge";

const MarkdownDrawer = dynamic(
  () => import("@/components/MarkdownDrawer").then((module) => module.MarkdownDrawer),
  { ssr: false },
);

type Backend = "markitdown" | "llamaparse";
const activeStatuses = new Set(["uploaded", "parsing", "embedding"]);
const allowedExtensions = new Set([
  ".pdf", ".docx", ".pptx", ".xlsx", ".html", ".htm", ".csv", ".json", ".xml", ".md", ".txt",
]);

export function DocumentsView() {
  const locale = useLocale();
  const { isFree } = useHealthProfile();
  const [documents, setDocuments] = useState<DocumentOut[]>([]);
  const [stats, setStats] = useState<StatsOut | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [markdownDoc, setMarkdownDoc] = useState<DocumentOut | null>(null);
  const [reparseDoc, setReparseDoc] = useState<DocumentOut | null>(null);
  const [reparseBackend, setReparseBackend] = useState<Backend>("markitdown");
  const [parserDoc, setParserDoc] = useState<DocumentOut | null>(null);
  const [deleteDoc, setDeleteDoc] = useState<DocumentOut | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const fail = (caught: unknown) => {
    setNotice(null);
    setError(caught instanceof ApiError ? caught.message : translate(locale, "requestFailed"));
  };

  const succeed = (message: string) => {
    setError(null);
    setNotice(message);
  };

  const load = useCallback(async () => {
    try {
      const [list, summary] = await Promise.all([api.documents(), api.stats()]);
      setDocuments(list);
      setStats(summary);
      setLoaded(true);
    } catch (caught) {
      setNotice(null);
      setError(caught instanceof ApiError ? caught.message : translate(locale, "requestFailed"));
      setLoaded(true);
    }
  }, [locale]);

  const hasActive = documents.some((doc) => activeStatuses.has(doc.status));

  useEffect(() => {
    const initial = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(initial);
  }, [load]);

  useEffect(() => {
    if (!hasActive) return;
    const timer = window.setInterval(() => {
      void load();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hasActive, load]);

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    if (files.length === 0) return;
    if (files.some((file) => !allowedExtensions.has(`.${file.name.split(".").pop()?.toLowerCase()}`))) {
      setNotice(null);
      setError(translate(locale, "unsupportedFile"));
      if (fileRef.current) fileRef.current.value = "";
      return;
    }
    setUploading(true);
    setProgress(0);
    setError(null);
    setNotice(null);
    try {
      await api.uploadFiles(files, setProgress);
      await load();
    } catch (caught) {
      fail(caught);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const retry = async (id: string) => {
    try {
      await api.retryDocument(id);
      await load();
    } catch (caught) {
      fail(caught);
    }
  };

  const remove = async (doc: DocumentOut) => {
    if (doc.sample) return;
    try {
      await api.deleteDocument(doc.id);
      setDeleteDoc(null);
      await load();
      succeed(translate(locale, "status_deleted"));
    } catch (caught) {
      fail(caught);
    }
  };

  const reparse = async () => {
    if (!reparseDoc) return;
    if (isFree && reparseBackend === "llamaparse") return;
    try {
      await api.reparseDocument(reparseDoc.id, reparseBackend);
      setReparseDoc(null);
      await load();
      succeed(translate(locale, "reparseQueued"));
    } catch (caught) {
      fail(caught);
      setReparseDoc(null);
    }
  };

  return (
    <div className="mx-auto max-w-5xl p-5">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{translate(locale, "uploadTitle")}</h1>
          <p className="mt-1 text-xs text-slate-400">{translate(locale, "uploadFormats")}</p>
          <p className="mt-2 max-w-2xl rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs leading-relaxed text-amber-300">
            {translate(locale, "dataProcessingNotice")}
          </p>
          {isFree && (
            <p
              role="status"
              className="mt-2 flex max-w-2xl items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs leading-relaxed text-amber-300"
            >
              <Info size={14} className="mt-0.5 shrink-0" />
              {translate(locale, "freeUploadNotice")}
            </p>
          )}
        </div>
        <label className="cursor-pointer rounded-xl bg-cyan-500 px-4 py-2 text-sm font-medium text-[var(--accent-fg)] transition hover:bg-cyan-400 focus-within:ring-2 focus-within:ring-cyan-500 focus-within:ring-offset-2 focus-within:ring-offset-slate-950">
          {uploading ? `${translate(locale, "uploading")} ${progress}%` : translate(locale, "upload")}
          <input
            ref={fileRef}
            type="file"
            multiple
            className="sr-only"
            disabled={uploading}
            onChange={(event) => void upload(event)}
          />
        </label>
      </div>

      {uploading && (
        <div
          role="progressbar"
          aria-valuenow={progress}
          aria-valuemin={0}
          aria-valuemax={100}
          className="mb-5 h-1.5 overflow-hidden rounded-full bg-slate-800"
        >
          <div className="h-full bg-cyan-400 transition-all" style={{ width: `${progress}%` }} />
        </div>
      )}

      {stats && (
        <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-3">
          <StatCard icon={<Activity size={16} />} label={translate(locale, "documentsReady")} value={stats.documents_ready} />
          <StatCard icon={<UploadCloud size={16} />} label={translate(locale, "chunks")} value={stats.chunks} />
          <StatCard icon={<Activity size={16} />} label={translate(locale, "callsToday")} value={`${stats.calls_today}/${stats.call_limit}`} />
        </div>
      )}

      <div
        role="region"
        aria-label={translate(locale, "documents")}
        tabIndex={0}
        className="overflow-x-auto rounded-xl border border-slate-800"
      >
        <table className="w-full min-w-[36rem] text-left text-sm">
          <thead className="bg-slate-900/70 text-xs uppercase tracking-wide text-slate-400">
            <tr>
              <th className="px-4 py-3">{translate(locale, "file")}</th>
              <th className="px-4 py-3">{translate(locale, "status")}</th>
              <th className="px-4 py-3">{translate(locale, "pages")}</th>
              <th className="px-4 py-3">{translate(locale, "chunks")}</th>
              <th className="px-4 py-3 text-right">{translate(locale, "actions")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {documents.map((doc) => (
              <tr key={doc.id} className="hover:bg-slate-900/40">
                <td className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-medium text-slate-200">{doc.filename}</p>
                    {doc.sample && (
                      <span className="rounded-full bg-violet-500/15 px-2 py-0.5 text-[10px] font-medium text-violet-300">
                        {translate(locale, "sample")}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-400">{(doc.size_bytes / 1024 / 1024).toFixed(2)} MB</p>
                  {doc.error && <p className="mt-1 text-xs text-rose-300">{doc.error}</p>}
                </td>
                <td className="px-4 py-3"><StatusBadge status={doc.status} locale={locale} /></td>
                <td className="px-4 py-3 text-slate-300">{doc.n_pages ?? "-"}</td>
                <td className="px-4 py-3 text-slate-300">{doc.n_chunks ?? "-"}</td>
                <td className="px-4 py-3">
                  <div className="flex flex-wrap justify-end gap-2">
                    {doc.status === "ready" && (
                      <button
                        type="button"
                        onClick={() => setMarkdownDoc(doc)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-cyan-200"
                      >
                        <FileText size={14} />
                        {translate(locale, "markdown")}
                      </button>
                    )}
                    {doc.status !== "deleted" && doc.status !== "uploaded" && (
                      <button
                        type="button"
                        onClick={() => setParserDoc(doc)}
                        className="rounded-lg border border-slate-700 px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-cyan-200"
                      >
                        {translate(locale, "reparseWith")}
                      </button>
                    )}
                    {doc.status === "failed" && (
                      <button
                        type="button"
                        onClick={() => void retry(doc.id)}
                        className="rounded-lg border border-slate-700 p-2 text-slate-300 hover:bg-slate-800 hover:text-cyan-200"
                      >
                        <RotateCcw size={15} />
                        <span className="sr-only">{translate(locale, "retry")}</span>
                      </button>
                    )}
                    {!doc.sample && (
                      <button
                        type="button"
                        onClick={() => setDeleteDoc(doc)}
                        className="rounded-lg border border-slate-700 p-2 text-slate-300 hover:bg-rose-500/10 hover:text-rose-300"
                      >
                        <Trash2 size={15} />
                        <span className="sr-only">{translate(locale, "delete")}</span>
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {documents.length === 0 && (
          <div className="border-t border-slate-800 px-5 py-10 text-center">
            <UploadCloud size={22} className="mx-auto mb-3 text-slate-500" />
            <p className="text-sm text-slate-300">
              {translate(locale, loaded ? "noDocuments" : "loadingDocuments")}
            </p>
          </div>
        )}
      </div>

      <Dialog
        open={parserDoc !== null}
        onClose={() => setParserDoc(null)}
        label={translate(locale, "reparseWith")}
        className="fixed left-1/2 top-1/2 w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-xl border border-slate-700 bg-slate-900 p-5 shadow-2xl"
      >
        <h2 className="text-sm font-semibold text-slate-100">{translate(locale, "reparseWith")}</h2>
        <p className="mt-1 text-xs text-slate-400">{parserDoc?.filename}</p>
        <div className="mt-4 grid gap-2">
          <button
            type="button"
            onClick={() => {
              if (!parserDoc) return;
              setReparseDoc(parserDoc);
              setReparseBackend("markitdown");
              setParserDoc(null);
            }}
            className="rounded-lg border border-slate-700 px-3 py-2 text-left text-xs text-slate-200 hover:bg-slate-800"
          >
            {translate(locale, "reparseMarkitdown")}
          </button>
          {!isFree && (
            <button
              type="button"
              onClick={() => {
                if (!parserDoc) return;
                setReparseDoc(parserDoc);
                setReparseBackend("llamaparse");
                setParserDoc(null);
              }}
              className="rounded-lg border border-slate-700 px-3 py-2 text-left text-xs text-slate-200 hover:bg-slate-800"
            >
              {translate(locale, "reparseLlamaparse")}
            </button>
          )}
        </div>
      </Dialog>

      <Dialog
        open={deleteDoc !== null}
        onClose={() => setDeleteDoc(null)}
        label={translate(locale, "confirmDelete")}
        className="fixed left-1/2 top-1/2 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-xl border border-slate-700 bg-slate-900 p-5 shadow-2xl"
      >
        <h2 className="text-sm font-semibold text-slate-100">{translate(locale, "confirmDelete")}</h2>
        <p className="mt-2 text-xs text-slate-400">{deleteDoc?.filename}</p>
        <p className="mt-3 text-sm text-slate-300">{translate(locale, "confirmDeleteBody")}</p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setDeleteDoc(null)}
            className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800"
          >
            {translate(locale, "cancel")}
          </button>
          <button
            type="button"
            onClick={() => {
              if (deleteDoc && !deleteDoc.sample) void remove(deleteDoc);
            }}
            className="rounded-lg bg-rose-500 px-3 py-2 text-xs font-medium text-[var(--danger-fg)] hover:bg-rose-400"
          >
            {translate(locale, "delete")}
          </button>
        </div>
      </Dialog>

      <Dialog
        open={reparseDoc !== null}
        onClose={() => setReparseDoc(null)}
        label={translate(locale, "confirmReparse")}
        className="fixed left-1/2 top-1/2 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-xl border border-slate-700 bg-slate-900 p-5 shadow-2xl"
      >
        <h2 className="text-sm font-semibold text-slate-100">{translate(locale, "confirmReparse")}</h2>
        <p className="mt-2 text-xs text-slate-400">{reparseDoc?.filename}</p>
        <p className="mt-3 text-sm text-slate-300">
          {reparseBackend === "markitdown"
            ? translate(locale, "reparseMarkitdown")
            : translate(locale, "reparseLlamaparse")}
          {" — "}{translate(locale, "confirmReparseBody")}
        </p>
        {reparseBackend === "llamaparse" && (
          <p className="mt-2 text-xs text-amber-300">{translate(locale, "confirmReparseLlama")}</p>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setReparseDoc(null)}
            className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800"
          >
            {translate(locale, "cancel")}
          </button>
          <button
            type="button"
            onClick={() => void reparse()}
            className="rounded-lg bg-cyan-500 px-3 py-2 text-xs font-medium text-[var(--accent-fg)] hover:bg-cyan-400"
          >
            {translate(locale, "confirm")}
          </button>
        </div>
      </Dialog>

      <MarkdownDrawer
        key={markdownDoc?.id ?? "none"}
        doc={markdownDoc}
        onClose={() => setMarkdownDoc(null)}
      />
      {notice && <ErrorToast message={notice} onClose={() => setNotice(null)} tone="success" />}
      {error && <ErrorToast message={error} onClose={() => setError(null)} />}
    </div>
  );
}

function StatCard({ icon, label, value }: { icon: ReactNode; label: string; value: string | number }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
      <div className="flex items-center gap-2 text-xs text-slate-400">{icon}{label}</div>
      <p className="mt-2 text-lg font-semibold text-slate-100">{value}</p>
    </div>
  );
}
