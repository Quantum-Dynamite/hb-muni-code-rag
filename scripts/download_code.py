"""Download the Hermosa Beach Municipal Code as one Word file from enCodePlus.

This is the same file you get from the "Export MSWord" button on the code's
table-of-contents page. It is one request for one file, not a crawl: the
site's robots.txt asks automated tools not to crawl /regs/, so this project
never walks the site page by page.

Usage:
    uv run scripts/download_code.py

Writes data/raw/hermosa-beach-code.docx and data/raw/SOURCE.txt (when and
where the file came from, so answers can say how current the code is).
"""

from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

EXPORT_URL = (
    "https://online.encodeplus.com/regs/hermosabeach-ca/"
    "export2doc.aspx?doctype=d&tocid=001"
)
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
OUT_FILE = RAW_DIR / "hermosa-beach-code.docx"


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    request = Request(EXPORT_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=600) as response:
        data = response.read()

    # A .docx file is a zip archive, and zip archives start with "PK".
    if not data.startswith(b"PK"):
        raise SystemExit("The download is not a Word file. Check the export link.")

    OUT_FILE.write_bytes(data)
    downloaded_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    (RAW_DIR / "SOURCE.txt").write_text(
        f"source: {EXPORT_URL}\n"
        f"downloaded: {downloaded_at}\n"
        f"bytes: {len(data)}\n"
    )
    print(f"Saved {len(data):,} bytes to {OUT_FILE}")


if __name__ == "__main__":
    main()
