"""Bundled offline clock in the trusted Canvas, without a delivery server."""

import base64
import hashlib
import json
from pathlib import Path

_STYLE = """
html, body { margin: 0; width: 100%; height: 100%; background: black; overflow: hidden; }
main { position: absolute; inset: 7%; }
"""

_STATIC = Path(__file__).parents[2] / "web/static"
_SCRIPT = (
    (_STATIC / "weather-card.js").read_text()
    + (_STATIC / "utility.js").read_text()
    + """
(() => {
    const identity=Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    window.postcardPublicationSample=()=>[identity,performance.now()];
    const group=document.querySelector("section");
    const surface=Utility.mount(group);
    let rows=[],zone,base=0;
    function draw(){
        if(zone)surface.show({rows,zone,base,w:innerWidth,h:innerHeight});
        return true;
    }
    window.postcardWeather=(view,start)=>{
        rows=view.rows;
        base=start;
        return draw();
    };
    window.postcardUtilityTimezone=value=>{
        zone=value;
        return draw();
    };
    addEventListener("resize",draw);
    setInterval(surface.tick,1000);
})();
"""
)


def _digest(content):
    return base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()


def _utility_page():
    policy = (
        f"default-src 'none'; script-src 'sha256-{_digest(_SCRIPT)}'; "
        f"style-src 'sha256-{_digest(_STYLE)}'; base-uri 'none'; form-action 'none'"
    )
    page = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
        f"<title>PostcardScene utility</title><style>{_STYLE}</style>"
        "<main><section></section></main>"
        f"<script>{_SCRIPT}</script></html>"
    )
    return "data:text/html;base64," + base64.b64encode(page.encode()).decode()


UTILITY_PAGE = _utility_page()


def timezone_expression(timezone):
    return (
        f"window === window.top && location.href === {json.dumps(UTILITY_PAGE)} && "
        f"window.postcardUtilityTimezone?.({json.dumps(timezone)}) === true"
    )
