"use client";

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Bot, Send, Square, UserRound } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { translate, useLocale, type TranslationKey } from "@/lib/i18n";
import { createSSEParser, type Source } from "@/lib/sse";
import type { Turn } from "@/lib/types";
import { ErrorToast } from "@/components/ErrorToast";
import { KSelect } from "@/components/KSelect";
import { Markdown } from "@/components/Markdown";
import { PromptSuggestions } from "@/components/PromptSuggestions";
import { SourceDrawer } from "@/components/SourceDrawer";
import { StatusBadge } from "@/components/StatusBadge";
import { Stopwatch } from "@/components/Stopwatch";

type ChatTurn = Turn & { sources?: Source[] };

const providerKeys: Record<string, TranslationKey> = {
  provider_401: "provider401",
  provider_404: "provider404",
  provider_429: "provider429",
  session_limit: "late",
  daily_limit: "quota",
};

export function ChatView() {
  const locale = useLocale();
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<ChatTurn[]>([]);
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [activeSource, setActiveSource] = useState<Source | null>(null);
  const [highlightedSource, setHighlightedSource] = useState<number | null>(null);
  const [pending, setPending] = useState(false);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [latency, setLatency] = useState<number | null>(null);
  const [ttft, setTtft] = useState<number | null>(null);
  const [k, setK] = useState(4);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const answerRef = useRef("");
  const scrollRef = useRef<HTMLDivElement>(null);

  const friendly = (code: string, fallback: string) => {
    const key = providerKeys[code];
    return key ? translate(locale, key) : fallback || translate(locale, "streamFailed");
  };

  useEffect(() => {
    if (!answer || !pending) return;
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [answer, pending]);

  const openCitation = (n: number, from?: Source[]) => {
    const found = (from ?? sources).find((source) => source.n === n);
    if (found) setActiveSource(found);
  };

  const citationLabel = (n: number) => `${translate(locale, "sources")} ${n}`;

  const markdownProps = {
    onCitation: (n: number) => openCitation(n),
    onHighlight: setHighlightedSource,
    citationLabel,
  };

  const send = async () => {
    const text = question.trim();
    if (!text || pending) return;

    const prior: Turn[] = history.map(({ role, content }) => ({ role, content }));
    const userTurn: ChatTurn = { role: "user", content: text };
    setHistory([...history, userTurn].slice(-8));
    setQuestion("");
    setAnswer("");
    setSources([]);
    setActiveSource(null);
    setHighlightedSource(null);
    setError(null);
    setLatency(null);
    setTtft(null);
    setPending(true);
    setStartedAt(Date.now());
    answerRef.current = "";

    const controller = new AbortController();
    abortRef.current = controller;
    let completed = false;
    let firstToken = true;
    let measuredTtft: number | null = null;
    let finalSources: Source[] = [];

    try {
      const response = await api.chat({ question: text, history: prior, k }, controller.signal);
      const reader = response.body?.getReader();
      if (!reader) throw new Error(translate(locale, "streamFailed"));

      const decoder = new TextDecoder();
      const parser = createSSEParser((event, raw) => {
        const data = JSON.parse(raw) as Source[] | string | { latency_ms?: number; ttft_ms?: number; code?: string; message?: string };

        if (event === "sources") {
          finalSources = data as Source[];
          setSources(finalSources);
        } else if (event === "token") {
          if (firstToken) {
            measuredTtft = Date.now() - (startedAt ?? Date.now());
            setTtft(measuredTtft);
            firstToken = false;
          }
          answerRef.current += data as string;
          setAnswer(answerRef.current);
        } else if (event === "done") {
          const done = data as { latency_ms?: number; ttft_ms?: number };
          setLatency(done.latency_ms ?? null);
          setTtft(done.ttft_ms ?? measuredTtft);
          completed = true;
        } else if (event === "error") {
          const failure = data as { code?: string; message?: string };
          setError(friendly(failure.code ?? "", failure.message ?? ""));
        }
      });

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        parser(decoder.decode(value, { stream: true }));
      }
      parser(decoder.decode());

      if (completed && answerRef.current) {
        const assistantTurn: ChatTurn = {
          role: "assistant",
          content: answerRef.current,
          sources: finalSources,
        };
        setHistory([...history, userTurn, assistantTurn].slice(-8));
        setAnswer("");
      }
    } catch (caught) {
      if (controller.signal.aborted) {
        setError(null);
      } else if (caught instanceof ApiError) {
        setError(friendly(caught.code, caught.message));
      } else {
        setError(translate(locale, "streamFailed"));
      }
    } finally {
      abortRef.current = null;
      setPending(false);
      setStartedAt(null);
    }
  };

  const stop = () => abortRef.current?.abort();

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Escape" && pending) {
      event.preventDefault();
      stop();
      return;
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-slate-800 px-5 py-3">
        <div className="flex items-center gap-3">
          <StatusBadge status={pending ? "generating" : "ready"} locale={locale} />
          <span className="text-sm text-slate-300">{pending ? translate(locale, "thinking") : translate(locale, "ready")}</span>
        </div>
        <div className="flex items-center gap-3">
          <Stopwatch running={pending} startedAt={startedAt} />
          <details className="relative">
            <summary className="cursor-pointer list-none rounded-lg border border-slate-800 px-2 py-1 text-xs text-slate-400 transition hover:bg-slate-800 hover:text-slate-200">
              {translate(locale, "aboutAnswer")}
            </summary>
            <div className="absolute right-0 z-20 mt-2 w-60 space-y-3 rounded-xl border border-slate-700 bg-slate-900 p-3 text-xs shadow-xl">
              <KSelect value={k} onChange={setK} locale={locale} />
              <div className="flex items-center justify-between gap-3 text-slate-400">
                <span>{translate(locale, "firstToken")}</span>
                <span className="font-mono text-slate-300">{ttft === null ? "-" : `${ttft} ms`}</span>
              </div>
              <div className="flex items-center justify-between gap-3 text-slate-400">
                <span>{translate(locale, "totalTime")}</span>
                <span className="font-mono text-slate-300">{latency === null ? "-" : `${latency} ms`}</span>
              </div>
            </div>
          </details>
        </div>
      </div>

      <div ref={scrollRef} className="flex-1 space-y-6 overflow-auto px-5 py-6">
        {history.length === 0 && !answer && (
          <div className="mx-auto max-w-2xl rounded-2xl border border-slate-800 bg-slate-900/40 p-6">
            <div className="mb-4 flex items-center gap-3">
              <div className="grid h-10 w-10 place-items-center rounded-xl bg-cyan-500/15 text-cyan-300">
                <Bot size={20} />
              </div>
              <div>
                <p className="font-medium">{translate(locale, "appName")}</p>
                <p className="text-xs text-slate-400">{translate(locale, "questionPlaceholder")}</p>
              </div>
            </div>
            <PromptSuggestions locale={locale} onPick={setQuestion} />
          </div>
        )}

        {history.map((turn, index) => (
          <div key={`${index}-${turn.role}`} className={`flex gap-3 ${turn.role === "user" ? "justify-end" : "justify-start"}`}>
            {turn.role === "assistant" && (
              <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-cyan-500/15 text-cyan-300">
                <Bot size={16} />
              </div>
            )}
            <div
              className={`max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                turn.role === "user" ? "bg-cyan-500 text-[var(--accent-fg)]" : "border border-slate-800 bg-slate-900/70 text-slate-200"
              }`}
            >
              {turn.role === "assistant" ? (
                <Markdown
                  content={turn.content}
                  onCitation={(n) => openCitation(n, turn.sources)}
                  onHighlight={setHighlightedSource}
                  citationLabel={citationLabel}
                />
              ) : (
                turn.content
              )}
            </div>
            {turn.role === "user" && (
              <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-slate-800 text-slate-300">
                <UserRound size={16} />
              </div>
            )}
          </div>
        ))}

        {answer && (
          <div className="flex gap-3">
            <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-cyan-500/15 text-cyan-300">
              <Bot size={16} />
            </div>
            <div
              aria-live="polite"
              aria-busy={pending}
              className="max-w-[80%] rounded-2xl border border-slate-800 bg-slate-900/70 px-4 py-3 text-sm leading-relaxed text-slate-200"
            >
              <Markdown content={answer} {...markdownProps} />
              {pending && <span className="ml-1 inline-block h-4 w-1 bg-cyan-300 motion-safe:animate-pulse motion-reduce:opacity-70" />}
            </div>
          </div>
        )}

        {sources.length > 0 && (
          <div className="ml-11 flex flex-wrap gap-2">
            {sources.map((source) => (
              <button
                key={`${source.n}-${source.source}`}
                type="button"
                onClick={() => setActiveSource(source)}
                onMouseEnter={() => setHighlightedSource(source.n)}
                onMouseLeave={() => setHighlightedSource(null)}
                onFocus={() => setHighlightedSource(source.n)}
                onBlur={() => setHighlightedSource(null)}
                className={`rounded-full border px-3 py-1 text-xs transition ${
                  highlightedSource === source.n
                    ? "border-cyan-500/60 bg-cyan-500/10 text-cyan-200"
                    : "border-slate-800 bg-slate-900 text-slate-400 hover:border-cyan-500/40 hover:text-cyan-200"
                }`}
              >
                [{source.n}] {source.source} · {translate(locale, "page")} {source.page ?? "-"} · {source.score.toFixed(2)}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="border-t border-slate-800 p-4">
        <div className="mx-auto flex max-w-4xl items-end gap-2 rounded-2xl border border-slate-800 bg-slate-900 p-2">
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
            rows={2}
            aria-label={translate(locale, "question")}
            placeholder={translate(locale, "questionPlaceholder")}
            className="max-h-32 flex-1 resize-none bg-transparent px-3 py-2 text-sm placeholder:text-slate-500"
          />
          {pending ? (
            <button type="button" onClick={stop} className="rounded-xl bg-rose-500/15 p-3 text-rose-300 hover:bg-rose-500/25">
              <Square size={16} />
              <span className="sr-only">{translate(locale, "stop")}</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void send()}
              disabled={!question.trim()}
              className="rounded-xl bg-cyan-500 p-3 text-[var(--accent-fg)] transition hover:bg-cyan-400 disabled:opacity-40"
            >
              <Send size={16} />
              <span className="sr-only">{translate(locale, "send")}</span>
            </button>
          )}
        </div>
      </div>

      <SourceDrawer source={activeSource} onClose={() => setActiveSource(null)} />
      {error && <ErrorToast message={error} onClose={() => setError(null)} />}
    </div>
  );
}
