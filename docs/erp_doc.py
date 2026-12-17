r"""Keeps ERP_ARCHITECTURE.md up to date automatically (no install needed, Python 3.9+).
Put this file in  <project>\docs\  next to ERP_ARCHITECTURE.md.   <project> = the folder above docs (e.g. C:\ERP\wellserve-erp)

  python docs\erp_doc.py manifest              rescan all project files -> rewrite the "File manifest" section (sizes, dates, hashes)
  python docs\erp_doc.py log "text"            add a dated line to the Development log
  python docs\erp_doc.py resume "text"         replace the RESUME POINT block (what to do next)
  python docs\erp_doc.py all "text"            log + manifest in one go (use after every finished step)
"""
import datetime, hashlib, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MD = os.path.join(HERE, "ERP_ARCHITECTURE.md")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".next", "_incoming", "venv", ".venv", "dist", "build"}
SKIP_EXT = {".db", ".pyc", ".zip", ".pdf", ".log", ".sqlite", ".sqlite3"}

def now(): return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

def read(): return open(MD, encoding="utf-8").read()

def write(s):
    s = re.sub(r"(?m)^Last updated: .*$", "Last updated: " + now(), s, count=1)
    open(MD, "w", encoding="utf-8", newline="\n").write(s)

def replace_block(s, name, body):
    a, b = "<!-- %s:START -->" % name, "<!-- %s:END -->" % name
    if a not in s or b not in s: sys.exit("Marker %s not found in the md file" % name)
    i, j = s.index(a) + len(a), s.index(b)
    return s[:i] + "\n" + body.strip("\n") + "\n" + s[j:]

def manifest():
    rows, total = [], 0
    for d, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            p = os.path.join(d, f)
            if os.path.splitext(f)[1].lower() in SKIP_EXT or os.path.abspath(p) == MD: continue
            data = open(p, "rb").read(); total += 1
            rows.append("| `%s` | %s | %s | %s |" % (os.path.relpath(p, ROOT).replace("\\", "/"), len(data),
                datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M"), hashlib.sha256(data).hexdigest()[:10]))
    body = "Scanned %s - %d files (databases, PDFs, zips excluded)\n\n| File | Bytes | Modified | SHA256 |\n|---|---|---|---|\n%s" % (now(), total, "\n".join(rows))
    write(replace_block(read(), "MANIFEST", body)); print("manifest updated:", total, "files")

def log(text):
    s = read(); a, b = "<!-- LOG:START -->", "<!-- LOG:END -->"
    i = s.index(b); s = s[:i] + "- %s · %s\n" % (now(), text) + s[i:]
    write(s); print("log added")

def resume(text):
    write(replace_block(read(), "RESUME", "**Updated %s**\n\n%s" % (now(), text))); print("resume point updated")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    arg = " ".join(sys.argv[2:])
    if cmd == "manifest": manifest()
    elif cmd == "log" and arg: log(arg)
    elif cmd == "resume" and arg: resume(arg)
    elif cmd == "all" and arg: log(arg); manifest()
    else: print(__doc__)
