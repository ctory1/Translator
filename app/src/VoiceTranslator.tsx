import { useEffect, useMemo, useRef, useState } from "react";

type TranslateBody = { text: string; source?: string; target?: string };
type Mode = "es-en" | "en-es";
type SpanishVariant = "mx" | "ni";

type VoiceOption = { value: string; label: string };
type WordTx = { src: string; tgt: string };

const MODE_DEFAULT_LANG: Record<Mode, string> = {
  "es-en": "es-ES",
  "en-es": "en-US",
};

const MODE_DEBOUNCE_MS: Record<Mode, number> = {
  "es-en": 120,
  "en-es": 100,
};

const CHUNK_SIZE = 3;
const CHUNK_MAX_INFLIGHT = 2;
const SPANISH_RECOG_OPTIONS: VoiceOption[] = [
  { value: "es-ES", label: "Spanish (Spain)" },
  { value: "es-MX", label: "Spanish (Mexico)" },
  { value: "es-NI", label: "Spanish (Nicaragua)" },
  { value: "es-US", label: "Spanish (US)" },
  { value: "es-AR", label: "Spanish (Argentina)" },
  { value: "es-CO", label: "Spanish (Colombia)" },
];

const ENGLISH_RECOG_OPTIONS: VoiceOption[] = [
  { value: "en-US", label: "English (United States)" },
  { value: "en-GB", label: "English (United Kingdom)" },
  { value: "en-CA", label: "English (Canada)" },
  { value: "en-AU", label: "English (Australia)" },
];

const SPANISH_VARIANTS: { value: SpanishVariant; label: string }[] = [
  { value: "mx", label: "Spanish (Mexico, formal)" },
  { value: "ni", label: "Spanish (Nicaragua, formal)" },
];
const SPANISH_VARIANT_LABEL: Record<SpanishVariant, string> = {
  mx: "Spanish (Mexico, formal)",
  ni: "Spanish (Nicaragua, formal)",
};

const WORD_DELAY_MS = 0;
const MAX_WORD_INFLIGHT = 10;
const LIVE_TAIL_WORDS = 10;

export default function VoiceTranslator() {
  const [mode, setMode] = useState<Mode>("es-en");
  const [spanishVariant, setSpanishVariant] = useState<SpanishVariant>("mx");
  const [voiceLang, setVoiceLang] = useState(MODE_DEFAULT_LANG["es-en"]);
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [wordTranslations, setWordTranslations] = useState<WordTx[]>([]);
  const [chunkTranslations, setChunkTranslations] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const recogRef = useRef<any | null>(null);
  const recogFastRef = useRef<any | null>(null);
  const [listening, setListening] = useState(false);
  const [listeningLive, setListeningLive] = useState(false);
  const [interim, setInterim] = useState("");
  const wordInFlightRef = useRef<Set<number>>(new Set());
  const wordCtlRef = useRef<Map<number, AbortController>>(new Map());
  const wordDelayRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chunkCursorRef = useRef(0);
  const chunkInFlightCountRef = useRef(0);
  const chunkTranslationsRef = useRef<string[]>([]);
  const chunkCtlRef = useRef<Set<AbortController>>(new Set());

  const combinedRaw = input + (interim ? (input ? " " : "") + interim : "");
  const combined = combinedRaw.trim();
  const debouncedCombined = useDebounce(combined, MODE_DEBOUNCE_MS[mode]);
  const xlateCtlRef = useRef<AbortController | null>(null);
  const liveXlateCtlRef = useRef<AbortController | null>(null);
  const allWords = useMemo(() => combinedRaw.split(/\s+/).filter(Boolean), [combinedRaw]);

  const runFullTranslate = useMemo(() => {
    return (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) {
        setOutput("");
        setError(null);
        xlateCtlRef.current?.abort();
        return;
      }
      setLoading(true);
      setError(null);
      xlateCtlRef.current?.abort();
      const ctl = new AbortController();
      xlateCtlRef.current = ctl;
      const p =
        mode === "es-en"
          ? translate({ text: trimmed, source: "es", target: "en" as const }, ctl.signal)
          : translateSpanishVariant({ text: trimmed }, spanishVariant, ctl.signal);
      p.then((t) => setOutput(cleanTranslation(t)))
        .catch((e: any) => {
          if (e?.name === "AbortError") return;
          const msg = typeof e?.message === "string" && e.message ? e.message : "Translation failed";
          setError(msg);
        })
        .finally(() => setLoading(false));
    };
  }, [mode, spanishVariant]);

  useEffect(() => {
    runFullTranslate(debouncedCombined);
  }, [debouncedCombined, runFullTranslate]);

  useEffect(() => {
    if (!combinedRaw.trim()) return;
    if (!listening && !listeningLive) return;
    const liveTail = allWords.slice(-LIVE_TAIL_WORDS).join(" ");
    if (!liveTail.trim()) return;
    liveXlateCtlRef.current?.abort();
    const ctl = new AbortController();
    liveXlateCtlRef.current = ctl;
    const translator =
      mode === "es-en"
        ? (t: string, signal?: AbortSignal) => translate({ text: t, source: "es", target: "en" as const }, signal)
        : (t: string, signal?: AbortSignal) => translateQuickSpanish(t, signal);
    translator(liveTail, ctl.signal)
      .then((t) => setOutput(cleanTranslation(t)))
      .catch((e) => {
        if (e?.name === "AbortError") return;
      });
  }, [combinedRaw, allWords, listening, listeningLive, mode]);

  useEffect(() => {
    return () => {
      try {
        recogRef.current?.stop?.();
      } catch {}
      try {
        recogFastRef.current?.stop?.();
      } catch {}
      recogRef.current = null;
      recogFastRef.current = null;
      try {
        xlateCtlRef.current?.abort();
        liveXlateCtlRef.current?.abort();
        wordCtlRef.current.forEach((ctl) => ctl.abort());
        chunkCtlRef.current.forEach((ctl) => ctl.abort());
      } catch {}
      wordCtlRef.current.clear();
      chunkCtlRef.current.clear();
      wordInFlightRef.current.clear();
      if (wordDelayRef.current) clearTimeout(wordDelayRef.current);
      chunkCursorRef.current = 0;
      chunkInFlightCountRef.current = 0;
      chunkTranslationsRef.current = [];
      setChunkTranslations([]);
    };
  }, []);

  useEffect(() => {
    if (!allWords.length) {
      setWordTranslations([]);
      wordInFlightRef.current.clear();
      chunkCursorRef.current = 0;
      chunkInFlightCountRef.current = 0;
      chunkTranslationsRef.current = [];
      setChunkTranslations([]);
      chunkCtlRef.current.forEach((ctl) => ctl.abort());
      chunkCtlRef.current.clear();
      return;
    }
    setWordTranslations((prev) => {
      let next = prev;
      if (prev.length > allWords.length) next = prev.slice(0, allWords.length);
      const mismatch = next.findIndex((entry, idx) => !entry || entry.src !== allWords[idx]);
      if (mismatch >= 0) next = next.slice(0, mismatch);
      return next;
    });
  }, [allWords]);

  useEffect(() => {
    if (!listening && !listeningLive) {
      wordInFlightRef.current.clear();
      wordCtlRef.current.forEach((ctl) => ctl.abort());
      wordCtlRef.current.clear();
      chunkCursorRef.current = 0;
      chunkInFlightCountRef.current = 0;
      chunkTranslationsRef.current = [];
      setChunkTranslations([]);
      chunkCtlRef.current.forEach((ctl) => ctl.abort());
      chunkCtlRef.current.clear();
      return;
    }
    const startTranslate = (idx: number, word: string) => {
      const ctl = new AbortController();
      wordCtlRef.current.set(idx, ctl);
      wordInFlightRef.current.add(idx);
      const translateFn =
        mode === "es-en"
          ? (text: string, signal?: AbortSignal) => translate({ text, source: "es", target: "en" as const }, signal)
          : (text: string, signal?: AbortSignal) => translateQuickSpanish(text, signal);

      translateFn(word, ctl.signal)
        .then((t) => {
          setWordTranslations((prev) => {
            const next = [...prev];
            if (next.length <= idx) next.length = idx + 1;
            next[idx] = { src: word, tgt: cleanTranslation(t) };
            return next;
          });
          wordCtlRef.current.delete(idx);
          wordInFlightRef.current.delete(idx);
        })
        .catch((e: any) => {
          if (e?.name === "AbortError") return;
          wordCtlRef.current.delete(idx);
          wordInFlightRef.current.delete(idx);
        });
    };

    const kickoff = () => {
      const inflight = wordInFlightRef.current;
      for (let i = 0; i < allWords.length; i++) {
        if (inflight.size >= MAX_WORD_INFLIGHT) break;
        if (inflight.has(i)) continue;
        if (wordTranslations[i]) continue;
        const word = allWords[i];
        if (!word) continue;
        startTranslate(i, word);
      }
    };

    if (wordDelayRef.current) clearTimeout(wordDelayRef.current);
    wordDelayRef.current = setTimeout(kickoff, WORD_DELAY_MS);
  }, [allWords, wordTranslations.length, mode, spanishVariant, listening, listeningLive]);

  useEffect(() => {
    if (!listening && !listeningLive) return;
    const words = allWords;
    if (!words.length) return;

    const startNextChunk = () => {
      if (chunkInFlightCountRef.current >= CHUNK_MAX_INFLIGHT) return;
      if (chunkCursorRef.current >= words.length) return;
      const start = chunkCursorRef.current;
      const end = Math.min(start + CHUNK_SIZE, words.length);
      if (end <= start) return;
      const slice = words.slice(start, end).join(" ");
      chunkCursorRef.current = end;
      const ctl = new AbortController();
      chunkCtlRef.current.add(ctl);
      chunkInFlightCountRef.current += 1;
      const translator =
        mode === "es-en"
          ? (t: string, signal?: AbortSignal) => translate({ text: t, source: "es", target: "en" as const }, signal)
          : (t: string, signal?: AbortSignal) => translateQuickSpanish(t, signal);
      translator(slice, ctl.signal)
        .then((t) => {
          const cleaned = cleanTranslation(t);
          chunkTranslationsRef.current = [...chunkTranslationsRef.current, cleaned];
          setChunkTranslations(chunkTranslationsRef.current.slice());
          setOutput(chunkTranslationsRef.current.join(" "));
        })
        .catch((e: any) => {
          if (e?.name === "AbortError") return;
        })
        .finally(() => {
          chunkCtlRef.current.delete(ctl);
          chunkInFlightCountRef.current = Math.max(0, chunkInFlightCountRef.current - 1);
          startNextChunk();
        });
    };

    // kick off as many as allowed
    for (let i = chunkInFlightCountRef.current; i < CHUNK_MAX_INFLIGHT; i++) {
      startNextChunk();
    }
  }, [allWords, listening, listeningLive, mode, spanishVariant]);

  function handleModeChange(next: Mode) {
    if (next === mode) return;
    try {
      recogRef.current?.stop?.();
    } catch {}
    try {
      recogFastRef.current?.stop?.();
    } catch {}
    recogRef.current = null;
    recogFastRef.current = null;
    setListening(false);
    setListeningLive(false);
    setInterim("");
    setInput("");
    setOutput("");
    setError(null);
    xlateCtlRef.current?.abort();
    liveXlateCtlRef.current?.abort();
    setWordTranslations([]);
    chunkCursorRef.current = 0;
    chunkInFlightCountRef.current = 0;
    chunkTranslationsRef.current = [];
    setChunkTranslations([]);
    wordInFlightRef.current.clear();
    wordCtlRef.current.forEach((ctl) => ctl.abort());
    wordCtlRef.current.clear();
    if (wordDelayRef.current) clearTimeout(wordDelayRef.current);
    setMode(next);
    setVoiceLang(MODE_DEFAULT_LANG[next]);
    if (next === "en-es") setSpanishVariant("mx");
  }

  function startListening() {
    try {
      if (listeningLive) stopFastListening();
      const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
      if (!SR) {
        setError("Voice recognition not supported in this browser.");
        return;
      }
      const recog = new SR();
      const fallback = MODE_DEFAULT_LANG[mode];
      recog.lang = voiceLang || fallback;
      recog.continuous = true;
      recog.interimResults = true;
      recog.onstart = () => {
        setListening(true);
        setError(null);
      };
      recog.onerror = (e: any) => {
        const code = e?.error || "error";
        if (code === "not-allowed") {
          setError("Microphone permission denied. Allow mic access in your browser settings for this site.");
        } else if (code === "no-speech") {
          setError("No speech detected. Try again.");
        } else {
          setError("Voice recognition error");
        }
        setListening(false);
      };
      recog.onend = () => {
        setListening(false);
      };
      recog.onresult = (ev: any) => {
        let finalChunk = "";
        let interimChunk = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const res = ev.results[i];
          if (res.isFinal) finalChunk += res[0].transcript;
          else interimChunk += res[0].transcript;
        }
        if (finalChunk) {
          setInput((prev) => {
            const needsSpace = prev && !prev.endsWith(" ");
            const base = needsSpace ? `${prev} ` : prev;
            return dedupeText((base + finalChunk).trimStart());
          });
        }
        setInterim(interimChunk);
      };
      recogRef.current = recog;
      recog.start();
    } catch (e) {
      setError("Failed to start voice recognition");
      setListening(false);
    }
  }

  function stopListening() {
    try {
      recogRef.current?.stop?.();
    } catch {}
    setListening(false);
    liveXlateCtlRef.current?.abort();
    // Use only finalized text to avoid double-appending any partial/interim phrases.
    const finalText = dedupeText(input);
    setInput(finalText);
    setInterim("");
    if (finalText) runFullTranslate(finalText);
  }

  function startFastListening() {
    try {
      if (listening) stopListening();
      const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
      if (!SR) {
        setError("Voice recognition not supported in this browser.");
        return;
      }
      const recog = new SR();
      const fallback = MODE_DEFAULT_LANG[mode];
      recog.lang = voiceLang || fallback;
      recog.continuous = true;
      recog.interimResults = true;
      recog.onstart = () => {
        setListeningLive(true);
        setError(null);
      };
      recog.onerror = (e: any) => {
        const code = e?.error || "error";
        if (code === "not-allowed") {
          setError("Microphone permission denied. Allow mic access in your browser settings for this site.");
        } else if (code === "no-speech") {
          setError("No speech detected. Try again.");
        } else {
          setError("Voice recognition error");
        }
        setListeningLive(false);
      };
      recog.onend = () => {
        setListeningLive(false);
      };
      recog.onresult = (ev: any) => {
        let finalChunk = "";
        let interimChunk = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const res = ev.results[i];
          if (res.isFinal) finalChunk += res[0].transcript;
          else interimChunk += res[0].transcript;
        }
        if (finalChunk) {
          setInput((prev) => {
            const needsSpace = prev && !prev.endsWith(" ");
            const base = needsSpace ? `${prev} ` : prev;
            return dedupeText((base + finalChunk).trimStart());
          });
        }
        setInterim(interimChunk);
      };
      recogFastRef.current = recog;
      recog.start();
    } catch (e) {
      setError("Failed to start voice recognition");
      setListeningLive(false);
    }
  }

  function stopFastListening() {
    try {
      recogFastRef.current?.stop?.();
    } catch {}
    setListeningLive(false);
    liveXlateCtlRef.current?.abort();
    const finalText = dedupeText(input);
    setInput(finalText);
    setInterim("");
  }

  function handleRefresh() {
    setInput("");
    setInterim("");
    setOutput("");
    setError(null);
    xlateCtlRef.current?.abort();
    liveXlateCtlRef.current?.abort();
    setWordTranslations([]);
    chunkCursorRef.current = 0;
    chunkInFlightCountRef.current = 0;
    chunkTranslationsRef.current = [];
    setChunkTranslations([]);
    wordInFlightRef.current.clear();
    wordCtlRef.current.forEach((ctl) => ctl.abort());
    wordCtlRef.current.clear();
    if (wordDelayRef.current) clearTimeout(wordDelayRef.current);
  }

  const directionLabel =
    mode === "es-en" ? "ES -> EN" : `EN -> ES (${SPANISH_VARIANT_LABEL[spanishVariant]})`;
  const blurb =
    mode === "es-en"
      ? "Speak Spanish and get live English translation."
      : "Speak English and receive a formal Spanish translation.";
  const inputLabel = mode === "es-en" ? "Spanish (input)" : "English (input)";
  const outputLabel = mode === "es-en" ? "English (translation)" : SPANISH_VARIANT_LABEL[spanishVariant];
  const placeholder =
    mode === "es-en" ? "Speak or type Spanish here." : "Speak or type English here.";
  const voiceOptions = mode === "es-en" ? SPANISH_RECOG_OPTIONS : ENGLISH_RECOG_OPTIONS;
  const liveWordTranslation = useMemo(() => {
    if (!allWords.length) return "";
    if (chunkTranslations.length) return chunkTranslations.join(" ");
    const outputTokens = output ? output.split(/\s+/) : [];
    const outputStart = Math.max(0, allWords.length - outputTokens.length);
    const pieces: string[] = [];
    for (let i = 0; i < allWords.length; i++) {
      const entry = wordTranslations[i];
      if (entry?.tgt) {
        pieces.push(entry.tgt);
      } else if (i >= outputStart && outputTokens[i - outputStart]) {
        pieces.push(outputTokens[i - outputStart]);
      } else {
        pieces.push("...");
      }
    }
    return pieces.join(" ");
  }, [wordTranslations, allWords.length, output, chunkTranslations]);
  const translationToShow =
    listening || listeningLive || interim ? output || liveWordTranslation : output || liveWordTranslation;
  const hasSourceText = Boolean(combinedRaw.trim().length);
  const keepFinalOutput = output || liveWordTranslation;

  useEffect(() => {
    const anyWin = window as any;
    anyWin.voiceTranslatorCtl = {
      startListening,
      stopListening,
      startFastListening,
      stopFastListening
    };
    return () => {
      if (anyWin.voiceTranslatorCtl) delete anyWin.voiceTranslatorCtl;
    };
  }, []);

  useEffect(() => {
    if (!voiceOptions.some((opt) => opt.value === voiceLang)) {
      setVoiceLang(MODE_DEFAULT_LANG[mode]);
    }
  }, [mode, voiceLang, voiceOptions]);

  return (
    <div className="mx-auto max-w-3xl p-6 rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="mb-3 flex items-center justify-between gap-3 flex-wrap">
        <h3 className="text-xl font-semibold">Voice Translation ({directionLabel})</h3>
        <div className="flex items-center gap-3 flex-wrap">
          {mode === "en-es" && (
            <div className="flex items-center gap-2">
              <label className="text-sm text-gray-700">Spanish output:</label>
              <select
                className="border rounded px-2 py-1 text-sm bg-white"
                value={spanishVariant}
                onChange={(e) => {
                  setSpanishVariant(e.target.value as SpanishVariant);
                  setOutput("");
                  setWordTranslations([]);
                }}
              >
                {SPANISH_VARIANTS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="inline-flex rounded overflow-hidden bg-white shadow-sm" role="group" aria-label="Voice translation direction">
            <button
              className={`px-3 py-1 text-sm transition-colors border ${
                mode === "es-en"
                  ? "bg-blue-600 text-white font-semibold border-2 border-black ring-0"
                  : "bg-white text-gray-700 hover:bg-gray-50 border-gray-300"
            }`}
            aria-pressed={mode === "es-en"}
            onClick={() => handleModeChange("es-en")}
          >
            ES -{'>'} EN
          </button>
          <button
            className={`px-3 py-1 text-sm transition-colors border ${
              mode === "en-es"
                ? "bg-blue-600 text-white font-semibold border-2 border-black ring-0"
                : "bg-white text-gray-700 hover:bg-gray-50 border-gray-300"
            }`}
            aria-pressed={mode === "en-es"}
            onClick={() => handleModeChange("en-es")}
            >
              EN -{'>'} ES
            </button>
          </div>
        </div>
      </div>
      <p className="text-sm text-gray-600 mb-4">{blurb}</p>
      {mode === "en-es" && <div className="mb-1 text-xs text-gray-600">Uses your prior MX/NI logic; choose variant above.</div>}

      <div className="mb-4 flex items-center gap-3 flex-wrap">
        <label className="text-sm text-gray-700">Recognition language:</label>
        <select
          className="border rounded px-2 py-1 text-sm bg-white"
          value={voiceLang}
          onChange={(e) => setVoiceLang(e.target.value)}
        >
          {voiceOptions.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="px-3 py-1 text-sm rounded border border-gray-300 text-gray-800 bg-white hover:bg-gray-50"
          onClick={handleRefresh}
          title="Clear inputs and outputs"
        >
          Refresh (clear)
        </button>
        {!listening ? (
          <button className="px-3 py-1 text-sm rounded bg-blue-600 text-white hover:bg-blue-700" onClick={startListening}>
            Start Mic
          </button>
        ) : (
          <button className="px-3 py-1 text-sm rounded bg-amber-600 text-white hover:bg-amber-700" onClick={stopListening}>
            Pause Mic (translate)
          </button>
        )}
        {!listeningLive ? (
          <button className="px-3 py-1 text-sm rounded bg-green-600 text-white hover:bg-green-700" onClick={startFastListening}>
            Start Mic 2 (live)
          </button>
        ) : (
          <button className="px-3 py-1 text-sm rounded bg-amber-600 text-white hover:bg-amber-700" onClick={stopFastListening}>
            Pause Mic 2
          </button>
        )}
        <span className="text-xs text-gray-700">
          {listening ? "Listening (pause translates full segment)." : "Paused; click Start Mic to continue."}
          {" "}
          {listeningLive ? "Mic 2 live streaming translations." : "Mic 2 is paused."}
        </span>
      </div>

      {error && <div className="mb-3 text-sm text-red-600">{error}</div>}

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">{inputLabel}</label>
          <textarea
            className="w-full h-40 resize-y rounded border p-3 outline-none focus:ring-2 focus:ring-blue-500"
            placeholder={placeholder}
            value={listening || listeningLive ? combinedRaw : input}
            onChange={(e) => setInput(e.target.value)}
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">{outputLabel}</label>
          <div className="min-h-[10rem] w-full rounded border p-3 bg-gray-50 whitespace-pre-wrap">
            {translationToShow || keepFinalOutput || <span className="text-gray-400">Translation appears here</span>}
          </div>
          {listening && (
            <div className="mt-1 text-xs text-blue-600">
              {translationToShow
                ? "Live word-by-word preview."
                : hasSourceText
                ? "Listening... translating live."
                : "Listening... waiting for speech."}
            </div>
          )}
          {!listening && !translationToShow && hasSourceText && (
            <div className="mt-1 text-xs text-gray-500">Translating...</div>
          )}
          {loading && <div className="mt-1 text-xs text-gray-500">Updating.</div>}
        </div>
      </div>

      <p className="mt-3 text-xs text-gray-600">
        Tip: In Chrome, open <code>chrome://flags/#unsafely-treat-insecure-origin-as-secure</code>. Enable "Insecure origins treated as secure" and add your app's full address (include protocol and port), for example <code>http://10.100.2.107:3001</code>. Save and restart Chrome.
      </p>
    </div>
  );
}

const API_BASE = (import.meta as any).env?.VITE_API_BASE || "";

async function translateFormalSpanish(body: { text: string }, signal?: AbortSignal): Promise<string> {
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

async function translateNicaraguanSpanish(body: { text: string }, signal?: AbortSignal): Promise<string> {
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

function translateSpanishVariant(body: { text: string }, variant: SpanishVariant, signal?: AbortSignal) {
  return variant === "ni" ? translateNicaraguanSpanish(body, signal) : translateFormalSpanish(body, signal);
}

function translateQuickSpanish(text: string, signal?: AbortSignal) {
  return translate({ text, source: "en", target: "es" as const }, signal);
}

function cleanTranslation(text: string): string {
  const tokens = text.split(/\s+/);
  const cleaned: string[] = [];
  for (const token of tokens) {
    const norm = token.toLowerCase();
    const prev = cleaned[cleaned.length - 1];
    if (prev && norm === prev.toLowerCase()) continue;
    cleaned.push(token);
  }
  return cleaned.join(" ").trim();
}

function dedupeText(text: string): string {
  // Keep all words; only normalize whitespace so repeated words are not dropped.
  return text.replace(/\s+/g, " ").trim();
}

async function translate(body: TranslateBody, signal?: AbortSignal): Promise<string> {
  const resp = await fetch(`${API_BASE}/api/translate`, {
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
