"""Fixed SceneCanvas document. No media path or launch policy enters markup."""

import base64
import hashlib

from postcardscene.graphics.chromium._publication import GATE

_STYLE = """
html, body { margin: 0; width: 100%; height: 100%; overflow: hidden; background: black; }
video { display: block; width: 100%; height: 100%; object-fit: contain; }
body[data-prepared] video { opacity: 0; }
"""

VIDEO_CONTROLLER = """
(() => {
    const video = document.querySelector('video');
    let frames = 0;
    let frameTime = null;
    let wantsPlay = false;
    let playing = false;
    let playFailed = false;
    let retired = false;
    let audioVolume = null;
    let audioMuted = false;

    function frame(_, metadata) {
        frames++;
        frameTime = metadata.mediaTime;
        if (!retired) video.requestVideoFrameCallback(frame);
    }

    function play() {
        if (video.ended || wantsPlay) return;
        wantsPlay = true;
        video.muted = audioVolume === null || audioMuted;
        video.play().then(() => { if (wantsPlay) playing = true; }, () => {
            video.muted = true;
            if (wantsPlay) playFailed = true;
        });
    }

    function pause() {
        wantsPlay = playing = false;
        video.muted = true;
        video.pause();
    }

    function audioAvailable() {
        return audioVolume !== null && video.webkitAudioDecodedByteCount > 0;
    }

    function audio(action, value) {
        if (action === 'arm_audio' && !wantsPlay && video.paused) {
            audioVolume = value;
            video.volume = value / 100;
            return true;
        }
        if (action === 'drop_audio') {
            audioVolume = null;
            video.muted = true;
            return true;
        }
        if (!audioAvailable()) return false;
        if (action === 'set_volume') {
            audioVolume = value;
            video.volume = value / 100;
        } else if (action === 'mute' || action === 'unmute') {
            audioMuted = action === 'mute';
            video.muted = !wantsPlay || video.paused || audioMuted;
        } else return false;
        return true;
    }

    function seekable() {
        return Number.isFinite(video.duration) && video.duration > 0 &&
            video.seekable.length > 0;
    }

    function seek(delta) {
        if (!seekable()) return false;
        const ranges = video.seekable;
        const first = ranges.start(0);
        const end = Math.min(video.duration, ranges.end(ranges.length - 1));
        // Keep a seek past the end just inside the timeline so resuming can't
        // restart at zero. Only the media element determines natural EOF.
        const next = video.currentTime + delta;
        const target = Math.max(first, next >= end ? end - 0.05 : next);
        if (Math.abs(target - video.currentTime) < 0.001) return true;
        for (let i = 0; i < ranges.length; i++) {
            if (ranges.start(i) <= target && target <= ranges.end(i)) {
                video.currentTime = target;
                return true;
            }
        }
        return false;
    }

    function state(accepted) {
        const available = audioAvailable() && !video.ended;
        return {
            accepted, frames, frameTime, playing: playing && !video.paused,
            paused: video.paused, seeking: video.seeking, ended: video.ended,
            error: video.error?.code || (playFailed ? 4 : 0),
            noVideo: video.readyState >= 1 && video.videoWidth === 0,
            position: video.readyState >= 1 ? video.currentTime : null,
            duration: Number.isFinite(video.duration) ? video.duration : null,
            seekable: seekable() && !video.ended,
            audioAvailable: available,
            muted: available ? audioMuted : null,
            volume: available ? audioVolume : null,
        };
    }

    function command(action, value) {
        let accepted = !retired && (action === 'status' || !video.ended);
        if (!accepted) return state(false);
        if (action === 'play') play();
        else if (action === 'pause') pause();
        else if (action === 'seek') accepted = seek(value);
        else if (action !== 'status') accepted = audio(action, value);
        return state(accepted);
    }

    window.addEventListener('pagehide', () => {
        retired = true;
        pause();
        video.removeAttribute('src');
        video.load();
    }, {once: true});
    window.postcardVideo = command;
"""
_SCRIPT = (
    VIDEO_CONTROLLER
    + """    const readyToPublish = () => !retired && !wantsPlay && frames > 0
        && video.isConnected && video.paused && video.muted
        && !video.ended && !video.seeking && !video.error && video.readyState >= 2;
    /* PUBLICATION */
    video.muted = true;
    video.requestVideoFrameCallback(frame);
    video.src = 'media';
})();
"""
)


def _hash(content):
    return base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()


def video_page(guarded=False):
    script = _SCRIPT.replace("/* PUBLICATION */", GATE if guarded else "")
    body = "<body data-prepared>" if guarded else "<body>"
    page = (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Video frame</title><style>{_STYLE}</style></head>"
        f'{body}<video preload="auto" muted playsinline disablepictureinpicture></video>'
        f"<script>{script}</script></body></html>"
    )
    csp = (
        "default-src 'none'; media-src 'self'; "
        f"style-src 'sha256-{_hash(_STYLE)}'; script-src 'sha256-{_hash(script)}'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return page.encode(), csp


PAGE, CSP = video_page()
