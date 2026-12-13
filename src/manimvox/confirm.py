"""When manimvox may do something big (download a model) without asking, and how it asks."""
from __future__ import annotations

from collections.abc import Callable, Mapping

ONLINE_QUESTION = "Send the narration text to"  # how every online-voice question starts, so a caller can tell it apart
ASSUME_YES = "MANIMVOX_ASSUME_YES"  # yes to downloads and licence prompts
ALLOW_ONLINE = "MANIMVOX_ALLOW_ONLINE"  # yes to sending narration to an online voice: a separate choice
UPLOAD_QUESTION = "Send shot"  # how every question about rendering a shot elsewhere starts
ALLOW_UPLOAD = "MANIMVOX_ALLOW_UPLOAD"  # yes to sending a shot's scene and files to a render farm or cloud GPU


def env_agrees(prompt: str, env: Mapping[str, str]) -> bool:
    """Whether the environment already answers yes: MANIMVOX_ALLOW_ONLINE=1 for an online voice,
    MANIMVOX_ALLOW_UPLOAD=1 for rendering a shot elsewhere, MANIMVOX_ASSUME_YES=1 for anything else. ASSUME_YES alone
    never sends narration or a project's files anywhere, so setting it for downloads changes neither."""
    if prompt.startswith(ONLINE_QUESTION):
        return env.get(ALLOW_ONLINE) == "1"
    if prompt.startswith(UPLOAD_QUESTION):
        return env.get(ALLOW_UPLOAD) == "1"
    return env.get(ASSUME_YES) == "1"


def make_confirm(assume_yes: bool, env: Mapping[str, str], stdin) -> Callable[[str], bool]:
    """`assume_yes` is --yes, given for this one command: it answers every question, an online voice included."""

    def confirm(prompt: str) -> bool:
        if assume_yes or env_agrees(prompt, env):
            return True
        if not stdin.isatty():
            return False  # an agent or CI: never block on input
        return input(f"{prompt} [y/N] ").strip().lower().startswith("y")

    return confirm
