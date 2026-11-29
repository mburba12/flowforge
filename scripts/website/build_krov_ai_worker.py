"""Build the website's Krov AI Worker (cloudflare/krov-ai-worker/worker.js) from its template
and the app's public guide. Run after changing src/flowforge/assistant/guide.md:

    python scripts/website/build_krov_ai_worker.py

Only the product guide goes in: the website assistant never sees any account data.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from flowforge.assistant.knowledge import topics  # noqa: E402

# Topics about the in-app assistant describe a signed-in person's data; the website
# assistant explains itself in its own instructions instead.
SKIP = {"Krov AI (this assistant)"}
FOLDER = ROOT / "cloudflare" / "krov-ai-worker"


def main() -> None:
    data = [{"title": t.title, "text": t.text} for t in topics() if t.title not in SKIP]
    template = (FOLDER / "worker.template.js").read_text(encoding="utf-8")
    marker = "/*TOPICS*/ []"
    if marker not in template:
        sys.exit("worker.template.js has no /*TOPICS*/ [] marker")
    body = json.dumps(data, ensure_ascii=False, indent=1)
    (FOLDER / "worker.js").write_text(
        template.replace(marker, body), encoding="utf-8", newline="\n"
    )
    print(f"worker.js: {len(data)} guide topics")


if __name__ == "__main__":
    main()
