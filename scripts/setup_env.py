"""Create local credentials and preserve existing values without displaying them."""

import os
import re
from pathlib import Path
from secrets import token_urlsafe

env = Path(".env")
if not env.exists():
    env.touch(mode=0o600)
    env.write_text(Path(".env.example").read_text())
text = env.read_text()
for key in ("POSTGRES_PASSWORD", "SESSION_SIGNING_KEY"):
    existing = re.search(rf"^(?:export\s+)?{key}=(.*)$", text, re.MULTILINE)
    if existing and existing[1].strip() not in {"", "''", '""'}:
        continue
    entry = f"{key}={token_urlsafe(36)}"
    text = (
        text[: existing.start()] + entry + text[existing.end() :]
        if existing
        else text.rstrip() + f"\n{entry}\n"
    )
if text != env.read_text():
    env.write_text(text)
os.chmod(env, 0o600)
