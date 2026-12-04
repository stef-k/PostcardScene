"""Narrow host audio authority for the qualified Raspberry Pi HDMI outputs."""

import os
from pathlib import Path

HDMI_CARDS = {"HDMI-A-1": "vc4hdmi0", "HDMI-A-2": "vc4hdmi1"}


def hdmi_audio_ready(alsa_card):
    """Check that the configured Pi PCM is accessible and advertises HDMI LPCM."""
    if alsa_card not in HDMI_CARDS.values():
        return False
    try:
        card = (Path("/proc/asound") / alsa_card).resolve(strict=True)
        if not card.name.startswith("card") or not card.name[4:].isdigit():
            return False
        eld = (card / "eld#0").read_text().splitlines()
    except OSError:
        return False
    return any(
        line.split(maxsplit=1)[-1] == "[0x1] LPCM"
        for line in eld
        if "_coding_type" in line
    ) and os.access(f"/dev/snd/pcmC{card.name[4:]}D0p", os.W_OK)
