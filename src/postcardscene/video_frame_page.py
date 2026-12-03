"""Fixed SceneCanvas document. No media path or launch policy enters markup."""

import base64
import hashlib

_STYLE = """
html, body { margin: 0; width: 100%; height: 100%; overflow: hidden; background: black; }
video { display: block; width: 100%; height: 100%; object-fit: contain; }
"""

_SCRIPT = """
(() => {
    const video = document.querySelector('video');
    let frames = 0;
    let frameTime = null;
    let wantsPlay = false;
    let playing = false;
    let playFailed = false;
    let retired = false;
    let sink = null;
    let routed = false;
    let muted = false;

    function frame(_, metadata) {
        frames++;
        frameTime = metadata.mediaTime;
        if (!retired) video.requestVideoFrameCallback(frame);
    }

    function audioAvailable() {
        return routed && video.sinkId === sink &&
            (video.audioTracks?.length > 0 || video.webkitAudioDecodedByteCount > 0);
    }

    function syncMute() {
        video.muted = retired || !audioAvailable() || muted || !wantsPlay ||
            video.paused || video.ended || Boolean(video.error);
    }

    function prepare([volume, intendedSink]) {
        video.volume = volume / 100;
        sink = intendedSink;
        if (sink && typeof video.setSinkId === 'function') {
            video.setSinkId(sink).then(() => { routed = video.sinkId === sink; }, () => {});
        }
    }

    function play() {
        if (video.ended || wantsPlay) return;
        wantsPlay = true;
        video.play().then(() => { if (wantsPlay) playing = true; }, () => {
            if (wantsPlay) playFailed = true;
        });
    }

    function pause() {
        wantsPlay = playing = false;
        syncMute();
        video.pause();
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
        syncMute();
        const audio = audioAvailable() && !video.ended;
        return {
            accepted, frames, frameTime, playing: playing && !video.paused,
            paused: video.paused, seeking: video.seeking, ended: video.ended,
            error: video.error?.code || (playFailed ? 4 : 0),
            noVideo: video.readyState >= 1 && video.videoWidth === 0,
            position: video.readyState >= 1 ? video.currentTime : null,
            duration: Number.isFinite(video.duration) ? video.duration : null,
            seekable: seekable() && !video.ended, audio,
            muted: audio ? muted : null, volume: audio ? Math.round(video.volume * 100) : null,
        };
    }

    function command(action, value) {
        let accepted = !retired && (action === 'status' || !video.ended);
        if (!accepted) return state(false);
        if (action === 'prepare') prepare(value);
        if (action === 'play') play();
        if (action === 'pause') pause();
        if (action === 'seek') accepted = seek(value);
        if (action === 'mute' || action === 'volume') {
            accepted = audioAvailable();
            if (accepted && action === 'mute') muted = value;
            if (accepted && action === 'volume') video.volume = value / 100;
        }
        return state(accepted);
    }

    window.addEventListener('pagehide', () => {
        retired = true;
        pause();
        video.removeAttribute('src');
        video.load();
    }, {once: true});
    for (const event of ['pause', 'ended', 'error']) video.addEventListener(event, syncMute);
    window.postcardVideo = command;
    video.muted = true;
    video.requestVideoFrameCallback(frame);
    video.src = 'media';
})();
"""


def _hash(content):
    return base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()


PAGE = (
    '<!doctype html><html><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    f"<title>Video frame</title><style>{_STYLE}</style></head>"
    f'<body><video preload="auto" muted playsinline disablepictureinpicture></video>'
    f"<script>{_SCRIPT}</script></body></html>"
).encode()

CSP = (
    "default-src 'none'; media-src 'self'; "
    f"style-src 'sha256-{_hash(_STYLE)}'; script-src 'sha256-{_hash(_SCRIPT)}'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
