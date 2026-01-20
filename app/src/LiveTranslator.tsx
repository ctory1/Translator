import { useEffect, useRef, useState } from "react";

type TranslateBody = {
  text: string;
  source?: string;
  target?: string;
};

type Mode = "es-en" | "en-es-mx" | "en-es-ni";

export default function LiveTranslator() {
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const [mode, setMode] = useState<Mode>("es-en");


  // Simple debounce to avoid spamming the API while typing
  const debouncedInput = useDebounce(input, 350);

  useEffect(() => {
    const text = debouncedInput.trim();
    if (!text) {
      setOutput("");
      setError(null);
      controllerRef.current?.abort();
      return;
    }

    setLoading(true);
    setError(null);
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    const p =
      mode === "es-en"
        ? translate({ text, source: "es", target: "en" }, controller.signal)
        : mode === "en-es-mx"
        ? translateMx({ text }, controller.signal)
        : translateNi({ text }, controller.signal);

    p.then((t) => setOutput(t))
      .catch((e: any) => {
        if (e?.name === "AbortError") return; // user typed again
        const msg = typeof e?.message === "string" && e.message ? e.message : "Translation failed";
        setError(msg);
      })
      .finally(() => setLoading(false));
  }, [debouncedInput, mode]);


  const leftLabel = mode === "es-en" ? "Spanish (input)" : "English (input)";
  const rightLabel = mode === "es-en" ? "English (translation)" : mode === "en-es-mx" ? "Spanish (MX, formal)" : "Spanish (NI, formal)";
  const placeholder = mode === "es-en" ? "Empieza a escribir en español..." : "Start typing in English...";

  return (
    <div className="mx-auto max-w-3xl p-6">
      <h1 className="text-2xl font-bold mb-4">Live Text Translator</h1>

      <div className="mb-4 inline-flex rounded border overflow-hidden bg-white shadow-sm" role="group" aria-label="Translation direction">
        <button
          className={`px-3 py-1 text-sm transition-colors ${mode === "es-en" ? "bg-blue-600 text-white font-semibold ring-1 ring-inset ring-blue-600" : "bg-white text-gray-700 hover:bg-gray-50"}`}
          aria-pressed={mode === "es-en"}
          onClick={() => {
            setMode("es-en");
            setOutput("");
            setError(null);
          }}
        >
          ES → EN
        </button>
        <button
          className={`px-3 py-1 text-sm border-l transition-colors ${mode === "en-es-mx" ? "bg-blue-600 text-white font-semibold ring-1 ring-inset ring-blue-600" : "bg-white text-gray-700 hover:bg-gray-50"}`}
          aria-pressed={mode === "en-es-mx"}
          onClick={() => {
            setMode("en-es-mx");
            setOutput("");
            setError(null);
          }}
        >
          EN → ES (MX)
        </button>
      </div>

      <div className="mb-4 inline-flex rounded border overflow-hidden bg-white shadow-sm mt-2" role="group" aria-label="Translation direction (Nicaragua)">
        <button
          className={`px-3 py-1 text-sm transition-colors ${mode === "en-es-ni" ? "bg-blue-600 text-white font-semibold ring-1 ring-inset ring-blue-600" : "bg-white text-gray-700 hover:bg-gray-50"}`}
          aria-pressed={mode === "en-es-ni"}
          onClick={() => {
            setMode("en-es-ni");
            setOutput("");
            setError(null);
          }}
        >
          EN -&gt; ES (NI)
        </button>
      </div>

      {/* Voice input moved to its own section on the Live-Translation page */}

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">{leftLabel}</label>
          <textarea
            className="w-full h-40 resize-y rounded border p-3 outline-none focus:ring-2 focus:ring-blue-500"
            placeholder={placeholder}
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <p className="mt-1 text-xs text-gray-500">Auto-translates after a short pause.</p>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">{rightLabel}</label>
          <div className="min-h-[10rem] w-full rounded border p-3 bg-gray-50 whitespace-pre-wrap">
            {loading ? (
              <span className="text-gray-500">Translating…</span>
            ) : error ? (
              <span className="text-red-600">{error}</span>
            ) : (
              output || <span className="text-gray-400">Translation appears here</span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

const API_BASE = (import.meta as any).env?.VITE_API_BASE || "";

async function translate(body: TranslateBody, signal?: AbortSignal): Promise<string> {
  const resp = await fetch(`${API_BASE}/api/translate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) {
    // Try to extract structured error
    let message = `API error ${resp.status}`;
    try {
      const j = await resp.json();
      if (typeof j?.error === "string" && j.error) message = j.error;
    } catch (_) {
      // ignore
    }
    throw new Error(message);
  }
  const data = (await resp.json()) as { translated?: string };
  return data.translated ?? "";
}

async function translateMx(body: { text: string }, signal?: AbortSignal): Promise<string> {
  const resp = await fetch(`${API_BASE}/api/translate-mx`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) {
    let message = `API error ${resp.status}`;
    try {
      const j = await resp.json();
      if (typeof j?.error === "string" && j.error) message = j.error;
    } catch (_) {}
    throw new Error(message);
  }
  const data = (await resp.json()) as { translated?: string };
  return data.translated ?? "";
}

async function translateNi(body: { text: string }, signal?: AbortSignal): Promise<string> {
  const resp = await fetch(`${API_BASE}/api/translate-ni`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) {
    let message = `API error ${resp.status}`;
    try {
      const j = await resp.json();
      if (typeof j?.error === "string" && j.error) message = j.error;
    } catch (_) {}
    throw new Error(message);
  }
  const data = (await resp.json()) as { translated?: string };
  return data.translated ?? "";
}

function useDebounce<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);
  return debounced;
}
