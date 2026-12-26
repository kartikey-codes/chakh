"""Saves the prompts in the code to Langfuse as the version the live site uses: `python -m scripts.prompts`.

Run it after the evals pass and the code is deployed. A prompt that hasn't changed is skipped.
"""

from langfuse.api import NotFoundError

from app.config import settings
from app.prompts import LIVE, PROMPTS
from app.tracing import langfuse


def main() -> None:
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        raise SystemExit("Set the LANGFUSE_ keys in backend/.env first.")
    for name, text in PROMPTS.items():
        try:
            live = langfuse.get_prompt(name, label=LIVE, cache_ttl_seconds=0)
        except NotFoundError:
            live = None
        if live and live.prompt == text:
            print(f"{name}: version {live.version} is already live")
            continue
        saved = langfuse.create_prompt(name=name, prompt=text, labels=[LIVE])
        print(f"{name}: version {saved.version} is live now")


if __name__ == "__main__":
    main()
