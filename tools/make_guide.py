"""Turn docs/HOW_TO.md into a PDF with Microsoft Edge or Chrome.

Run from the project folder, after tools/guide_images.py:
    .venv\\Scripts\\python.exe -m pip install markdown-it-py
    .venv\\Scripts\\python.exe tools/make_guide.py
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]; DOCS = ROOT / "docs"; PDF = ROOT / "dist" / "Network-Provisioning-Studio-How-To.pdf"
ONLINE = "https://github.com/Floyd1551/Network_Provisioning_Studio/blob/main/docs/"
STYLE = """
@page { size: Letter; margin: 17mm 18mm 18mm; @bottom-right { content: counter(page); font: 9pt 'Segoe UI'; color: #5b666c; } @bottom-left { content: 'Network Provisioning Studio, how to use it'; font: 9pt 'Segoe UI'; color: #5b666c; } }
body { font: 10.5pt/1.5 'Segoe UI', sans-serif; color: #1c2529; margin: 0; }
h1, h2, h3 { font-family: Bahnschrift, 'Segoe UI', sans-serif; font-weight: 600; line-height: 1.2; break-after: avoid; }
h1 { font-size: 27pt; margin: 0 0 10pt; } h2 { font-size: 17pt; margin: 22pt 0 7pt; padding-top: 7pt; border-top: 2.5pt solid #2b7fb0; } h3 { font-size: 12.5pt; margin: 14pt 0 4pt; }
p, li { orphans: 3; widows: 3; } p { margin: 6pt 0; } li { margin: 3pt 0; } ol, ul { padding-left: 19pt; margin: 5pt 0; }
a { color: #14618f; } code { font: 9.5pt Consolas, monospace; background: #eef2f4; padding: 0 3pt; }
figure { margin: 9pt 0; break-inside: avoid; break-before: avoid; } figure img { display: block; max-width: 100%; max-height: 104mm; } figcaption { font-size: 9pt; color: #5b666c; margin-top: 3pt; }
figure.dialog img { max-height: 84mm; max-width: 125mm; }
.n { display: inline-block; min-width: 12.5pt; height: 12.5pt; border-radius: 50%; background: #d6336c; color: #fff; font: 700 8.5pt/12.5pt 'Segoe UI'; text-align: center; }
table { border-collapse: collapse; width: 100%; margin: 8pt 0; } th, td { text-align: left; vertical-align: top; padding: 4.5pt 7pt; border-bottom: .7pt solid #c9d2d6; } th { background: #e8eef1; } tr { break-inside: avoid; } td:first-child { width: 31%; font-weight: 600; }
.keep { break-before: page; border-top: 0; } ul.check { list-style: none; padding-left: 0; } ul.check li { margin: 8pt 0; }
"""


def page():
    html = MarkdownIt("commonmark").enable("table").render((DOCS / "HOW_TO.md").read_text(encoding="utf-8"))
    def slug(match):
        text = re.sub("<[^>]+>", "", match[2]); return f'<h{match[1]} id="{re.sub(r"[^a-z0-9 -]", "", text.lower()).replace(" ", "-")}">{match[2]}</h{match[1]}>'
    html = re.sub(r"<h([23])>(.*?)</h\1>", slug, html)
    wide = {"start", "device", "port", "staged", "trial", "saved", "plan", "addresses", "history", "settings", "tools", "sfp", "replace", "health"}
    html = re.sub(r'<p><img src="([^"]+/([^/"]+)\.png)" alt="([^"]*)" ?/?></p>', lambda m: f'<figure class="{"window" if m[2] in wide else "dialog"}"><img src="{(DOCS / m[1]).as_uri()}" alt="{m[3]}"><figcaption>{m[3]}</figcaption></figure>', html)
    html = re.sub(r"\((\d)\)", r'<span class="n">\1</span>', html)
    html = re.sub(r'href="([A-Z_]+\.md)"', rf'href="{ONLINE}\1"', html)
    html = html.replace("[ ] ", "&#9744;&ensp;").replace("<ul>\n<li>&#9744;", '<ul class="check">\n<li>&#9744;').replace('<h2 id="13-', '<h2 class="keep" id="13-')
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>How to use Network Provisioning Studio</title><style>{STYLE}</style></head><body>{html}</body></html>'


def main():
    programs = [Path(os.environ.get(place, "")) / name for place in ("ProgramFiles(x86)", "ProgramFiles") for name in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe")]
    browser = next((p for p in programs if p.is_file()), None)
    if not browser: sys.exit("Microsoft Edge or Google Chrome is needed to make the PDF.")
    PDF.parent.mkdir(exist_ok=True); PDF.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        source = Path(folder) / "guide.html"; source.write_text(page(), encoding="utf-8")
        subprocess.run([str(browser), "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={folder}/profile", "--allow-file-access-from-files", f"--print-to-pdf={PDF}", source.as_uri()], check=True, capture_output=True, timeout=120)
    if not PDF.is_file(): sys.exit("The browser did not write the PDF.")
    print(f"Created {PDF} ({PDF.stat().st_size // 1024} KB)")


if __name__ == "__main__": main()
