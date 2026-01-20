# -*- coding: utf-8 -*-
import re
import sys

# Ensure UTF-8 stdio so accents and inverted marks render correctly
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    # Never fail just because the terminal can't be reconfigured
    pass
from typing import List, Tuple, Dict, Optional

# Optional googletrans dependency (required for translation step)
try:
    from googletrans import Translator  # type: ignore
except Exception:  # ImportError or other issues
    Translator = None  # type: ignore


# Note: PDF demo/imports moved under __main__ guard so this file can be imported safely.


# Create regex-based rules to map irregular tú commands -> usted commands (with optional clitics)
IRR_CLITIC = r"(?:me|te|se|nos|lo|la|los|las|le|les)"  # 1 clitic typical; allow bundles via {1,3}


def _make_irregular_replacer(base_form: str):
    """Return a repl function that attaches clitics (if any) and accents the stem when needed."""
    def _repl(m: re.Match) -> str:
        cl = m.group(1) or ""
        out = base_form
        if cl:
            out = _accent_last_vowel(out) + cl
        return out
    return _repl

# Each tuple: (pattern, replacement_function)
formal_rules = [
    # HACER: haz, haz + clitics → haga / hágalo, etc.
    (rf"\bhaz({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("haga")),
    # DECIR: di → diga / dígalo, etc.
    (rf"\bdi({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("diga")),
    # PONER: pon → ponga / póngalo, etc.
    (rf"\bpon({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("ponga")),
    # VENIR: ven → venga / véngase, etc.
    (rf"\bven({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("venga")),
    # SALIR: sal → salga / sálgase, etc.
    (rf"\bsal({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("salga")),
    # TENER: ten → tenga / téngalo, etc.
    (rf"\bten({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("tenga")),
    # SER: sé → sea / séalo (accent appears when clitics present)
    (rf"\bsé({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("sea")),
    # IR: ve → vaya / váyase, etc.
    (rf"\bve({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("vaya")),
    # DAR: da → dé / déme, délo, etc.
    (rf"\bda({IRR_CLITIC}{{1,3}})?\b", _make_irregular_replacer("dé")),
]

VOWELS = "aeiouáéíóú"

def _accent_last_vowel(s: str) -> str:
    """Add an accent to the last (rightmost) unaccented vowel in s, if any.
    This is a simple heuristic to keep the stress on the stem when clitics are attached.
    """
    replacements = {
        'a': 'á', 'e': 'é', 'i': 'í', 'o': 'ó', 'u': 'ú',
        'á': 'á', 'é': 'é', 'í': 'í', 'ó': 'ó', 'ú': 'ú',
    }
    chars = list(s)
    for i in range(len(chars) - 1, -1, -1):
        ch = chars[i]
        if ch.lower() in 'aeiou' and ch not in 'áéíóú':
            chars[i] = replacements[ch]
            return ''.join(chars)
        # if already accented, we can return immediately (already stressed)
        if ch in 'áéíóú':
            return s
    return s

# Spanish object/reflexive/indirect clitics typically used after affirmative imperatives
CLITIC_GRP = r"(?:(?:me|te|se|nos|lo|la|los|las|le|les){1,3})?"  # simple optional bundle

# Reusable fragment for attached clitics (0–3 allowed) used in multiple regexes below
ATTACHED_CLITICS_RE = r"(?:me|te|se|nos|lo|la|los|las|le|les)"

# Endings for tú present (with/without accent) that map to usted forms
END_TU_RE = r"(?:as|ás|es|és)"

INF_RE = re.compile(r"\b([a-záéíóúüñ]+?)(ar|er|ir)\b", re.IGNORECASE)

def list_infinitives(spanish_text: str) -> Tuple[List[str], Dict[str, int]]:
    """Return a list of infinitives found and a count by ending ('ar','er','ir')."""
    infinitives = [m.group(0) for m in INF_RE.finditer(spanish_text)]
    counts = {'ar': 0, 'er': 0, 'ir': 0}
    for m in INF_RE.finditer(spanish_text):
        ending = m.group(2).lower()
        if ending in counts:
            counts[ending] += 1
    return infinitives, counts

# Regex fragments to detect common tú affirmative imperatives built from an infinitive stem.
# NOTE: This is a heuristic and will miss/overmatch edge cases. Irregulars are handled by formal_map above.

def _build_tu_usted_patterns(inf: str) -> Tuple[re.Pattern, re.Pattern, str, str]:
    """
    Given an infinitive like 'hablar'/'comer'/'vivir', build patterns to detect the tú affirmative imperative
    (with optional clitics) and the corresponding usted imperative replacement pieces.
    Returns: (pattern_no_clitic, pattern_with_clitic, repl_no_clitic, repl_with_clitic)
    """
    m = re.match(r"^([a-záéíóúüñ]+?)(ar|er|ir)$", inf, flags=re.IGNORECASE)
    if not m:
        raise ValueError("Not an infinitive: " + inf)
    root, ending = m.group(1), m.group(2).lower()
    # tú affirmative endings and usted endings
    if ending == 'ar':
        tu_end, ud_end = 'a', 'e'
    else:  # er/ir
        tu_end, ud_end = 'e', 'a'

    # Build case-insensitive patterns that capture optional clitics
    # Examples matched: habla, háblame, hablalo, come, cómetelo, vivir -> vive, víveme
    pat_no_cl = re.compile(rf"\b{re.escape(root)}{tu_end}\b", flags=re.IGNORECASE)
    pat_with_cl = re.compile(rf"\b{re.escape(root)}{tu_end}({CLITIC_GRP})\b", flags=re.IGNORECASE)

    # Replacements: if clitics are present, add accent to the stem vowel of the usted form
    repl_no = root + ud_end
    repl_with_base = root + ud_end
    repl_with = _accent_last_vowel(repl_with_base) + r"\\1"  # keep captured clitics

    return pat_no_cl, pat_with_cl, repl_no, repl_with


def tu_to_usted_imperatives(text: str) -> str:
    """Convert regular tú affirmative imperatives (heuristic) to usted imperatives, keeping clitics.
    Irregulars are handled earlier by `formal_map`.
    """
    # Collect unique infinitives to bound our transformations
    infs = {m.group(0) for m in INF_RE.finditer(text)}
    new_text = text
    for inf in sorted(infs, key=len, reverse=True):  # longer first to reduce partial overlaps
        try:
            pat_no, pat_cl, repl_no, repl_cl = _build_tu_usted_patterns(inf)
        except ValueError:
            continue
        # with clitics first (more specific), then bare form
        new_text = pat_cl.sub(repl_cl, new_text)
        new_text = pat_no.sub(repl_no, new_text)
    return new_text

TE_STANDALONE_RE = re.compile(r"\bte\b", re.IGNORECASE)
# Heuristic: attached clitics are valid after infinitive/gerund forms, or after
# imperative forms that typically carry an accent (hábleme, hágase, póngase).
# To avoid false positives like 'parte' -> 'parse', we do NOT match plain '...a|e' stems
# unless the stem contains an accented vowel.
TE_CLITIC_BUNDLE_RE = re.compile(
    r"\b(?P<stem>(?:[a-záéíóúüñ]+(?:ando|iendo|yendo))|(?:[a-záéíóúüñ]*[áéíóú][a-záéíóúüñ]*))"
    r"(?P<clitics>(?:me|te|se|nos|lo|la|los|las|le|les){1,3})\b",
    re.IGNORECASE,
)

def _replace_te_in_bundle(match: re.Match) -> str:
    stem = match.group('stem')
    cl = match.group('clitics')
    # Replace any occurrence of 'te' in the clitic bundle with 'se'
    cl2 = re.sub(r"te", "se", cl, flags=re.IGNORECASE)
    return stem + cl2


def replace_te_with_se(text: str) -> str:
    """Replace 'te' with 'se' only when it's attached as a clitic bundle to a verb-like form.
    Avoids false positives like 'parte' → 'parse'. Standalone 'te' is left unchanged here.
    """
    # Only replace attached bundles to likely verb forms (infinitives, gerunds, accented imperatives)
    return TE_CLITIC_BUNDLE_RE.sub(_replace_te_in_bundle, text)

TU_RE = re.compile(r"\btu\b", re.IGNORECASE)

def replace_tu_with_su(text: str) -> str:
    """Replace standalone 'tu' with 'su' for usted form."""
    return TU_RE.sub("su", text)

# --- "para ti" → "para usted" ---
PARA_TI_RE = re.compile(r"\bpara\s+ti\b", re.IGNORECASE)


def convert_para_ti_to_para_usted(text: str) -> str:
    """Convert the phrase 'para ti' to 'para usted', preserving capitalization of 'para'."""
    def _repl(m: re.Match) -> str:
        segment = m.group(0)
        cap = segment[:1].isupper()
        return ("Para" if cap else "para") + " usted"
    return PARA_TI_RE.sub(_repl, text)

# --- "contigo" → "con usted" ---
CONTIGO_RE = re.compile(r"\bcontigo\b", re.IGNORECASE)

def convert_contigo_to_con_usted(text: str) -> str:
    """Convert the word 'contigo' to 'con usted', preserving capitalization at start."""
    def _repl(m: re.Match) -> str:
        token = m.group(0)
        # Capitalize 'Con' if original 'Contigo' was capitalized at start
        if token[:1].isupper():
            return "Con usted"
        return "con usted"
    return CONTIGO_RE.sub(_repl, text)


# --- Convert tú-forms inside 'que ...' clauses to usted forms ---
QUE_TU_VERB_RE = re.compile(
    rf"\b(que)\s+(?!usted\b)(?P<cls>(?:(?:me|te|se|nos|lo|la|los|las|le|les)\s+){{0,2}})(?P<verb>[a-záéíóúüñ]+?)(?P<end>{END_TU_RE})\b",
    re.IGNORECASE,
)


def _to_usted_from_tu(word: str) -> str:
    """Heuristic: change final -as/-es to -a/-e for usted.
    Examples: disfrutes→disfrute, trabajas→trabaja."""
    lw = word.lower()
    if lw.endswith("ás") or lw.endswith("as"):
        # Special-case estar: estás/estas → está
        if lw.startswith("est"):
            return word[:-2] + "á"
        return word[:-2] + "a"
    if lw.endswith("és") or lw.endswith("es"):
        return word[:-2] + "e"
    return word


def convert_que_clause_tu_to_usted(text: str) -> str:
    """In subordinate clauses starting with 'que', convert a leading tú-form verb to usted and insert 'usted'.
    E.g., 'Esperamos que disfrutes' → 'Esperamos que usted disfrute'."""
    def _repl(m: re.Match) -> str:
        que = m.group(1)
        cls = m.group('cls') or ''
        verb = m.group('verb')
        ending = m.group('end')
        return f"{que} usted {cls}{_to_usted_from_tu(verb + ending)}"
    return QUE_TU_VERB_RE.sub(_repl, text)

# --- Generic present tú (-as/-es) → usted (-a/-e) in common contexts ---
# 1) Start/questions with explicit subject 'Tú': "Tú trabajas" → "Usted trabaja"
TU_SUBJ_START_RE = re.compile(rf"(¿?\s*)(tú)\s+([a-záéíóúüñ]+?)({END_TU_RE})\b", re.IGNORECASE)

# 2) With common clitic pronouns before the verb (avoid article ambiguity by excluding la/las/los):
#    "Lo haces"/"Me dices"/"Se comes" → "Lo hace"/"Me dice"/"Se come"
CLITIC_BEFORE_VERB_RE = re.compile(
    rf"\b((?:no\s+)?(?:(?:lo|me|te|se|nos|le|les)\s+){{1,2}})([a-záéíóúüñ]+?)({END_TU_RE})\b",
    re.IGNORECASE,
)


def _tu_present_to_usted(base: str, ending: str, preserve_cap: bool = True) -> str:
    ending = ending.lower()
    lb = base.lower()
    if ending in ("as", "ás"):
        # special-case estar to keep accent
        form = (lb + "á") if lb == "est" else (lb + "a")
    elif ending in ("es", "és"):
        form = lb + "e"
    else:
        form = lb + ending
    if preserve_cap and base[:1].isupper():
        form = form[:1].upper() + form[1:]
    return form


def convert_present_tu_to_usted(text: str) -> str:
    """Convert present tú forms (-as/-es) to usted in safe, common contexts.
    - "Tú trabajas" → "Usted trabaja"
    - "Lo haces bien" → "Lo hace bien"
    Avoids generic nouns like "mujeres" by requiring explicit 'tú' or a clitic pronoun prefix.
    """
    # Case 1: Explicit subject 'Tú ...'
    def _subj(m: re.Match) -> str:
        lead, _tu, base, end = m.group(1), m.group(2), m.group(3), m.group(4)
        verb = _tu_present_to_usted(base, end)
        return f"{lead}Usted {verb}"

    out = TU_SUBJ_START_RE.sub(_subj, text)

    # Case 2: Clitic pronouns before the verb
    def _clitic(m: re.Match) -> str:
        prefix, base, end = m.group(1), m.group(2), m.group(3)
        verb = _tu_present_to_usted(base, end)
        return f"{prefix}{verb}"

    out = CLITIC_BEFORE_VERB_RE.sub(_clitic, out)
    return out

# --- Add 'usted' for tú-present at question/sentence starts ---
# Questions: "¿Haces ...?" → "¿Hace usted ...?"
Q_TU_PRESENT_RE = re.compile(rf"(¿\s*)([a-záéíóúüñ]+?)({END_TU_RE})\b", re.IGNORECASE)

COMMON_ADVERBS = (
    "bien|mal|mucho|poco|siempre|nunca|también|todavía|ya|aquí|allí|allá|así|más|menos"
)
# Sentence start with verb + common adverb: "Haces bien" → "Usted hace bien"
START_VERB_ADVERB_RE = re.compile(
    rf"(^|[\.!?]\s+)([a-záéíóúüñ]+?)({END_TU_RE})\s+(?:{COMMON_ADVERBS})\b",
    re.IGNORECASE,
)

# Generic start when followed by likely complements (infinitive or function word)
INF_WITH_CLITICS = rf"[a-záéíóúüñ]+?(?:ar|er|ir){ATTACHED_CLITICS_RE}{{0,3}}"
FUNC_WORDS = (
    "bien|mal|mucho|poco|a|de|en|con|por|para|que|si|porque|cuando|donde|como|"
    "lo|la|los|las|le|les|un|una|el|ella|esto|eso|aquello|ya|todavía|también|no|sí|más|menos|sobre|entre|hacia|hasta|desde|sin|nada|algo"
)
GEN_START_TU_RE = re.compile(
    rf"(^|[\.!?]\s+)([a-záéíóúüñ]+?)({END_TU_RE})\b(?=\s+(?:{INF_WITH_CLITICS}|{FUNC_WORDS})\b)",
    re.IGNORECASE,
)


def convert_generic_tu_present_starts(text: str) -> str:
    def _to_ud_form(base: str, end: str) -> str:
        end = end.lower()
        lb = base.lower()
        if end in ("as", "ás"):
            form = (lb + "á") if lb == "est" else (lb + "a")
        else:
            form = lb + "e"
        if base[:1].isupper():
            form = form[:1].upper() + form[1:]
        return form

    # Questions: place 'usted' after the verb
    def _q(m: re.Match) -> str:
        lead, base, end = m.group(1), m.group(2), m.group(3)
        return f"{lead}{_to_ud_form(base, end)} usted"
    out = Q_TU_PRESENT_RE.sub(_q, text)

    # Sentence starts with common adverbs after verb
    def _s_adv(m: re.Match) -> str:
        pre, base, end = m.group(1), m.group(2), m.group(3)
        return f"{pre}Usted {_to_ud_form(base, end)}"
    out = START_VERB_ADVERB_RE.sub(_s_adv, out)

    # Generic sentence start followed by likely complements
    def _s_gen(m: re.Match) -> str:
        pre, base, end = m.group(1), m.group(2), m.group(3)
        return f"{pre}Usted {_to_ud_form(base, end)}"
    out = GEN_START_TU_RE.sub(_s_gen, out)
    return out
# --- Convert explicit 2nd-person present 'puedes' → 'puede (usted)' ---
PREG_PUEDES_RE = re.compile(r"(¿\s*)(puedes)\b", re.IGNORECASE)
SENT_START_PUEDES_RE = re.compile(r"(^|[\.!?]\s+)(puedes)\b", re.IGNORECASE)
PUEDES_RE = re.compile(r"\bpuedes\b", re.IGNORECASE)

def _cap_match(word: str, template: str) -> str:
    return template.capitalize() if word[:1].isupper() else template



def convert_puedes_to_puede_usted(text: str) -> str:
    """Prefer 'puede usted' for clarity; fallback to 'puede' when mid-sentence."""
    # Questions: "¿Puedes ..." -> "¿Puede usted ..."
    def _q(m: re.Match) -> str:
        lead, verb = m.group(1), m.group(2)
        repl = _cap_match(verb, "puede usted")
        return f"{lead}{repl}"
    out = PREG_PUEDES_RE.sub(_q, text)

    # Sentence starts: "Puedes ..." -> "Usted puede ..."
    def _s(m: re.Match) -> str:
        pre, verb = m.group(1), m.group(2)
        # Non-question sentence start: "Usted puede ..."
        repl_verb = _cap_match(verb, "puede")
        return f"{pre}Usted {repl_verb}"
    out = SENT_START_PUEDES_RE.sub(_s, out)

    # Elsewhere mid-sentence: replace 'puedes' with 'puede'
    def _mid(m: re.Match) -> str:
        verb = m.group(0)
        return _cap_match(verb, "puede")
    out = PUEDES_RE.sub(_mid, out)
    return out

# --- Convert explicit 2nd-person present 'eres' → 'es (usted)' ---
PREG_ERES_RE = re.compile(r"(¿\s*)(eres)\b", re.IGNORECASE)
SENT_START_ERES_RE = re.compile(r"(^|[\.!?]\s+)(eres)\b", re.IGNORECASE)
ERES_RE = re.compile(r"\beres\b", re.IGNORECASE)

def convert_eres_to_es_usted(text: str) -> str:
    """Prefer 'es usted' for clarity at starts/questions; 'es' elsewhere."""
    # Questions: "¿Eres ..." -> "¿Es usted ..."
    out = PREG_ERES_RE.sub(lambda m: f"{m.group(1)}" + _cap_match(m.group(2), "es usted"), text)
    # Sentence starts: "Eres ..." -> "Usted es ..."
    out = SENT_START_ERES_RE.sub(lambda m: f"{m.group(1)}Usted " + _cap_match(m.group(2), "es"), out)
    # Elsewhere: "eres" -> "es"
    out = ERES_RE.sub(lambda m: _cap_match(m.group(0), "es"), out)
    return out

# --- Convert 'cómo estás' → 'cómo está usted' anywhere in the sentence/question ---
COMO_ESTAS_RE = re.compile(r"\b(cómo)\s+(estás|estas)\b", re.IGNORECASE)


def convert_como_estas_to_esta_usted(text: str) -> str:
    def _repl(m: re.Match) -> str:
        como = m.group(1)
        # Preserve capitalization of 'Cómo'
        como_out = como[0].upper() + como[1:] if como[:1].isupper() else como
        return f"{como_out} está usted"
    return COMO_ESTAS_RE.sub(_repl, text)
# --- Convert tú future (-rás) and conditional (-rías) → usted forms (add 'usted' at starts/questions) ---
FUT_TU_Q_RE = re.compile(r"(¿\s*)([a-záéíóúüñ]+)rás\b", re.IGNORECASE)
FUT_TU_START_RE = re.compile(r"(^|[\.!?]\s+)([a-záéíóúüñ]+)rás\b", re.IGNORECASE)
FUT_TU_RE = re.compile(r"\b([a-záéíóúüñ]+)rás\b", re.IGNORECASE)

COND_TU_Q_RE = re.compile(r"(¿\s*)([a-záéíóúüñ]+)rías\b", re.IGNORECASE)
COND_TU_START_RE = re.compile(r"(^|[\.!?]\s+)([a-záéíóúüñ]+)rías\b", re.IGNORECASE)
COND_TU_RE = re.compile(r"\b([a-záéíóúüñ]+)rías\b", re.IGNORECASE)

def convert_future_conditional_tu_to_usted(text: str) -> str:
    """Convert 'verás/harás/podrás' → 'verá/hará/podrá' and 'verías' → 'vería',
    adding 'usted' at question or sentence starts for extra clarity."""
    # Future: questions → "¿Verá usted ...?"
    def _f_q(m: re.Match) -> str:
        lead, base = m.group(1), m.group(2)
        repl = _cap_match(base, base + "rá")  # preserve capitalization
        # If original base was capitalized, ensure 'Verá' is capitalized; we'll add " usted"
        return f"{lead}{repl.split()[0]} usted"

    out = FUT_TU_Q_RE.sub(lambda m: f"{m.group(1)}" + _cap_match(m.group(2), m.group(2) + "rá") + " usted", text)

    # Future: sentence starts → "Verá usted ..."
    out = FUT_TU_START_RE.sub(lambda m: f"{m.group(1)}Usted " + (m.group(2).lower() + "rá"), out)

    # Future: elsewhere → just 'verá'
    out = FUT_TU_RE.sub(lambda m: _cap_match(m.group(1), m.group(1) + "rá"), out)

    # Conditional: questions → "¿Vería usted ...?"
    out = COND_TU_Q_RE.sub(lambda m: f"{m.group(1)}" + _cap_match(m.group(2), m.group(2) + "ría") + " usted", out)

    # Conditional: sentence starts → "Vería usted ..."
    out = COND_TU_START_RE.sub(lambda m: f"{m.group(1)}Usted " + (m.group(2).lower() + "ría"), out)

    # Conditional: elsewhere → just 'vería'
    out = COND_TU_RE.sub(lambda m: _cap_match(m.group(1), m.group(1) + "ría"), out)

    return out


# --- Grammar & formatting helpers ---
SENT_END_RE = re.compile(r"([\.!?])([\S])")  # ensure a space after . ! ? when next char is non-space
SENT_START_RE = re.compile(r"(^|[\.!?]\s+)([a-záéíóúüñ])")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*]|\d+[\.)])\s+(.*)$")

# --- Standalone infinitive → Usted command ---
OUTER_PUNCT_RE = re.compile(r'^[¡!¿?"\'\s]+|[¡!¿?"\'\s]+$')
# (moved higher in file)
STANDALONE_INF_CMD_RE = re.compile(
    rf"^([a-záéíóúüñ]+?)(ar|er|ir)({ATTACHED_CLITICS_RE}{{0,3}})$",
    re.IGNORECASE,
)


def _strip_outer_punct(s: str) -> str:
    return OUTER_PUNCT_RE.sub("", s)


def _infinitive_to_usted_command(root: str, ending: str, clitics: str) -> str:
    ending = ending.lower()
    ud_end = 'e' if ending == 'ar' else 'a'
    base = root + ud_end
    if clitics:
        # keep existing clitics, but ensure te→se rule later in pipeline
        return _accent_last_vowel(base) + clitics
    return base


def convert_standalone_infinitive_lines(line: str) -> str:
    """If a line consists ONLY of an infinitive (optionally with attached clitics) + punctuation,
    convert it into the usted command (e.g., 'cuidarse!' → '¡Cuídese!'). Otherwise return line unchanged.
    """
    stripped = _strip_outer_punct(line)
    m = STANDALONE_INF_CMD_RE.match(stripped)
    if not m:
        return line
    root, ending, cl = m.group(1), m.group(2), (m.group(3) or "")
    # Build usted command
    cmd = _infinitive_to_usted_command(root, ending, cl)
    # Re-wrap with original leading/trailing punctuation spacing normalized
    # Capitalize first letter
    if cmd:
        cmd = cmd[0].upper() + cmd[1:]
    # Reattach a terminal exclamation if original had one; else keep punctuation as-is
    # Simple heuristic: preserve any terminal ! or ? if present in original
    suffix = ''
    if line.rstrip().endswith('!'):
        return f"¡{cmd}!"
    elif line.rstrip().endswith('?'):
        return f"¿{cmd}?"
    return cmd

def convert_initial_infinitive_to_usted(line: str) -> str:
    """If a sentence starts with an infinitive (optionally with attached clitics),
    convert just that initial verb to the usted command and keep the rest.
    Example: "Colaborar con el equipo" → "Colabore con el equipo".
    """
    m = re.match(r"^(\s*)([a-záéíóúüñ]+?)(ar|er|ir)" + f"({ATTACHED_CLITICS_RE}{{0,3}})" + r"\b", line, flags=re.IGNORECASE)
    if not m:
        return line
    lead_ws, root, ending, cl = m.group(1), m.group(2), m.group(3), (m.group(4) or "")
    cmd = _infinitive_to_usted_command(root, ending, cl)
    # Capitalize at start
    if cmd:
        cmd = cmd[0].upper() + cmd[1:]
    start_len = len(m.group(0))
    return f"{lead_ws}{cmd}" + line[start_len:]


def _capitalize_sentence_starts(text: str) -> str:
    def _cap(m: re.Match) -> str:
        prefix, ch = m.group(1), m.group(2)
        return prefix + ch.upper()
    return SENT_START_RE.sub(_cap, text)


def _fix_sentence_spacing(text: str) -> str:
    # Add a space after sentence punctuation if missing
    return SENT_END_RE.sub(r"\1 \2", text)


# --- Regionalization: prefer Mexican Spanish lexical choices ---
def _case_like(src: str, dst: str) -> str:
    """Return dst with casing similar to src (upper/title/lower)."""
    if src.isupper():
        return dst.upper()
    if src[:1].isupper() and src[1:].islower():
        return dst.capitalize()
    return dst


def apply_mexican_spanish_dialect(text: str) -> str:
    """Map common Iberianisms to Mexican Spanish. Conservative, case- and plural-aware.
    Examples: ordenador→computadora, móvil→celular, zumo→jugo, patata→papa, melocotón→durazno, bolígrafo→pluma, gafas→lentes.
    Also adjusts vosotros→ustedes for some frequent forms.
    """
    t = text

    # Phrase-first mappings (handle before single-word)
    phrase_rules = [
        # judías verdes → ejotes (keep plural)
        (re.compile(r"\b(judías)\s+verdes\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "ejotes")),
        # ordenador portátil → laptop
        (re.compile(r"\b(ordenador(?:es)?)[\s-]+portátil(?:es)?\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "laptop" + ("s" if m.group(1).lower().endswith("es") else ""))),
        # zumo de naranja → jugo de naranja
        (re.compile(r"\b(zumo)\s+de\s+naranja\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "jugo") + " de naranja"),
        # carnet/carné de conducir → licencia de conducir
        (re.compile(r"\b(carn(?:é|e)t)\s+de\s+conducir\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "licencia") + " de conducir"),
        # ordenador personal → computadora personal
        (re.compile(r"\b(ordenador(?:es)?)\s+personal(?:es)?\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "computadora") + ("s" if m.group(1).lower().endswith("es") else "") + " personal"),
        # patatas fritas → papas fritas
        (re.compile(r"\b(patatas)\s+fritas\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "papas") + " fritas"),
        # autobús urbano → camión urbano
        (re.compile(r"\b(autobús)\s+urbano\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "camión") + " urbano"),
        # aparcamiento subterráneo → estacionamiento subterráneo
        (re.compile(r"\b(aparcamiento)\s+subterráneo\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "estacionamiento") + " subterráneo"),
        # bocadillo de jamón → torta de jamón
        (re.compile(r"\b(bocadillo)\s+de\s+jamón\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "torta") + " de jamón"),
    ]

    for pat, repl in phrase_rules:
        t = pat.sub(repl, t)

    # Extra Mexican Spanish phrase preferences
    extra_phrase_rules = [
        # teléfono(s) móvil(es) → celular(es)
        (re.compile(r"\\b(teléfono(?:s)?)\\s+móvil(?:es)?\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "celular") + ("es" if m.group(1).lower().endswith("s") else "")),
        # pantalón(es) vaquero(s) → pantalón(es) de mezclilla
        (re.compile(r"\\b(pantalón(?:es)?)\\s+vaquero(?:s)?\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "pantalón") + ("es" if m.group(1).lower().endswith("es") else "") + " de mezclilla"),
        # vaqueros (standalone) → pantalones de mezclilla
        (re.compile(r"\\b(vaqueros)\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "pantalones de mezclilla")),
        # tejanos (Spain) → pantalón(es) de mezclilla
        (re.compile(r"\\b(tejano(?:s)?)\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "pantalón") + ("es" if m.group(1).lower().endswith("s") else "") + " de mezclilla"),
        # generic: zumo de X → jugo de X (single-word X)
        (re.compile(r"\\b(zumo)\\s+de\\s+([a-záéíóúüñ]+)\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "jugo") + f" de {m.group(2)}"),
        # carnet/carné de conducir → licencia de conducir
        (re.compile(r"\\b(carn(?:é|e)t)\\s+de\\s+conducir\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "licencia") + " de conducir"),
        # ordenador personal → computadora personal
        (re.compile(r"\\b(ordenador(?:es)?)\\s+personal(?:es)?\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "computadora") + ("s" if m.group(1).lower().endswith("es") else "") + " personal"),
        # patatas fritas → papas fritas
        (re.compile(r"\\b(patatas)\\s+fritas\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "papas") + " fritas"),
        # autobús urbano → camión urbano
        (re.compile(r"\\b(autobús)\\s+urbano\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "camión") + " urbano"),
        # aparcamiento subterráneo → estacionamiento subterráneo
        (re.compile(r"\\b(aparcamiento)\\s+subterráneo\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "estacionamiento") + " subterráneo"),
        # bocadillo de jamón → torta de jamón
        (re.compile(r"\\b(bocadillo)\\s+de\\s+jamón\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "torta") + " de jamón"),
        # goma de mascar → chicle
        (re.compile(r"\\b(goma)\\s+de\\s+mascar\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "chicle")),
        # mando a distancia → control remoto
        (re.compile(r"\\b(mando)\\s+a\\s+distancia\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "control") + " remoto"),
        # ordenador de sobremesa → computadora de escritorio
        (re.compile(r"\\b(ordenador(?:es)?)\\s+de\\s+sobremesa\\b", re.IGNORECASE), lambda m: _case_like(m.group(1), "computadora") + ("s" if m.group(1).lower().endswith("es") else "") + " de escritorio"),
    ]
    for pat, repl in extra_phrase_rules:
        t = pat.sub(repl, t)

    # Helper to pluralize destination per Spanish rules
    def _pluralize(dst_base: str, src_word: str) -> str:
        # if src is plural, make dst plural; else keep singular
        src = src_word.lower()
        is_plural = src.endswith("es") or src.endswith("s") and not src.endswith("és")
        if not is_plural:
            return dst_base
        if dst_base[-1] in "aeiouáéíóú":
            return dst_base + "s"
        return dst_base + "es"

    # Word-level mappings (singular/plural aware)
    word_map = [
        (re.compile(r"\b(ordenador(?:es)?)\b", re.IGNORECASE), "computadora"),
        (re.compile(r"\b(móvil(?:es)?)\b", re.IGNORECASE), "celular"),
        (re.compile(r"\b(zumo(?:s)?)\b", re.IGNORECASE), "jugo"),
        (re.compile(r"\b(patata(?:s)?)\b", re.IGNORECASE), "papa"),
        (re.compile(r"\b(melocotón(?:es)?)\b", re.IGNORECASE), "durazno"),
        (re.compile(r"\b(albaricoque(?:s)?)\b", re.IGNORECASE), "chabacano"),
        (re.compile(r"\b(bolígrafo(?:s)?)\b", re.IGNORECASE), "pluma"),
        (re.compile(r"\b(gafas)\b", re.IGNORECASE), "lentes"),
        (re.compile(r"\b(coche(?:s)?)\b", re.IGNORECASE), "carro"),
        (re.compile(r"\b(judía(?:s)?)\b", re.IGNORECASE), "frijol"),
        (re.compile(r"\b(alubia(?:s)?)\b", re.IGNORECASE), "frijol"),
        (re.compile(r"\b(conducir)\b", re.IGNORECASE), "manejar"),  # infinitive only
        (re.compile(r"\b(vale)\b", re.IGNORECASE), "de acuerdo"),
        (re.compile(r"\b(móvil\s+de\s+datos)\b", re.IGNORECASE), "datos celulares"),
        (re.compile(r"\b(autobús(?:es)?)\b", re.IGNORECASE), "camión"),
        (re.compile(r"\b(autocar(?:es)?)\b", re.IGNORECASE), "camión"),
        (re.compile(r"\b(aparcamiento(?:s)?)\b", re.IGNORECASE), "estacionamiento"),
        (re.compile(r"\b(billete(?:s)?)\b", re.IGNORECASE), "boleto"),
        (re.compile(r"\b(piscina(?:s)?)\b", re.IGNORECASE), "alberca"),
        (re.compile(r"\b(habitación(?:es)?)\b", re.IGNORECASE), "cuarto"),
        (re.compile(r"\b(bocadillo(?:s)?)\b", re.IGNORECASE), "torta"),
        (re.compile(r"\b(auto(?:s)?)\b", re.IGNORECASE), "carro"),
        (re.compile(r"\b(camiseta(?:s)?)\b", re.IGNORECASE), "playera"),
        (re.compile(r"\b(remera(?:s)?)\b", re.IGNORECASE), "playera"),
        (re.compile(r"\b(jersey(?:s)?)\b", re.IGNORECASE), "suéter"),
        (re.compile(r"\b(niño(?:s)?)\b", re.IGNORECASE), "chamaco"),
        (re.compile(r"\b(niña(?:s)?)\b", re.IGNORECASE), "chamaca"),
        (re.compile(r"\b(crío(?:s)?)\b", re.IGNORECASE), "chamaco"),
        (re.compile(r"\b(chaval(?:es)?)\b", re.IGNORECASE), "chamaco"),
        (re.compile(r"\b(dinero)\b", re.IGNORECASE), "lana"),
        (re.compile(r"\b(guay)\b", re.IGNORECASE), "chido"),
        (re.compile(r"\b(genial(?:es)?)\b", re.IGNORECASE), "chido"),
        # pajita(s) → popote(s)
        (re.compile(r"\b(pajita(?:s)?)\b", re.IGNORECASE), "popote"),
        # guisante(s) → chícharo(s)
        (re.compile(r"\b(guisante(?:s)?)\b", re.IGNORECASE), "chícharo"),
        # cacahuete(s) → cacahuate(s)
        (re.compile(r"\b(cacahuete(?:s)?)\b", re.IGNORECASE), "cacahuate"),
        # chuches → dulces
        (re.compile(r"\b(chuches)\b", re.IGNORECASE), "dulces"),
        # apartamento(s) → departamento(s)
        (re.compile(r"\b(apartamento(?:s)?)\b", re.IGNORECASE), "departamento"),
        # camarero(s)/camarera(s) → mesero(s)/mesera(s)
        (re.compile(r"\b(camarero(?:s)?)\b", re.IGNORECASE), "mesero"),
        (re.compile(r"\b(camarera(?:s)?)\b", re.IGNORECASE), "mesera"),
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

    # Basic vosotros → ustedes replacements for frequent forms
    vosotros_rules = [
        (re.compile(r"\bvosotros\b", re.IGNORECASE), "ustedes"),
        (re.compile(r"\bsois\b", re.IGNORECASE), "son"),
        (re.compile(r"\bestáis\b", re.IGNORECASE), "están"),
        (re.compile(r"\btenéis\b", re.IGNORECASE), "tienen"),
        (re.compile(r"\bpodéis\b", re.IGNORECASE), "pueden"),
        (re.compile(r"\bqueréis\b", re.IGNORECASE), "quieren"),
        (re.compile(r"\bvais\b", re.IGNORECASE), "van"),
        # Generic -áis/-éis/-ís -> -an/-en heuristic
        (re.compile(r"\b([a-záéíóúüñ]+?)áis\b", re.IGNORECASE), r"\1an"),
        (re.compile(r"\b([a-záéíóúüñ]+?)éis\b", re.IGNORECASE), r"\1en"),
        (re.compile(r"\b([a-záéíóúüñ]+?)ís\b", re.IGNORECASE), r"\1en"),
    ]
    for pat, repl in vosotros_rules:
        t = pat.sub(repl, t)

    return t


def _ensure_period(line: str) -> str:
    line = line.rstrip()
    if not line:
        return line
    if line[-1] in ".!?":
        return line
    return line + "."


def _starts_with_infinitive(s: str) -> bool:
    s = s.strip()
    m = re.match(r"^([a-záéíóúüñ]+?)(ar|er|ir)\b", s, flags=re.IGNORECASE)
    return bool(m)


def _process_list_item(body: str) -> str:
    """If item is a *standalone* infinitive, convert to usted command.
    If it merely *starts* with an infinitive but has additional words, keep infinitive (non-command).
    Otherwise, treat as command. Always capitalize first word and end with a period."""
    body = body.strip()
    # Fix common MT error: 1st-person preterite used as a command (e.g., "Ayudé" → "Ayude")
    body = re.sub(
        r"^(?P<verb>[a-záéíóúüñ]+)é\b",
        lambda m: m.group('verb') + 'e',
        body,
        flags=re.IGNORECASE
    )

    # Check if body is only an infinitive + optional clitics/punct
    if STANDALONE_INF_CMD_RE.match(_strip_outer_punct(body)):
        converted = convert_standalone_infinitive_lines(body)
        out = converted
    elif _starts_with_infinitive(body):
        # In list context, treat leading infinitive as an intended command (usted)
        out = convert_initial_infinitive_to_usted(body)
    else:
        # Treat as command (imperative) and enforce usted form + clitic rules
        out = enforce_formal(body)
    # Capitalize first character and ensure period
    if out:
        out = out[0].upper() + out[1:]
    out = _ensure_period(out)
    return out


def grammar_check(text: str) -> str:
    """Global cleanup: spacing after punctuation, capitalization at sentence starts,
    and tidy numbered/bulleted lists to commands (usted) vs. infinitives when not commands."""
    # Normalize newlines: handle Windows/Mac mixed newlines gracefully
    t = text.replace("\r\n", "\n").replace("\r", "\n")

    # Process each line to handle list items
    lines = []
    for raw in t.split('\n'):
        m = LIST_ITEM_RE.match(raw)
        if m:
            body = m.group(1)
            processed = _process_list_item(body)
            # Keep original marker spacing normalized to "1. " or "- "
            marker = raw.strip().split()[0]
            if marker[0].isdigit():
                # Normalize to "<num>. <text>"
                num = re.match(r"^(\d+)", marker).group(1)
                lines.append(f"{num}. {processed}")
            else:
                lines.append(f"- {processed}")
        else:
            # Non-list line: if it's a standalone infinitive, convert to usted command first
            tmp = convert_standalone_infinitive_lines(raw)
            cleaned = enforce_formal(tmp)
            cleaned = _fix_sentence_spacing(cleaned)
            cleaned = _capitalize_sentence_starts(cleaned)
            lines.append(cleaned)

    out = "\n".join(lines)
    # Final pass over whole text for spacing & capitalization
    out = _fix_sentence_spacing(out)
    out = _capitalize_sentence_starts(out)
    # Final safety: keep verb lowercase after leading 'Usted '
    out = ensure_lower_after_usted(out)
    return out

# --- Post-processing: enforce lowercase verb after leading 'Usted' ---
USTED_VERB_FIX_RE = re.compile(r"(^|[\.!?]\s+)Usted\s+([A-ZÁÉÍÓÚÜÑ][a-záéíóúüñ]+)\b")


def ensure_lower_after_usted(text: str) -> str:
    """Ensure the word immediately after sentence-start 'Usted ' is lowercase (assumed verb)."""
    def _lower(m: re.Match) -> str:
        lead, word = m.group(1), m.group(2)
        return f"{lead}Usted {word.lower()}"
    return USTED_VERB_FIX_RE.sub(_lower, text)

def enforce_formal(spanish_text):
    """Makes spanish more formal: converts common irregular tú commands and heuristic regular tú->usted, and removes 'te' clitics."""
    text = spanish_text
    # First pass: irregular and hand-tuned mappings (functions handle optional clitics cleanly)
    for pattern, repl in formal_rules:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    # Second pass: regular verbs derived from detected infinitives
    text = tu_to_usted_imperatives(text)
    # Third pass: ensure 'te' clitics become 'se' (both standalone and attached)
    text = replace_te_with_se(text)
    text = replace_tu_with_su(text)
    # Clean stray backrefs and convert tú-like verbs inside 'que' clauses to usted
    text = text.replace("\\1", "")
    text = convert_que_clause_tu_to_usted(text)
    text = convert_present_tu_to_usted(text)
    text = convert_generic_tu_present_starts(text)
    text = convert_puedes_to_puede_usted(text)
    text = convert_eres_to_es_usted(text)
    text = convert_future_conditional_tu_to_usted(text)
    text = convert_como_estas_to_esta_usted(text)
    text = convert_para_ti_to_para_usted(text)
    text = convert_contigo_to_con_usted(text)
    return text


# --- Specific fix: "como/cómo estás" -> "cómo está usted" (with proper accent) ---
COMO_ESTAS_ANY_RE = re.compile(r"\b(c[oó]mo)\s+(est[aá]s|estas)\b", re.IGNORECASE)


def convert_como_estas_to_usted_unicode(text: str) -> str:
    """Normalize any 'como/cómo estás' phrase to 'cómo está usted', preserving capitalization of 'Cómo'."""
    def _repl(m: re.Match) -> str:
        como = m.group(1)
        cap = como[:1].isupper()
        como_out = "Cómo" if cap else "cómo"
        return f"{como_out} está usted"
    return COMO_ESTAS_ANY_RE.sub(_repl, text)


def fix_question_punct_for_como_usted(text: str) -> str:
    """Ensure sentences containing 'cómo está usted' use Spanish question marks: leading '¿' and trailing '?'"""
    # Split into crude sentences, keeping delimiters
    parts = re.split(r"([\.\!\?])", text)
    if not parts:
        return text
    out_parts = []
    for i in range(0, len(parts), 2):
        seg = parts[i]
        delim = parts[i + 1] if i + 1 < len(parts) else ""
        if re.search(r"(?i)cómo está usted|como esta usted", seg):
            # Ensure leading inverted question mark before the phrase
            stripped = seg.lstrip()
            lead_ws = seg[: len(seg) - len(stripped)]
            if not stripped.startswith("¿"):
                stripped = "¿" + stripped
            seg = lead_ws + stripped
            # Force trailing question mark
            delim = "?"
        out_parts.append(seg)
        if i + 1 < len(parts):
            out_parts.append(delim)
    return "".join(out_parts)


def normalize_questions_by_source(text: str, src_has_question: bool) -> str:
    """If the source had no question mark, strip Spanish question punctuation.
    - Remove leading inverted question marks
    - Convert trailing '?' sentence delimiters to '.'
    """
    if src_has_question:
        return text
    parts = re.split(r"([\.\!\?])", text)
    if not parts:
        return text
    out_parts = []
    for i in range(0, len(parts), 2):
        seg = parts[i]
        delim = parts[i + 1] if i + 1 < len(parts) else ""
        seg = seg.replace("¿", "")
        if delim == "?":
            delim = "."
        out_parts.append(seg)
        if i + 1 < len(parts):
            out_parts.append(delim)
    return "".join(out_parts)

def spanish_translation(text):
    """Translate English text to Spanish (MX, formal).
    Tries googletrans with explicit src='en' first. If the result appears
    unchanged (common when googletrans fails silently), retries with
    auto-detected source. Falls back to returning the original text if all
    attempts fail, to avoid breaking callers.
    """
    if Translator is None:
        raise RuntimeError(
            "googletrans is not installed. Please run: pip install googletrans==4.0.0rc1"
        )
    # Prefer explicit English source for reliability
    translate = Translator()
    out_text = ""
    last_err: Optional[Exception] = None
    for _ in range(2):
        try:
            res = translate.translate(text, dest="es", src="en")
            out_text = getattr(res, "text", "") or ""
            break
        except Exception as e:
            last_err = e
            translate = Translator()  # new session and retry
    # If empty or unchanged (likely failure), retry without explicit src
    norm_in = text.strip().lower()
    norm_out = out_text.strip().lower()
    if (out_text == "" or norm_out == norm_in) and text.strip() != "":
        try:
            alt = Translator()
            res2 = alt.translate(text, dest="es")
            out_text2 = getattr(res2, "text", "") or ""
            if out_text2.strip().lower() != norm_in:
                out_text = out_text2
        except Exception:
            pass
    if out_text == "":
        # Fallback: return input unchanged if translation failed; avoid raising
        out_text = text
    # Track whether the source explicitly contained question/exclamation marks
    src_has_question = "?" in text
    src_has_exclaim = "!" in text

    # Regionalize to Mexican Spanish before enforcing formality
    result = apply_mexican_spanish_dialect(out_text)
    # First, enforce usted form and clitic/possessive rules
    formal = enforce_formal(result)
    # Specific salutation fix: "como/cómo estás" -> "cómo está usted"
    formal = convert_como_estas_to_usted_unicode(formal)
    # Only add Spanish question punctuation if the original input had a question mark
    if src_has_question:
        formal = fix_question_punct_for_como_usted(formal)
    else:
        # If the English input had no '?', strip Spanish question punctuation
        formal = normalize_questions_by_source(formal, src_has_question)
    # Then grammar & formatting cleanup (spacing, capitalization, list handling)
    return grammar_check(formal)


def translate_generic(text: str, dest: str = "en", src: Optional[str] = None) -> str:
    """Generic translation using googletrans only (no dialect/formality post-processing)."""
    if Translator is None:
        raise RuntimeError(
            "googletrans is not installed. Please run: pip install googletrans==4.0.0rc1"
        )
    translate = Translator()
    kwargs = {"dest": dest}
    if src:
        kwargs["src"] = src
    out_text = ""
    for _ in range(2):
        try:
            res = translate.translate(text, **kwargs)
            out_text = getattr(res, "text", "") or ""
            break
        except Exception:
            translate = Translator()
    return out_text or text

def show_infinitives(spanish_text):
    infs, counts = list_infinitives(spanish_text)
    print("Infinitives found:")
    for v in sorted(set(infs)):
        print(" -", v)
    print("\nCounts by ending:")
    for k in ('ar', 'er', 'ir'):
        print(f" {k}: {counts[k]}")


def translate_once_from_stdin() -> None:
    """Read all stdin, translate, print result.
    Modes (via argv):
      --raw            Use generic googletrans only (no MX/formal post-process)
      --to <lang>      Destination language code (default: en for --raw, es otherwise)
      --src <lang>     Optional source language code
    Default (no --raw): English → Spanish (MX, formal)
    """
    # very small argv parser
    args = sys.argv[1:]
    raw = "--raw" in args
    to: Optional[str] = None
    src: Optional[str] = None
    if "--to" in args:
        idx = args.index("--to")
        if idx + 1 < len(args):
            to = args[idx + 1]
    if "--src" in args:
        idx = args.index("--src")
        if idx + 1 < len(args):
            src = args[idx + 1]

    source = sys.stdin.read()
    source = source.strip()
    if not source:
        print("")
        return
    try:
        if raw:
            out = translate_generic(source, dest=(to or "en"), src=src)
        else:
            out = spanish_translation(source)
    except Exception as e:
        # Never crash the bridge; return original text as a fallback
        sys.stderr.write(f"translation_failed: {e}\n")
        out = source
    # Print plain text (no extra logs) so callers can capture stdout
    sys.stdout.write(out)


# --- Interactive CLI translation ---

def translate_cli():
    """Simple terminal loop to translate arbitrary text to Spanish (formal usted)."""
    print("\nEnter text to translate to Spanish (formal usted). Press Enter on an empty line or type 'q' to quit.")
    while True:
        try:
            user_text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break
        if user_text == "" or user_text.lower() == "q":
            break
        if user_text.isnumeric():
            print("Please enter real text, not just numbers.")
            continue
        print(spanish_translation(user_text))
        print()

if __name__ == "__main__":
    # Lightweight CLI modes for integration
    # Usage:
    #   python SpanishTranslator_MX.py --stdin                # reads all stdin, EN->ES (MX, formal)
    #   python SpanishTranslator_MX.py --stdin --raw --to en  # generic googletrans to English
    #   python SpanishTranslator_MX.py           # interactive CLI
    if len(sys.argv) > 1 and sys.argv[1] == "--stdin":
        try:
            translate_once_from_stdin()
        except Exception as e:
            sys.stderr.write(f"translation_failed: {e}\n")
            sys.exit(2)
        sys.exit(0)

    # Demo PDF usage (optional): only if pypdf available and test file exists
    try:
        from pypdf import PdfReader  # type: ignore
        import os
        if os.path.exists("test2.pdf"):
            reader = PdfReader("test2.pdf")
            num_pages = len(reader.pages)
            print(f"Number of pages: {num_pages}")
            page = reader.pages[0]
            text = page.extract_text()
            show_infinitives(text)
            translate_text = spanish_translation(text)
            print(translate_text)
    except Exception:
        # Ignore PDF demo errors in CLI mode
        pass

    # Finally, start the interactive loop
    translate_cli()
