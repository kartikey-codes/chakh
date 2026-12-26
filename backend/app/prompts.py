"""Genie's prompts. They are written and tested here in the code, and the live site can use any tested version.

`python -m scripts.prompts` saves the ones in agent.py to Langfuse as a new version. Langfuse then links every reply to
the version behind it, and an older version can be put back on the live site there, without a deploy. If Langfuse can't
be reached, the prompt in the code is used. No rule that protects people depends on a prompt.
"""

from anyio import to_thread
from langfuse.api import Prompt_Text
from langfuse.model import TextPromptClient

from . import tracing
from .agent import PROMPT, READ
from .config import settings

PROMPTS = {"genie-talk": PROMPT, "genie-read": READ}
LIVE = "production"  # the label that decides which version the live site uses


async def get_prompt(name: str) -> TextPromptClient:
    """The SDK keeps a prompt for a while and refreshes it in the background, so only the first request waits."""
    in_code = PROMPTS[name]
    if not (settings.is_https and settings.langfuse_public_key):  # at home, always test what is in the code
        return TextPromptClient(
            Prompt_Text(name=name, version=0, prompt=in_code, labels=[], tags=[], config={}),
            is_fallback=True,
        )
    return await to_thread.run_sync(
        lambda: tracing.langfuse.get_prompt(
            name, label=LIVE, fallback=in_code, cache_ttl_seconds=300, fetch_timeout_seconds=3, max_retries=0
        )
    )
