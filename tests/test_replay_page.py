"""The replay as one page without a server."""

import json
import re
import sys

from tenfence.attack import attack
from tenfence.settings import REPO

sys.path.insert(0, str(REPO / "check"))
from replay_page import replay_page


def test_the_page_holds_the_attack_and_asks_no_server(settings):
    steps = attack(None, settings)
    page = replay_page(steps)
    assert json.loads(re.search(r"const STEPS = (.*);\n", page)[1]) == steps
    assert "url(/" not in page and 'src="' not in page
