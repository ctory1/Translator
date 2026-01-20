from googletrans import Translator
import re
import sys

# Ensure UTF-8 for console output when possible
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


def _case_like(src: str, dst: str) -> str:
    if src.isupper():
        return dst.upper()
    if src[:1].isupper() and src[1:].islower():
        return dst.capitalize()
    return dst


def _pluralize(dst_base: str, src_word: str) -> str:
    src = src_word.lower()
    is_plural = src.endswith("es") or (src.endswith("s") and not src.endswith("és"))
    if not is_plural:
        return dst_base
    if dst_base[-1] in "aeiouáéíóú":
        return dst_base + "s"
    return dst_base + "es"


def apply_nicaraguan_spanish_dialect(text: str) -> str:
    """Prefer Nicaraguan lexical choices on top of standard Spanish output.
    Examples (NI): autobús/camión→bus, pajita/popote→pajilla, playera→camiseta,
    pantalón de mezclilla→jeans, chido/padre/guay/genial→tuani, dinero/lana/varo→pisto,
    bolígrafo/pluma→lapicero, móvil→celular, zumo→jugo, ordenador→computadora.
    """
    t = text

    # Phrase-first rules
    phrase_rules = [
        # pantalón(es) de mezclilla → jeans (or pantalón jeans for singular)
        (re.compile(r"\b(pantalón(?:es)?)\s+de\s+mezclilla\b", re.IGNORECASE),
         lambda m: _case_like(m.group(1), "jeans") if m.group(1).lower().endswith("es") else _case_like(m.group(1), "pantalón") + " jeans"),
        # teléfono(s) móvil(es) → celular(es)
        (re.compile(r"\b(teléfono(?:s)?)\s+móvil(?:es)?\b", re.IGNORECASE),
         lambda m: _case_like(m.group(1), "celular") + ("es" if m.group(1).lower().endswith("s") else "")),
    ]
    for pat, repl in phrase_rules:
        t = pat.sub(repl, t)

    # Word-level rules (singular/plural aware)
    word_map = [
        # transport
        (re.compile(r"\b(autobús(?:es)?)\b", re.IGNORECASE), "bus"),
        (re.compile(r"\b(camión(?:es)?)\b", re.IGNORECASE), "bus"),
        # tech/common
        (re.compile(r"\b(ordenador(?:es)?)\b", re.IGNORECASE), "computadora"),
        (re.compile(r"\b(móvil(?:es)?)\b", re.IGNORECASE), "celular"),
        (re.compile(r"\b(zumo(?:s)?)\b", re.IGNORECASE), "jugo"),
        # everyday items
        (re.compile(r"\b(pajita(?:s)?)\b", re.IGNORECASE), "pajilla"),
        (re.compile(r"\b(popote(?:s)?)\b", re.IGNORECASE), "pajilla"),
        (re.compile(r"\b(camiseta(?:s)?)\b", re.IGNORECASE), "camiseta"),
        (re.compile(r"\b(playera(?:s)?)\b", re.IGNORECASE), "camiseta"),
        (re.compile(r"\b(jersey(?:s)?)\b", re.IGNORECASE), "suéter"),
        # people/colloquial
        (re.compile(r"\b(chamaco)(s?)\b", re.IGNORECASE), "chavalo"),
        (re.compile(r"\b(chamaca)(s?)\b", re.IGNORECASE), "chavala"),
        (re.compile(r"\b(dinero)\b", re.IGNORECASE), "pisto"),
        (re.compile(r"\b(lana|varo|plata)\b", re.IGNORECASE), "pisto"),
        (re.compile(r"\b(chido|padre|guay|genial(?:es)?)\b", re.IGNORECASE), "tuani"),
        # writing utensil
        (re.compile(r"\b(bolígrafo)(s?)\b", re.IGNORECASE), "lapicero"),
        (re.compile(r"\b(pluma)(s?)\b", re.IGNORECASE), "lapicero"),
        # gum stays chicle
        (re.compile(r"\b(chicle)(s?)\b", re.IGNORECASE), "chicle"),
    ]

    def _apply_word_map(t0: str) -> str:
        out = t0
        for pat, dst in word_map:
            def _repl(m: re.Match) -> str:
                src_word = m.group(1)
                base = _pluralize(dst, src_word)
                return _case_like(src_word, base)
            out = pat.sub(_repl, out)
        return out

    t = _apply_word_map(t)
    return t

# --- Formal 'usted' helpers (lightweight heuristics) ---
_RE_TU_PRON = re.compile(r"\btú\b", re.IGNORECASE)
_RE_TU_POS = re.compile(r"\btu\b", re.IGNORECASE)
_RE_PARA_TI = re.compile(r"\bpara\s+ti\b", re.IGNORECASE)
_RE_CONTIGO = re.compile(r"\bcontigo\b", re.IGNORECASE)
_RE_COMO_ESTA_TU = re.compile(r"\b(c[oó]mo)\s+est[aá]s\b", re.IGNORECASE)
_COMMON_TU_VERBS = (
    (re.compile(r"\best[aá]s\b", re.IGNORECASE), "está"),
    (re.compile(r"\beres\b", re.IGNORECASE), "es"),
    (re.compile(r"\btienes\b", re.IGNORECASE), "tiene"),
    (re.compile(r"\bpuedes\b", re.IGNORECASE), "puede"),
    (re.compile(r"\bquieres\b", re.IGNORECASE), "quiere"),
)

def apply_formal_usted(text: str) -> str:
    """Favor 'usted' register: replace common tú forms and phrases with formal equivalents."""
    t = text
    t = _RE_COMO_ESTA_TU.sub(lambda m: f"{m.group(1)} está usted", t)
    t = _RE_TU_PRON.sub("usted", t)
    t = _RE_TU_POS.sub("su", t)
    t = _RE_PARA_TI.sub("para usted", t)
    t = _RE_CONTIGO.sub("con usted", t)
    for pat, repl in _COMMON_TU_VERBS:
        t = pat.sub(repl, t)
    return t


def spanish_translation(text: str) -> str:
    """Translate EN→ES and then adapt to Nicaraguan lexicon."""
    tr = Translator()
    es = tr.translate(text, dest="es").text
    es = apply_formal_usted(es)
    ni = apply_nicaraguan_spanish_dialect(es)
    return ni


def translate_cli() -> None:
    # Non-interactive mode for server bridge
    if any(arg in ("--stdin", "-i") for arg in sys.argv[1:]):
        try:
            data = sys.stdin.read()
        except Exception:
            data = ""
        text = (data or "").strip()
        if not text:
            # Emit empty output for empty input
            print("")
            return
        out = spanish_translation(text)
        # Print only the translated text (no prompts/banners)
        sys.stdout.write(out.strip())
        return

    # Interactive fallback for manual use
    print("\nEnter text (EN) to translate to Spanish (Nicaragua). Press Enter on an empty line or type 'q' to quit.")
    while True:
        try:
            user_text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break
        if user_text == "" or user_text.lower() == "q":
            break
        print(spanish_translation(user_text))
        print()


if __name__ == "__main__":
    translate_cli()
