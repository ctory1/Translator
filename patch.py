from pathlib import Path
p = Path('app/summarizer.html')
text = p.read_text()
old = "        function normalizeSummary(text) {\n          const out = [];\n          for (const raw of text.split(/\\r?\\n+/)) {\n            let line = raw.trim();\n            if (!line) continue;\n            // Drop lines that are just separators made of dashes/bullets\n            if (/^[-\\u2013\\u2014*???\\s]+$/.test(line)) continue;\n            // Strip leading bullet-like markers once\n            line = line.replace(/^[-\\u2013\\u2014*???]+\\s*/, "");\n            if (!line) continue;\n            out.push(/^-\\s+/.test(line) ? line : "- " + line);\n          }\n          return out.join("\\n");\n        }\n"
new = "        function normalizeSummary(text) {\n          return text\n            .split(/\\r?\\n+/)\n            .map((line) => line.trim())\n            .filter(Boolean)\n            .map((line) => (/^-\\s+/.test(line) ? line : "- " + line))\n            .join("\\n");\n        }\n"
if old not in text:
    raise SystemExit('pattern not found')
p.write_text(text.replace(old, new))
