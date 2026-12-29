"""Bundled offline clock in the trusted Canvas, without a delivery server."""

import base64
import hashlib
import json
from pathlib import Path

_STYLE = """
html, body { margin: 0; width: 100%; height: 100%; background: black; overflow: hidden; }
main { position: absolute; inset: 7%; }
section {
    position: absolute; width: max-content; max-width: 100%; text-align: center;
    overflow-wrap: anywhere; font: clamp(16px, 2.4vmin, 46px)/1.35 system-ui, sans-serif;
    color: #777; animation: drift 256s linear infinite;
}
section[hidden] { display: none; }
time { display: block; font-size: 1.65em; font-variant-numeric: tabular-nums; }
@keyframes drift {
    0%, 100% { left: 0%; top: 0%; transform: translate(0%, 0%); }
    25% { left: 100%; top: 18%; transform: translate(-100%, -18%); }
    50% { left: 82%; top: 100%; transform: translate(-82%, -100%); }
    75% { left: 0%; top: 82%; transform: translate(0%, -82%); }
}
"""

_SCRIPT = (
    (Path(__file__).parents[2] / "web/static/weather-card.js").read_text()
    + """
(() => {
    const group=document.querySelector("section");
    const panel=document.createElement("div");
    panel.style.margin="auto";
    group.append(panel);
    let current,options;
    function layout(){
        panel.replaceChildren();
        if(!current)return;
        const w=Math.floor(innerWidth*.6);
        const h=Math.floor(Math.min(innerHeight*.4,innerHeight*.76-group.offsetHeight));
        if(h<=0)return;
        const layer={weather:current,configuration:options,muted:true};
        WeatherCard.paint(panel,layer,[0,0,w,h],Math.min(innerWidth,innerHeight),[]);
        if(group.offsetWidth>innerWidth*.76||group.offsetHeight>innerHeight*.76)panel.replaceChildren();
    }
    const read=WeatherCard.reader((b,packet)=>{
        current=b;
        options={...WeatherCard.defaults,units:packet?.units};
        layout();
    });
    window.postcardWeather=(packets,base)=>{read(packets[0],base);return true};
    addEventListener("resize",layout);
    new MutationObserver(layout).observe(document.querySelector("#date"),{childList:true});
})();
(() => {
    const time = document.querySelector('time');
    const date = document.querySelector('#date');
    let clock, calendar, lastMinute;
    function update() {
        const now = new Date();
        const minute = Math.floor(now.getTime() / 60000);
        if (!clock || minute === lastMinute) return;
        lastMinute = minute;
        time.textContent = clock.format(now);
        date.textContent = calendar.format(now);
    }
    window.postcardUtilityTimezone = (timeZone) => {
        const nextClock = new Intl.DateTimeFormat('en-GB', {
            timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
        });
        const nextCalendar = new Intl.DateTimeFormat('en-GB', {
            timeZone, weekday: 'long', year: 'numeric', month: 'long', day: 'numeric',
        });
        clock = nextClock;
        calendar = nextCalendar;
        lastMinute = undefined;
        update();
        document.querySelector('section').hidden = false;
        return true;
    };
    setInterval(update, 1000);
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
        '<main><section hidden><time></time><div id="date"></div></section></main>'
        f"<script>{_SCRIPT}</script></html>"
    )
    return "data:text/html;base64," + base64.b64encode(page.encode()).decode()


UTILITY_PAGE = _utility_page()


def timezone_expression(timezone):
    return (
        f"window === window.top && location.href === {json.dumps(UTILITY_PAGE)} && "
        f"window.postcardUtilityTimezone?.({json.dumps(timezone)}) === true"
    )
