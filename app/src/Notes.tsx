import { useEffect, useMemo, useRef, useState } from "react";

type Status = "idle" | "recording" | "paused";

export default function Notes() {
  const [status, setStatus] = useState<Status>("idle");
  const [transcript, setTranscript] = useState("");
  const [summary, setSummary] = useState("");
  const [summarizing, setSummarizing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  const recogRef = useRef<any | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startedAtRef = useRef<number | null>(null);

  const formattedElapsed = useMemo(() => {
    const sec = Math.max(0, elapsedSec);
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    const parts = [];
    if (h) parts.push(`${h}h`);
    if (m || h) parts.push(`${m}m`);
    parts.push(`${s}s`);
    return parts.join(" ");
  }, [elapsedSec]);

  useEffect(() => {
    return () => {
      try {
        recogRef.current?.stop?.();
      } catch {}
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, []);

  function appendChunk(chunk: string) {
    const clean = chunk.trim();
    if (!clean) return;
    setTranscript((prev) => {
      const normalizedPrev = prev.trim();
      if (normalizedPrev.toLowerCase().endsWith(clean.toLowerCase())) return normalizedPrev || "";
      return (normalizedPrev ? `${normalizedPrev} ` : "") + clean;
    });
  }

  function startRecording() {
    try {
      const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
      if (!SR) {
        setError("Voice recognition not supported in this browser.");
        return;
      }
      const recog = new SR();
      recog.continuous = true;
      recog.interimResults = true;
      recog.lang = "en-US";
      recog.onstart = () => {
        setStatus("recording");
        setError(null);
        startedAtRef.current = Date.now();
        setElapsedSec(0);
        if (timerRef.current) clearInterval(timerRef.current);
        timerRef.current = setInterval(() => {
          if (startedAtRef.current) {
            const diff = Math.floor((Date.now() - startedAtRef.current) / 1000);
            setElapsedSec(diff);
          }
        }, 1000);
      };
      recog.onresult = (ev: any) => {
        let finalChunk = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const res = ev.results[i];
          if (res.isFinal) finalChunk += res[0].transcript;
        }
        if (finalChunk) appendChunk(finalChunk);
      };
      recog.onerror = (e: any) => {
        const code = e?.error || "error";
        if (code === "not-allowed") setError("Microphone permission denied.");
        else setError("Voice recognition error.");
        stopRecording();
      };
      recog.onend = () => {
        setStatus("paused");
      };
      recogRef.current = recog;
      recog.start();
    } catch (e) {
      setError("Failed to start recording.");
      setStatus("idle");
    }
  }

  function stopRecording() {
    try {
      recogRef.current?.stop?.();
    } catch {}
    setStatus("paused");
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
    if (startedAtRef.current) {
      const diff = Math.floor((Date.now() - startedAtRef.current) / 1000);
      setElapsedSec(diff);
    }
    runSummary();
  }

  function downloadTxt() {
    const blob = new Blob([transcript || ""], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "transcript.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

function runSummary() {
  const text = transcript.trim();
  if (!text) {
    setSummary("No transcript available to summarize.");
    return;
  }

  setSummarizing(true);

  setTimeout(() => {
    // ---------------------------
    // 1. Split text into sentences
    // ---------------------------
    const rawSentences = text
      .split(/(?<=[.!?])\s+/)
      .map((s) => s.trim())
      .filter(Boolean);

    // If no punctuation-based sentences were found, or sentences are extremely long,
    // auto-chunk using commas and natural breaks.
    let processed = rawSentences;

    if (processed.length <= 1 || processed.every((s) => s.length > 200)) {
      processed = text
        .split(/[,;]/) // break on commas/semicolons
        .map((s) => s.trim())
        .filter((s) => s.length > 0);

      // If STILL only one chunk, try splitting every ~20 words as a fallback.
      if (processed.length <= 1) {
        const words = text.split(/\s+/);
        processed = [];
        for (let i = 0; i < words.length; i += 20) {
          processed.push(words.slice(i, i + 20).join(" "));
        }
      }
    }

    const safeSentences = processed.length ? processed : [text];

    // --------------------------------
    // 2. Build word-frequency map
    // --------------------------------
    const joined = safeSentences.join(" ");
    const words = joined
      .toLowerCase()
      .replace(/[^a-z0-9\s]/g, " ")
      .split(/\s+/)
      .filter(Boolean);

    const stop = new Set([
      "the","and","that","with","this","there","their","have","from","they","them",
      "were","been","will","would","should","could","about","because","what","when",
      "where","which","while","just","very","into","your","you","know","back","also",
      "like","really","then","more","only","ever","each","than","after","before",
      "again","we","our","us","was","are","for","but","she","he","him","her","his",
      "hers","said","had","has","its","something","thing","things","story","look",
      "looked","last","some","very","much","many","lots","good","great"
    ]);

    const freq: Record<string, number> = {};
    for (const w of words) {
      if (w.length < 4) continue;
      if (stop.has(w)) continue;
      freq[w] = (freq[w] || 0) + 1;
    }

    // We'll reuse this for summaries & takeaways
    const keywordList = Object.entries(freq)
      .sort((a, b) => b[1] - a[1])
      .map(([w]) => w)
      .filter((w) => w.length > 3);

    // ---------------------------------------
    // 3. Helpers
    // ---------------------------------------
    function isDialogue(s: string) {
      const t = s.trim();
      return t.startsWith("“") || t.startsWith('"') || /^[A-Za-z0-9_]+:/.test(t);
    }

    const insightWords = [
      "because","therefore","so that","in order","results","result","causes",
      "leads","stabilizes","prevents","ensures","allows","reveals","explains",
      "shows","indicates","means","depends","dependent","required","requires",
      "anchors","protects","preserve","preserves","consequence","consequences",
      "impact","impacts","effect","effects","risk","risks","danger","collapse",
      "failure","success","tradeoff","trade-offs","without","instead","priority",
      "priorities","alignment","misalignment","blocker","blocked","capacity"
    ];

    const strongWords = [
      "depends","anchor","anchors","risk","risks","danger","collapse","collapsed",
      "decide","decides","decided","decision","choose","chose","chosen","agreed",
      "agreement","must","need","needs","critical","key","important","prevent",
      "prevents","avoid","avoids","ensures","allows","outcome","outcomes",
      "plan","planned","strategy","strategic","priority","prioritized","blocker",
      "blocked","commit","committed"
    ];

    function ideaScore(s: string): number {
      const lower = s.toLowerCase();
      let score = 0;

      for (const w of insightWords) {
        if (lower.includes(w)) score += 2;
      }
      for (const w of strongWords) {
        if (lower.includes(w)) score += 2;
      }
      if (/if .* (will|would|could|might)/i.test(lower)) score += 4;

      return score;
    }

    function isImportantDialogue(s: string): boolean {
      if (!isDialogue(s)) return false;
      const lower = s.toLowerCase();
      if (ideaScore(s) > 0) return true;
      if (
        /\b(we|i|you)\b.*\b(will|must|should|need to|have to|going to|plan to|decided|agreed)\b/i.test(
          lower
        )
      ) {
        return true;
      }
      return false;
    }

    function isGoodForTakeaway(s: string) {
      if (s.length < 40) return false;
      if (s.split("\n").length > 1) return false;
      return true;
    }

    // ---------- DECISION DETECTION ----------
    function isDecision(s: string) {
      const lower = s.toLowerCase().trim();

      if (
        lower.includes("questioned") ||
        lower.includes("debated") ||
        lower.includes("discussed") ||
        lower.includes("argued") ||
        lower.includes("countered") ||
        lower.includes("pushed back") ||
        lower.includes("should have occurred")
      ) {
        return false;
      }

      if (/\bthe decision was\b/.test(lower)) return true;
      if (/\bwe (decided|agreed|chose)\b/.test(lower)) return true;
      if (
        /\bwe (will|are going to|plan to|intend to)\b.*\b(prioritize|focus on|create|establish|form|migrate|ship|launch|deliver|implement|invest|allocate)\b/.test(
          lower
        )
      ) {
        return true;
      }
      if (/\bmust be (elevated|prioritized|completed|migrated|addressed)\b/.test(lower))
        return true;
      if (
        /\bwill be (prioritized|migrated|established|created|implemented)\b/.test(lower)
      )
        return true;
      if (/\bnon-negotiable\b/.test(lower)) return true;

      return false;
    }

    // ---------- BLOCKER DETECTION ----------
    function isBlocker(s: string) {
      const lower = s.toLowerCase().trim();

      if (
        /^we need to\b/i.test(lower) ||
        /^our goal\b/i.test(lower) ||
        /^leadership highlighted\b/i.test(lower) ||
        /^final reminders\b/i.test(lower) ||
        /^reps were encouraged\b/i.test(lower) ||
        /^attention turned\b/i.test(lower)
      ) {
        return false;
      }

      return /\bblocked\b|\bstuck\b|\bcan't\b|\bcannot\b|\bnot able\b|\bwaiting on\b|\bwaiting for\b|\bbottleneck\b|\bunderstaffed\b|\bbacklog\b|\bbrittle\b|\bunscalable\b|\bdependency\b|\bdepends on\b|\brisk\b|\brisks\b|\bissue\b|\bproblem\b|\bdelay\b|\bdelays\b|\bfailing\b|\bfails\b/i.test(
        lower
      );
    }

    // ---------- ACTION ITEM DETECTION ----------
    function isActionItem(s: string) {
      const lower = s.toLowerCase().trim();

      if (
        // Narrative / meta / descriptions of conflict
        lower.includes("said") ||
        lower.includes("asked") ||
        lower.includes("told") ||
        lower.includes("argued") ||
        lower.includes("countered") ||
        lower.includes("pushed back") ||
        lower.includes("complained") ||
        lower.includes("corrected") ||
        lower.includes("interrupted") ||
        lower.includes("talked at once") ||
        lower.includes("glared") ||
        lower.includes("laughing") ||
        lower.includes("derailed") ||
        lower.includes("confusion") ||
        lower.includes("unclear") ||
        lower.includes("didn't know") ||
        lower.includes("wasn't sure") ||
        lower.includes("misunderstood") ||
        lower.includes("did not see") ||
        lower.includes("didn't receive") ||

        // Ownership confusion
        lower.includes("not sure who owns") ||
        lower.includes("unknown owner") ||
        lower.includes("no one knows") ||
        lower.includes("someone needs to") ||
        lower.includes("someone asked whether") ||
        lower.includes("someone suggested") ||
        lower.includes("proposal") ||
        lower.includes("proposed") ||
        lower.includes("suggestion") ||
        lower.includes("hypothetical") ||

        // classic "there was no ..." description → not an action
        /\bthere\s+(was|were)\s+no\b/i.test(lower) ||

        // “X suggested...” should NOT be treated as an action
        /\b(product|engineering|design|marketing|success|legal|infra|ops|security)\s+suggested\b/i.test(
          lower
        ) ||

        // Freeze date confusion / negotiation
        (lower.includes("freeze date") &&
          !lower.includes("will") &&
          !lower.includes("must") &&
          !lower.includes("plan to")) ||

        // conditional / hypothetical
        (lower.includes("if") && lower.includes("then")) ||
        lower.includes("would") ||
        lower.includes("could") ||
        lower.includes("might") ||
        lower.includes("depends on") ||

        // Don't double-count blockers or decisions as actions
        isBlocker(s) ||
        isDecision(s)
      ) {
        return false;
      }

      const hasFutureVerb =
        /\b(will|must|need to|should|plan to|going to|commit to|prepare|deliver|fix|update|create|implement|coordinate|schedule|review|investigate|complete|design|build|test|migrate|improve|write|document|hire|set up|establish)\b/i.test(
          lower
        );

      const hasOwner =
        /\b(team|engineering|product|design|data science|qa|customer success|success|legal|ops|security|infrastructure|infra|leadership|management|marketing)\b/i.test(
          lower
        );

      // Block purely past-tense descriptive lines
      if (/\bwas\b|\bwere\b|\bhad\b/.test(lower) && !/\bwill\b|\bmust\b|\bneed to\b|\bshould\b/i.test(lower)) {
        return false;
      }

      return hasFutureVerb && hasOwner;
    }

    function addUnique(list: string[], sentence: string) {
      if (!list.includes(sentence)) list.push(sentence);
    }

    // ------------------------------------------
    // 4. Score sentences
    // ------------------------------------------
    type ScoredSentence = {
      s: string;
      idx: number;
      base: number;
      idea: number;
      total: number;
    };

    const scored: ScoredSentence[] = safeSentences.map((s, idx) => {
      const tokens = s
        .toLowerCase()
        .replace(/[^a-z0-9\s]/g, " ")
        .split(/\s+/)
        .filter(Boolean);

      let base = 0;
      for (const t of tokens) {
        if (freq[t]) base += freq[t];
      }

      const idea = ideaScore(s);
      let total = base + idea * 3;

      if (isDialogue(s) && !isImportantDialogue(s)) total -= 1000;

      return { s, idx, base, idea, total };
    });

    scored.sort((a, b) => b.total - a.total || a.idx - b.idx);

    // ------------------------------------------
    // 5. Build concise summary
    // ------------------------------------------
    const MAX_SUMMARY_SENTENCES = 3;

    function compressSentence(str: string) {
      let t = str.trim();
      t = t.replace(/^[A-Z][A-Za-z0-9 _-]{0,40}[:\-]\s+/, ""); // remove "Bob:" style prefixes

      if (t.length > 260) {
        t = t.slice(0, 257).trimEnd() + "...";
      }

      return t;
    }

    const totalLength = text.length;
    let summaryBody = "";

    const isSingleLongSentence = safeSentences.length === 1 && totalLength > 200;

    if (isSingleLongSentence) {
      // Abstract summary for rambly one-sentence blobs (like your baking example)
      const mainTopic = keywordList[0] || "the topic";
      const extra = keywordList.slice(1, 5);

      const extra1 = extra.slice(0, 2).join(" and ");
      const extra2 = extra.slice(2, 4).join(" and ");

      const s1 = `This text is about ${mainTopic} and why it matters.`;
      const s2 = extra1 ? `It highlights ${extra1}.` : "";
      const s3 = extra2 ? `It also mentions ${extra2}.` : "";

      summaryBody = [s1, s2, s3].filter(Boolean).join(" ");
    } else {
      // Normal path: pick top 3 conceptual sentences
      let summaryPool = scored.filter((x) => x.idx !== 0);
      if (!summaryPool.length) summaryPool = scored;

      const picked = summaryPool.slice(0, MAX_SUMMARY_SENTENCES);

      const summarySentences = picked
        .map((x) => compressSentence(x.s))
        .filter((s) => s.length > 0);

      summaryBody = summarySentences.join(" ");
    }

    // ------------------------------------------
    // 6. SMART TAKEAWAYS
    // ------------------------------------------
    const MAX_TAKEAWAYS = 5;

    const summarySet = new Set(
      summaryBody
        .split(/(?<=[.!?])\s+/)
        .map((s) => s.trim())
        .filter(Boolean)
    );

    function isNarrativeSpeech(s: string) {
      const lower = s.toLowerCase();
      return (
        lower.includes("said") ||
        lower.includes("asked") ||
        lower.includes("replied") ||
        lower.includes("pushed back") ||
        lower.includes("argued") ||
        lower.includes("complained") ||
        lower.includes("shouted") ||
        lower.includes("yelled")
      );
    }

    let takeaways: string[];

    if (isSingleLongSentence) {
      // Abstract takeaways for rambly one-sentence input
      const topic = keywordList[0] || "the main topic";
      const extras = keywordList.slice(1, 6);

      const mainLine = `Main topic: ${topic}.`;
      const detailLine = extras.length
        ? `Important aspects mentioned include ${extras.join(", ")}.`
        : "";
      const natureLine = `Overall, the text informally describes the topic rather than listing clear decisions or action items.`;

      takeaways = [mainLine, detailLine, natureLine].filter(Boolean);
    } else {
      const candidates = scored
        .filter(
          (x) =>
            isGoodForTakeaway(x.s) &&
            x.idea > 0 &&
            !isDialogue(x.s) &&
            !/^we need to\b/i.test(x.s) &&
            !isNarrativeSpeech(x.s)
        )
        .map((x) => ({
          s: x.s,
          idx: x.idx,
          idea: x.idea,
          base: x.base
        }))
        .sort((a, b) => b.idea - a.idea || b.base - a.base);

      takeaways = candidates
        .filter((c) => !summarySet.has(c.s))
        .slice(0, MAX_TAKEAWAYS)
        .map((x) => x.s);

      if (!takeaways.length) {
        takeaways = candidates.slice(0, MAX_TAKEAWAYS).map((x) => x.s);
      }

      if (!takeaways.length) {
        takeaways = [
          "Key decisions, consequences, and relationships are discussed in this text."
        ];
      }
    }

    const takeawaySet = new Set(takeaways);
    const truncateForBullet = (s: string, maxLen = 220) => 
      s.length <= maxLen ? s : s.slice(0, maxLen - 3).trimEnd() + "...";

    takeaways = takeaways.map((t) => truncateForBullet(t));

    // ------------------------------------------
    // 7. Note-taking extras: decisions, actions, blockers
    // ------------------------------------------
    const decisions: string[] = [];
    const actions: string[] = [];
    let blockers: string[] = [];

    for (const s of safeSentences) {
      if (s.length < 20) continue;

      if (isDecision(s)) addUnique(decisions, s);
      if (isActionItem(s)) addUnique(actions, s);
      if (isBlocker(s)) addUnique(blockers, s);
    }

    blockers = blockers.filter((b) => !takeawaySet.has(b));

    const decisionsText =
      decisions.length ? decisions.map((s) => `- ${s}`).join("\n") : "- None detected.";

    const actionsText =
      actions.length ? actions.map((s) => `- ${s}`).join("\n") : "- None detected.";

    const blockersText =
      blockers.length ? blockers.map((s) => `- ${s}`).join("\n") : "- None detected.";

    // ------------------------------------------
    // 8. Final combined summary text
    // ------------------------------------------
    const summaryText =
      `Summary\n\n${summaryBody}\n\n` +
      `Key takeaways:\n- ${takeaways.join("\n- ")}\n\n` +
      `Decisions:\n${decisionsText}\n\n` +
      `Action items:\n${actionsText}\n\n` +
      `Blockers / Risks:\n${blockersText}`;

    setSummary(summaryText);
    setSummarizing(false);
  }, 50);
}






  const recording = status === "recording";

  return (
    <div className="mx-auto max-w-3xl p-6 rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="mb-3 flex items-center justify-between gap-3 flex-wrap">
        <h3 className="text-xl font-semibold">Notes</h3>
        <div className="flex items-center gap-2">
          {!recording ? (
            <button className="px-3 py-1 text-sm rounded bg-blue-600 text-white hover:bg-blue-700" onClick={startRecording}>
              Start Recording
            </button>
          ) : (
            <button className="px-3 py-1 text-sm rounded bg-amber-600 text-white hover:bg-amber-700" onClick={stopRecording}>
              Stop Recording
            </button>
          )}
          <button
            className="px-3 py-1 text-sm rounded border border-gray-300 text-gray-800 bg-white hover:bg-gray-50"
            onClick={downloadTxt}
            disabled={!transcript}
          >
            Download .txt
          </button>
        </div>
      </div>

      <p className="text-sm text-gray-600 mb-3">Status: {recording ? "Recording..." : "Paused"} · Elapsed: {formattedElapsed}</p>
      {error && <div className="mb-3 text-sm text-red-600">{error}</div>}

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">Transcript (auto-appends)</label>
          <textarea
            className="w-full h-56 resize-y rounded border p-3 outline-none focus:ring-2 focus:ring-blue-500"
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
            placeholder="Recorded transcript appears here"
          />
          <p className="mt-1 text-xs text-gray-500">Speaking is captured continuously; stop to finalize and summarize.</p>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">Summarize</label>
          <div className="min-h-[14rem] w-full rounded border p-3 bg-gray-50 whitespace-pre-wrap text-sm">
            {summary || "Summary will appear here after stopping."}
          </div>
          <div className="mt-2 flex items-center gap-2">
            <button
              className="px-3 py-1 text-sm rounded bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
              onClick={runSummary}
              disabled={!transcript}
            >
              Summarize now
            </button>
            {summarizing && <span className="text-xs text-gray-600">Summarizing…</span>}
          </div>
        </div>
      </div>
    </div>
  );
}
