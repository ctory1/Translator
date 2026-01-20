"""
Live Spanish-to-English voice translator

Requirements (install these in your environment):
  pip install SpeechRecognition pyaudio googletrans==4.0.0-rc1

Notes:
- Uses your default microphone for input.
- Recognizes Spanish speech and prints English translation live.
- Press Ctrl+C to stop.
"""

import argparse  # command-line argument parsing
import sys  # stdin/stdout/stderr and exit handling
import time  # simple loop sleep between callbacks
from typing import Optional  # typing for optional arguments
from collections import deque  # simple fixed-size buffer for phrase concatenation
import threading  # background translation worker
import queue  # non-blocking handoff from ASR callback to translator
import re  # tokenization for word-level display

try:
    import speech_recognition as sr  # speech-to-text (uses Google Web Speech API by default)
except Exception as e:  # pragma: no cover
    print("Missing dependency: SpeechRecognition. Install with 'pip install SpeechRecognition'\n", file=sys.stderr)  # helpful install hint
    raise  # stop execution if SpeechRecognition is unavailable

try:
    from googletrans import Translator  # type: ignore  # translation client for Google Translate
except Exception as e:  # pragma: no cover
    Translator = None  # translation optional; run without translating if import fails


def list_microphones() -> None:  # utility to enumerate available microphones
    try:
        mics = sr.Microphone.list_microphone_names()  # query device names from PyAudio/PortAudio
    except Exception as e:
        print(f"Could not list microphones: {e}")  # report enumeration failure
        return  # exit helper on error
    if not mics:
        print("No microphones found.")  # no input devices available
        return  # nothing to list
    print("Available microphones:")  # header for device list
    for idx, name in enumerate(mics):  # iterate over device names with indices
        print(f"  [{idx}] {name}")  # show index users can pass via --device-index


def build_arg_parser() -> argparse.ArgumentParser:  # define CLI arguments
    p = argparse.ArgumentParser(description="Live Spanish→English voice translator")  # create parser with description
    p.add_argument("--device-index", type=int, default=None, help="Microphone device index (see --list-mics)")  # choose mic
    p.add_argument("--list-mics", action="store_true", help="List microphone devices and exit")  # list devices
    p.add_argument("--asr-lang", default="es-MX", help="ASR language code (default: es-MX)")  # speech recognition lang
    p.add_argument("--dest-lang", default="en", help="Translation target language code (default: en)")  # translation lang
    p.add_argument("--phrase-time-limit", type=float, default=6.0, help="Max seconds per phrase chunk (default: 6.0)")  # chunk size
    p.add_argument("--energy-threshold", type=int, default=None, help="Manual energy threshold (skip auto calibration)")  # noise gate
    p.add_argument("--no-translate", action="store_true", help="Disable translation; only show recognized Spanish")  # toggle translation
    p.add_argument("--word-stream", action="store_true", help="Stream word-by-word translations as they are recognized")  # per-word streaming
    p.add_argument("--min-chunk", type=float, default=0.0, help="If >0, override phrase-time-limit with this smaller value for faster chunks")  # speed up callbacks
    p.add_argument("--concat-phrases", type=int, default=0, help="If >0, translate the concatenation of the last N recognized phrases to reduce dropouts")  # phrase smoothing
    # Advanced recognizer tuning
    p.add_argument("--pause-threshold", type=float, default=None, help="Seconds of silence that will register as the end of a phrase (default 0.8)")
    p.add_argument("--phrase-threshold", type=float, default=None, help="Minimum seconds of speaking audio before a phrase is considered started (default 0.3)")
    p.add_argument("--non-speaking", type=float, default=None, help="Seconds of non-speaking audio to keep on both sides of the recording (default 0.5)")
    p.add_argument("--calib", type=float, default=1.0, help="Ambient calibration duration in seconds (default 1.0)")
    p.add_argument("--until-silence", action="store_true", help="Ignore time limits and keep listening until silence ends the phrase")
    p.add_argument("--preset", choices=["interview-quiet","interview-noisy","fast"], help="Apply recommended settings for the scenario")
    p.add_argument("--guess-threshold", type=float, default=0.6, help="Confidence below this marks words as guesses with '???' (default: 0.6)")
    p.add_argument("--always-guess", action="store_true", help="If recognition fails, print '???' as a guessed word instead of printing nothing")
    p.add_argument("--min-translate-chars", type=int, default=0, help="Buffer Spanish across phrases and translate only after this many characters (0=off)")
    p.add_argument("--translate-queue", type=int, default=64, help="Max queued items for async translator (default: 64)")
    return p  # return configured parser


class LiveTranslator:  # orchestrates microphone, ASR, and translation
    def __init__(
        self,
        device_index: Optional[int],  # selected microphone index or None for default
        asr_lang: str,  # language for speech recognition (e.g., es-ES)
        dest_lang: str,  # target translation language (e.g., en)
        phrase_time_limit: Optional[float],  # seconds per recognition chunk; None = until silence
        energy_threshold: Optional[int],  # fixed energy threshold or None to auto-calibrate
        translate_enabled: bool,  # whether to translate recognized text
        pause_threshold: Optional[float] = None,  # silence threshold to end phrase
        phrase_threshold: Optional[float] = None,  # min speaking time to start phrase
        non_speaking: Optional[float] = None,  # padding around phrase
        calib: float = 1.0,  # ambient calibration seconds
        guess_threshold: float = 0.6,  # confidence threshold for marking guesses
        always_guess: bool = False,  # print ??? when recognition fails
        min_translate_chars: int = 0,  # minimum buffered chars before translating (0=off)
    ) -> None:
        self.rec = sr.Recognizer()  # SpeechRecognition recognizer instance
        # If provided, use fixed threshold; else calibrate once on start
        if energy_threshold is not None:
            self.rec.energy_threshold = energy_threshold  # set manual noise gate
            self._auto_calibrate = False  # skip ambient calibration
        else:
            self._auto_calibrate = True  # perform 1s ambient calibration on start

        self.mic = sr.Microphone(device_index=device_index)  # audio source from chosen device
        self.asr_lang = asr_lang  # store ASR language code
        self.dest_lang = dest_lang  # store translation target language code
        self.phrase_time_limit = phrase_time_limit  # store chunk duration
        self.translate_enabled = translate_enabled and (Translator is not None)  # enable only if translator available
        self.translator = Translator() if self.translate_enabled else None  # create translator client if enabled
        self.word_stream = False  # toggled from main() via args
        self._word_cache = {}  # simple es->en cache for per-word translation
        self.concat_phrases = 0  # how many last phrases to join for translation
        self._phrase_buffer: deque[str] = deque(maxlen=0)  # buffer of recent phrases
        self.guess_threshold = float(guess_threshold)
        self.always_guess = bool(always_guess)
        self.min_translate_chars = int(max(0, min_translate_chars))
        self._char_buffer: str = ""
        # Async translation pipeline
        self._tx_queue: queue.Queue = queue.Queue(maxsize=64)  # resized in start() using CLI arg
        self._stop_event = threading.Event()
        self._tx_thread: Optional[threading.Thread] = None
        # Apply advanced tuning if provided
        if pause_threshold is not None:
            self.rec.pause_threshold = pause_threshold
        if phrase_threshold is not None:
            self.rec.phrase_threshold = phrase_threshold
        if non_speaking is not None:
            self.rec.non_speaking_duration = non_speaking
        self.calib = calib

    def start(self) -> None:  # begin background listening and processing
        print("Starting live translator (Ctrl+C to stop)…")  # startup banner
        if self.translate_enabled:
            print(f"ASR language: {self.asr_lang}  →  Translate to: {self.dest_lang}")  # show config when translating
        else:
            print(f"ASR language: {self.asr_lang}  (translation disabled or unavailable)")  # show ASR-only config

        with self.mic as source:  # open microphone resource
            if self._auto_calibrate:
                print(f"Calibrating for ambient noise ({self.calib:.1f}s)…")  # inform user of calibration
                self.rec.adjust_for_ambient_noise(source, duration=self.calib)  # measure ambient noise
            else:
                print(f"Using fixed energy threshold: {self.rec.energy_threshold}")  # report fixed threshold

        # Right-size translator queue and start worker
        if hasattr(self, "_translate_queue_size") and isinstance(self._translate_queue_size, int):
            # set by main()
            self._tx_queue = queue.Queue(maxsize=max(1, self._translate_queue_size))
        self._tx_thread = threading.Thread(target=self._translate_worker, name="translator-worker", daemon=True)
        self._tx_thread.start()

        # Background listener
        stop = self.rec.listen_in_background(self.mic, self._on_audio, phrase_time_limit=self.phrase_time_limit)  # start async listening (None = until silence)

        try:
            while True:  # keep main thread alive
                time.sleep(0.1)  # yield CPU between callbacks
        except KeyboardInterrupt:  # allow graceful shutdown on Ctrl+C
            stop(wait_for_stop=False)  # stop background listener
            self._stop_event.set()  # signal translator worker to stop
            if self._tx_thread is not None:
                self._tx_thread.join(timeout=1.0)  # quick join
            print("\nStopped.")  # notify user

    def _on_audio(self, recognizer: sr.Recognizer, audio: sr.AudioData) -> None:  # callback for each captured phrase
        # Try to get alternatives to inspect confidence
        Spanish_text = None
        phrase_conf = None
        try:
            res = recognizer.recognize_google(audio, language=self.asr_lang, show_all=True)  # request alternatives with confidences
            if isinstance(res, dict) and res.get("alternative"):
                alt = res["alternative"][0]
                Spanish_text = alt.get("transcript")
                phrase_conf = alt.get("confidence")  # may be missing
            else:
                # Fallback to best-guess string
                Spanish_text = recognizer.recognize_google(audio, language=self.asr_lang)
        except sr.UnknownValueError:
            # No confident speech recognized
            if self.always_guess:
                print("ES(words): ???")  # indicate a guessed/inaudible token
                print()  # keep output structure consistent
            return  # skip further processing
        except sr.RequestError as e:  # API/network error
            print(f"ASR error: {e}", file=sys.stderr)  # log ASR request failure
            return  # skip this chunk on error

        if not Spanish_text:
            if self.always_guess:
                print("ES(words): ???")
                print()
            return  # ignore empty results otherwise

        # Print source text
        print(f"ES: {Spanish_text}")  # show recognized Spanish line

        # Word-level display with guess markers and repeat acknowledgements
        words = [m.group(0) for m in re.finditer(r"[a-záéíóúüñ]+", Spanish_text, flags=re.IGNORECASE)]
        if words:
            guessed = (phrase_conf is None) or (phrase_conf < self.guess_threshold)
            pieces = []
            prev_lw = None
            for w in words:
                lw = w.lower()
                rep = (prev_lw == lw)
                suffix = "???" if guessed else ""
                if rep:
                    suffix += "(rep)"  # acknowledge stutter/repeat
                pieces.append(w + suffix)
                prev_lw = lw
            print(f"ES(words): {' '.join(pieces)}")

        # Translate (enqueue for async worker so listening resumes immediately)
        if self.translate_enabled and self.translator is not None:
            job = ("word_stream" if self.word_stream else "full", Spanish_text)
            try:
                self._tx_queue.put_nowait(job)
            except queue.Full:
                # Drop the oldest item to keep latency low
                try:
                    _ = self._tx_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._tx_queue.put_nowait(job)
                except queue.Full:
                    pass  # if still full, skip this one
        else:
            print()  # print a blank line to separate utterances

    def _tokenize_es_words(self, text: str):  # yield Spanish word tokens in order
        for m in __import__("re").finditer(r"[a-záéíóúüñ]+", text, flags=__import__("re").IGNORECASE):
            yield m.group(0)

    def _translate_and_print_word_stream(self, es_text: str) -> None:  # translate each word and print mapping
        words = list(self._tokenize_es_words(es_text))  # simple word list
        if not words:
            print()
            return
        # Find words not in cache (case-insensitive cache by lower())
        to_query = []
        lower_map = {}
        for w in words:
            lw = w.lower()
            lower_map[w] = lw
            if lw not in self._word_cache:
                to_query.append(w)
        if to_query:
            try:
                # Batch request: googletrans accepts list and returns list
                results = self.translator.translate(to_query, src="es", dest=self.dest_lang)
                # results may be a single object if len==1
                if not isinstance(results, list):
                    results = [results]
                for w, r in zip(to_query, results):
                    self._word_cache[w.lower()] = r.text
            except Exception as e:
                print(f"Translation error (word-stream): {e}", file=sys.stderr)
        # Print word-by-word
        out_parts = []
        for w in words:
            en = self._word_cache.get(w.lower(), "?")
            out_parts.append(f"{w}→{en}")
        print("EN(words): " + "  ".join(out_parts) + "\n")

    # Background translator worker: consumes queued jobs and performs translation without blocking ASR callback
    def _translate_worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                mode, text = self._tx_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                if mode == "word_stream":
                    self._translate_and_print_word_stream(text)
                else:
                    # Character-threshold buffering takes precedence if enabled
                    if self.min_translate_chars > 0:
                        self._char_buffer += ((" " if self._char_buffer else "") + text)
                        if len(self._char_buffer) >= self.min_translate_chars:
                            try:
                                en_full = self.translator.translate(self._char_buffer, src="es", dest=self.dest_lang).text
                                print(f"EN(buffer): {en_full}\n")
                            except Exception as e:
                                print(f"Translation error: {e}", file=sys.stderr)
                            finally:
                                self._char_buffer = ""
                    else:
                        # Optionally translate concatenated recent phrases to mitigate dropped words
                        if self.concat_phrases and self._phrase_buffer.maxlen != self.concat_phrases:
                            self._phrase_buffer = deque(self._phrase_buffer, maxlen=self.concat_phrases)
                        if self.concat_phrases > 0:
                            self._phrase_buffer.append(text)
                            full_es = " ".join(self._phrase_buffer)
                            try:
                                en_full = self.translator.translate(full_es, src="es", dest=self.dest_lang).text
                                print(f"EN(concat): {en_full}\n")
                            except Exception as e:
                                print(f"Translation error: {e}", file=sys.stderr)
                        else:
                            try:
                                en = self.translator.translate(text, src="es", dest=self.dest_lang).text
                                print(f"EN: {en}\n")
                            except Exception as e:
                                print(f"Translation error: {e}", file=sys.stderr)
            finally:
                self._tx_queue.task_done()


def main(argv: Optional[list] = None) -> int:  # CLI entry point
    args = build_arg_parser().parse_args(argv)  # parse arguments from argv or sys.argv

    # Apply presets before constructing the app
    if args.preset:
        if args.preset == "interview-quiet":
            # Balanced latency and accuracy in a quiet room
            args.asr_lang = args.asr_lang or "es-MX"
            args.min_chunk = args.min_chunk or 1.2
            args.phrase_time_limit = min(args.phrase_time_limit, 3.0)
            args.pause_threshold = args.pause_threshold or 0.6
            args.phrase_threshold = args.phrase_threshold or 0.25
            args.non_speaking = args.non_speaking or 0.3
            args.calib = max(args.calib, 1.0)
            args.word_stream = True if args.word_stream is None else args.word_stream
        elif args.preset == "interview-noisy":
            # More conservative to avoid cut-offs in noise
            args.min_chunk = args.min_chunk or 1.0
            args.phrase_time_limit = min(args.phrase_time_limit, 2.5)
            args.pause_threshold = args.pause_threshold or 0.8
            args.phrase_threshold = args.phrase_threshold or 0.35
            args.non_speaking = args.non_speaking or 0.4
            args.energy_threshold = args.energy_threshold or 400
            args.calib = max(args.calib, 1.5)
            args.word_stream = True if args.word_stream is None else args.word_stream
        elif args.preset == "fast":
            # Lowest latency; may fragment phrases
            args.min_chunk = args.min_chunk or 0.8
            args.phrase_time_limit = min(args.phrase_time_limit, 2.0)
            args.pause_threshold = args.pause_threshold or 0.5
            args.phrase_threshold = args.phrase_threshold or 0.2
            args.non_speaking = args.non_speaking or 0.2
            args.calib = max(args.calib, 0.8)
            args.word_stream = True

    # If user wants to listen until silence, remove time limits and bias thresholds appropriately
    if args.until_silence:
        # Disable chunk limits; end on silence using pause_threshold
        args.phrase_time_limit = None
        # Ignore min-chunk when until-silence is on
        args.min_chunk = 0.0
        # If thresholds not provided, set conservative values to avoid premature cutoffs
        if args.pause_threshold is None:
            args.pause_threshold = 1.5  # wait 1.5s of silence before ending phrase
        if args.phrase_threshold is None:
            args.phrase_threshold = 0.2
        if args.non_speaking is None:
            args.non_speaking = 0.6

    if args.list_mics:
        list_microphones()  # show devices and exit
        return 0  # success

    try:
        app = LiveTranslator(
            device_index=args.device_index,  # mic selection
            asr_lang=args.asr_lang,  # ASR language code
            dest_lang=args.dest_lang,  # translation target code
            phrase_time_limit=args.phrase_time_limit,  # phrase chunk seconds
            energy_threshold=args.energy_threshold,  # manual threshold or None
            translate_enabled=not args.no_translate,  # translation toggle
            pause_threshold=args.pause_threshold,  # silence end-of-phrase
            phrase_threshold=args.phrase_threshold,  # min speaking to start phrase
            non_speaking=args.non_speaking,  # context padding
            calib=args.calib,  # ambient calibration seconds
            guess_threshold=args.guess_threshold,  # confidence threshold
            always_guess=args.always_guess,  # print ??? when recognition fails
            min_translate_chars=args.min_translate_chars,  # buffer threshold for translation
        )
    except Exception as e:
        print(f"Initialization error: {e}", file=sys.stderr)  # show setup issues (e.g., PyAudio missing)
        return 1  # non-zero exit on failure

    # Enable per-word streaming if requested
    app.word_stream = args.word_stream
    # Enable concatenated phrase translation if requested
    app.concat_phrases = max(0, int(args.concat_phrases))
    # Set translator queue size for faster handoff
    app._translate_queue_size = int(max(1, args.translate_queue))
    # If user provided a smaller min-chunk, use it to increase update frequency (only when using time-limited chunks)
    if args.min_chunk and args.min_chunk > 0 and (app.phrase_time_limit is None or args.min_chunk < app.phrase_time_limit):
        # Only apply when not in until-silence mode (phrase_time_limit None): skip
        if app.phrase_time_limit is not None:
            app.phrase_time_limit = args.min_chunk

    app.start()  # begin background recognition loop
    return 0  # clean exit


if __name__ == "__main__":  # run when executed as a script
    raise SystemExit(main())  # exit with code from main()
