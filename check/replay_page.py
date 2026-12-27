"""Writes the replay as one web page that needs no server, for people who only have a link.

Run it on a built store with: uv run python check/replay_page.py --store out
It writes docs/index.html, with the same steps that `tenfence serve --demo` shows, and no patient rows.
Only for made-up patients, because the left side shows what the usual rule gives away.
"""

import argparse
import base64
import json
from pathlib import Path

from tenfence.attack import attack
from tenfence.settings import PACKAGE, REPO, load_settings

CODE = "https://github.com/heyitsgautham/tenfence"
NOTE = f"""<p class="note">A recording of the real program on synthetic patients. The app itself isn't online,
because its store stays with the data owner. <a href="{CODE}">Run it yourself</a></p>
<style>.note {{ margin: 0; padding: .7rem 1rem; text-align: center; background: #16211D; color: #F7F8F5; }}
.note a {{ color: inherit; }} nav a, #ask {{ display: none; }}</style>"""


def replay_page(steps: dict) -> str:
    """Return page.html with the fonts and the attack's steps inside it, and only the replay on show."""
    page = (PACKAGE / "page.html").read_text("utf-8")
    for font in (PACKAGE / "fonts").glob("*.woff2"):
        inside = base64.b64encode(font.read_bytes()).decode()
        page = page.replace(f"url(/fonts/{font.name})", f"url(data:font/woff2;base64,{inside})")
    data = json.dumps(steps).replace("<", "\\u003c")  # so no text can end the script
    # The page asks a server for its data, so answer it from here.
    answer = f"""<script>
history.replaceState(null, "", "#replay");
const STEPS = {data};
window.fetch = async path => path === "/demo/attack" ? Response.json(STEPS) : new Response(null, {{status: 404}});
</script>"""
    return page.replace("<body>", f"<body>\n{NOTE}\n{answer}", 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", type=Path, required=True, help="the out folder of a run on made-up patients")
    page = REPO / "docs" / "index.html"
    page.write_text(replay_page(attack(parser.parse_args().store, load_settings())), "utf-8")
    print(f"Wrote {page.relative_to(REPO)}, {page.stat().st_size // 1024} KB.")
