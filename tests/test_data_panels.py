"""Feed eligibility, JSON field withdrawal and both trusted display surfaces."""

import threading
import time
from email.utils import formatdate

import pytest
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import cdp
from test_static_canvas import action, evaluate, fit_pair, machine_at

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene import saver
from postcardscene.connections import data, mappings, records
from postcardscene.connections.headlines import headlines
from postcardscene.connections.observations import Observation
from postcardscene.runtime.connections import Connections
from postcardscene.runtime.panels import Rotation, first
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import select_sequence

FEED = dict(
    version=1,
    kind="feed",
    origin="https://news.example:443",
    path="/news",
    auth="anonymous",
    credit="News",
    days=7,
    minutes=15,
    limit=1,
    network="public",
)
FIELD = dict(
    path="/rates/0/a~1b~0",
    parents="oao",
    id="a" * 32,
    label="Rate",
    format="number",
    type="string",
    decimals=2,
    unit="USD",
)
FLAG = dict(
    FIELD,
    id="b" * 32,
    path="/open",
    parents="o",
    type="boolean",
    label="Open",
    unit="",
    format="text",
)
JSON = {k: v for k, v in FEED.items() if k not in ("days", "limit")} | dict(
    kind="mapped_json", fields=[FIELD, FLAG]
)
SAMPLE = b'{"rates":[{"a/b~":"1.225"}],"open":false,"api_key":{"x":1}}'


def feed(*items):
    body = "".join(
        f"<item><title>{title}</title><pubDate>{formatdate(date)}</pubDate></item>"
        for title, date in items
    )
    return ('<rss version="2.0"><channel>' + body + "</channel></rss>").encode()


def test_envelope_and_selection():
    now = 1800000000
    assert not headlines(feed(("old", now - 8 * 86400), ("", now)), FEED, now)["titles"]
    for raw in [feed(("", now)), b"<!DOCTYPE rss>" + feed(), b"<rss/>", b"<feed/>"]:
        with pytest.raises(ValueError):
            headlines(raw, FEED, now)
    atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title type="html">&lt;b&gt;你好&lt;/b&gt; world</title></entry></feed>'.encode()
    assert headlines(atom, dict(FEED, days=0), now)["titles"] == [
        dict(title="你好 world", date=None)
    ]
    assert headlines(atom, FEED, now)["missing"] == 1
    repeated = feed(("市場", now), ("市場", now), ("Αθήνα", now))
    titles = headlines(repeated, dict(FEED, limit=2), now)["titles"]
    assert [t["title"] for t in titles] == ["市場", "Αθήνα"]
    for url in [
        "https://news.example/../x",
        "https://news.example/?api-key=v",
        "https://news.example/a?a=x&A=y",
        "https://news.example/a%20",
    ]:
        with pytest.raises(ValueError):
            data.endpoint(url)


def test_partial_recovery_and_echo():
    c = dict(JSON, inspect=True)
    assert [r["path"] for r in mappings.mapped(SAMPLE, c, b"")["rows"]] == [
        FIELD["path"],
        "/open",
    ]
    for raw in (
        b'{"api-key":123456}',
        b'{"x":1.123456e2}',
        b'{"123456":0}',
        b'{"x":"123456"}',
    ):
        for config in (c, JSON):
            with pytest.raises(ValueError):
                mappings.mapped(raw, config, b"123456")
    for body, expected in [
        (SAMPLE, "1.22 USD"),
        (SAMPLE.replace(b'"1.225"', b"null"), None),
        (SAMPLE.replace(b'"1.225"', b"3"), None),
        (SAMPLE, "1.22 USD"),
    ]:
        values = mappings.mapped(body, JSON, b"")["values"]
        assert values[FIELD["id"]].get("value") == expected
        assert values[FLAG["id"]]["value"] == "No"
    assert mappings.render("-0.001", FIELD) == "0.00 USD"
    assert mappings.render("0.125", dict(FIELD, format="fraction", unit="")) == "12.50%"
    assert mappings.render("1.235", dict(FIELD, format="currency")) == "USD 1.24"
    reordered = b'{"rates":[{"a/b~":"2"},{"a/b~":"1.225"}]}'
    assert (
        mappings.mapped(reordered, JSON, b"")["values"][FIELD["id"]]["value"]
        == "2.00 USD"
    )


@pytest.mark.parametrize("future", [False, True])
def test_unconditional_due_after_date_change(future):
    now = 1800000000
    entry = Observation(records.prepare(None, "News", True, FEED, b""), 0)
    body = feed(
        ("first", now + 500 if future else now - 7 * 86400 + 901),
        ("second", now - 86400),
    )

    def publish(t):
        entry.complete(
            dict(
                reason="ok",
                content=headlines(body, FEED, now + t),
                validators={"ETag": '"same"'},
            ),
            t,
            now + t,
        )

    publish(0)
    if not future:
        assert entry.request(900, now + 900)["validators"]
        entry.complete(dict(reason="unchanged"), 902, now + 902)
        assert not entry.snapshot(902, now + 902)["content"]["titles"]
    due = entry.due
    # Owner aging without a viewer survives wall-clock rollback and failures.
    entry.expire(due, now + due)
    assert not entry.request(due, now - 3600)["validators"]
    entry.complete(dict(reason="network"), due, now - 3600)
    due = entry.due
    assert not entry.request(due, now + due)["validators"]
    publish(due)
    sample = entry.snapshot(due, now + due)
    for packet in [first(sample, None), Rotation({}, "scene").choose(0, [sample])]:
        assert packet["weather"]["title"] == ("first" if future else "second")


def test_render_and_revisit(catalog, browser):
    controller, surfaces, _ = browser
    db, policy, _ = fit_pair(catalog)
    sources = [
        records.prepare(None, name, True, dict(config, credit=name), b"")
        for name, config in [("A", FEED), ("B", FEED), ("Rate", JSON)]
    ]
    a, b, c = [s.instance + s.revision for s in sources]

    def layer(kind, key, y, **config):
        return dict(
            box=[0, y, 10000, 5000],
            opacity=85,
            fit=None,
            widget=dict(
                name=kind, kind=kind, source=key, picks=None, configuration=config
            ),
        )

    scene = dict(
        name="Data",
        layout="custom",
        layers=[
            layer("headlines", a, 0, second=b),
            layer("mapped_value", c, 5000, mapping=FIELD["id"]),
        ],
        transition="cut",
        seconds=8,
        override=None,
    )
    with db.transaction(write=True) as session:
        for s in sources:
            records.save(session, None, s)
        sid = rich.insert_scene(session, scene, rich.resolve_sources(session, [scene]))
        seq = d.create_sequence(
            session, name="Data", mode="ordered", memberships=[(sid, None)]
        )
        # A concurrent inactive save won the writer ahead of a stale removal.
        rate = sources[2]
        removal = records.prepare(
            rate, "Rate", True, dict(rate.config, fields=[FLAG]), b""
        )
        with pytest.raises(records.Fault, match="used"):
            records.save(session, rate, removal)
        select_sequence(session, seq.id, reviewed_rich=True)
        other = sources[1]
        edit = records.prepare(other, "B", True, dict(other.config, minutes=30), b"")
        with pytest.raises(d.PhotoAuthorityError):
            records.save(session, other, edit)
        assert rich.read_scene(session, session.get(d.Scene, sid))[0] == scene
        with pytest.raises(d.DomainError):
            d.remove_source(session, rich.resolve_sources(session, [scene])[b].id)
        rows = [dict(kind="clock"), dict(kind="feed", binding=a, options={})] + [
            dict(kind="mapped", binding=c, options=dict(mapping=f["id"]))
            for f in JSON["fields"]
        ]
        saver.replace(session, saver.snapshot(session)["revision"], rows)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    owner.scan(time.monotonic())

    def publish(s):
        now = time.time()
        content = (
            mappings.mapped(SAMPLE, JSON, b"")
            if s.name == "Rate"
            else headlines(
                feed((s.name + "1", now - 2), (s.name + "2", now - 1)),
                dict(FEED, limit=2),
                now,
            )
        )
        owner.entries[s.instance].complete(
            dict(reason="ok", content=content, validators={}), time.monotonic(), now
        )

        owner.freeze(owner.entries[s.instance])

    for s in sources:
        publish(s)
    clock = [0.0]
    state = machine_at(db, policy, surfaces, clock)
    state.presenter.bind_connections(owner)
    controller.blank()
    cdp(
        controller,
        "Emulation.setDeviceMetricsOverride",
        dict(width=1920, height=1080, deviceScaleFactor=1, mobile=False),
    )
    labels = "Array.from(document.querySelectorAll('canvas'),c=>c.getAttribute('aria-label')).join(' ')"
    for i, expected in enumerate(["A1", "B1", "A2", "B2", "A1", "B2", "A2"]):
        if i == 5:
            owner.withdraw(sources[0].instance)
        if i == 6:
            publish(sources[0])
        if i == 0:
            assert action(state, "next") == Outcome.OK
            assert action(state, "pause") == Outcome.OK
            clock[0] += 20
            state.tick(lambda: False)
            assert action(state, "resume") == Outcome.OK
        else:
            clock[0] += 8
            state.tick(lambda: False)
        assert state.remaining == 8
        text = evaluate(controller, labels)
        assert expected in text and "1.22 USD" in text
    state.presenter.show_saver("UTC", cancelled=lambda: False)
    state.presenter.poll_saver(cancelled=lambda: False)
    text = evaluate(controller, labels)
    assert "A1" in text and "1.22 USD" in text and "No" in text


def test_shared_quota_and_unconditional_recovery(catalog, monkeypatch):
    from postcardscene.runtime import connections

    db, _, _ = fit_pair(catalog)
    saved = records.prepare(None, "Rate", True, JSON, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    owner.scan(0)
    calls = []
    ok = dict(
        reason="ok",
        content=mappings.mapped(SAMPLE, JSON, b""),
        validators={"ETag": '"v1"'},
    )

    def run(job, packet):
        import json

        calls.append(json.loads(packet)[0]["validators"])
        job.hold_until = time.monotonic() + result.get("delay", 0)
        job.result = result

    monkeypatch.setattr(connections.Attempt, "start", lambda job: run(job, job.packet))
    monkeypatch.setattr(time, "monotonic", lambda: minute * 60)
    fields = dict(instance=saved.instance, revision=saved.revision)
    for minute, result in [
        (0, ok),
        (15, dict(reason="limit", delay=2400)),
        (55, ok),
        (70, dict(reason="auth")),
    ]:
        owner.dispatch(minute * 60)
        owner.dispatch(minute * 60)
        owner.supervise()
        if minute == 15:
            draft = dict(
                fields, owner="user", config=dict(JSON, path="/other", fields=[])
            )
            assert owner.command("test", draft, b"") == dict(reason="limit", wait=2400)
        owner.settle()
        status = owner.read(saved)
        if minute == 15:
            assert status["state"] == "stale"
            owner.command("retry", fields, b"")
            assert owner.command(
                "test",
                dict(fields, owner="user", config=dict(JSON, path="/other", fields=[])),
                b"",
            ) == dict(reason="limit", wait=2400)
            minute = 45
            assert "content" not in owner.read(saved)
            owner.dispatch(54 * 60)
            assert not owner.active
        elif minute == 70:
            assert "content" not in status
        else:
            assert status["state"] == "fresh"
            assert all(first(status, field["id"]) for field in JSON["fields"])
    assert calls == [{}, ok["validators"], {}, ok["validators"]]


@pytest.mark.parametrize("force,peer", [(True, False), (False, True)])
def test_refusal_at_send(catalog, force, peer):
    from unittest.mock import Mock

    from postcardscene.runtime.weather import VisibleWeather

    db = catalog[0]
    owner = Connections(db, threading.Event())
    owner.grants = {}
    a, b = [records.prepare(None, name, True, FEED, b"") for name in "AB"]
    with db.transaction(write=True) as session:
        for source in (a, b):
            records.save(session, None, source)
    owner.scan(time.monotonic())
    for source in (a, b) if peer else (a,):
        now = time.time()
        content = headlines(feed((source.name, now - 1)), FEED, now)
        entry = owner.entries[source.instance]
        entry.complete(
            dict(reason="ok", content=content, validators={}), time.monotonic(), now
        )
        owner.freeze(entry)
    binding = ("headlines", a.instance + a.revision, b.instance + b.revision)
    view = VisibleWeather(owner, {0: binding}, Rotation({}, 1))
    browser = Mock()
    view.update(browser, "scene", lambda: False, force=force)
    ready = browser.weather.call_args.args[1]
    packet = ready()[0]
    owner.withdraw(a.instance)
    assert packet["weather"]["title"] == "A"
    if peer:
        assert ready()[0]["weather"]["title"] == "B"
    else:
        assert ready()[0] is None


def response(status, body=b"", **headers):
    from io import BytesIO

    from requests import Response
    from urllib3 import HTTPResponse

    reply = Response()
    reply.status_code = status
    reply.headers.update(
        {
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
            **headers,
        }
    )
    reply.raw = HTTPResponse(
        body=BytesIO(body), headers=dict(reply.headers), preload_content=False
    )
    return reply


@pytest.mark.parametrize("status", [429, 503])
def test_storage_refusal_and_quota(status):
    entry = Observation(records.prepare(None, "Rate", True, JSON, b""), 0)
    entry.complete(data.receive(response(200, SAMPLE), JSON, b"", None), 0, 0)
    headers = {"Retry-After": "2400"} if status == 429 else {}
    transient = data.receive(response(status, **headers), JSON, b"", None)
    entry.complete(transient, 900, 900)
    assert entry.snapshot(900, 900)["state"] == "stale"
    headers["Cache-Control"] = "private, No-Store"
    for config in (dict(JSON, inspect=True), JSON):
        notices = []
        refusal = data.receive(response(status, **headers), config, b"", notices.append)
        assert notices == ([2400] if status == 429 else [])
        assert refusal["reason"] == "no_store"
    entry.complete(refusal, 901, 901)
    assert "content" not in entry.snapshot(901, 901)
    assert entry.due == float("inf")


def test_unrepresentable_number_with_valid_sibling():
    x = dict(FIELD, path="/x", parents="o", type="number", unit="")
    y = dict(x, path="/y", id=FLAG["id"], label="Y")
    config = dict(JSON, fields=[x, y])
    entry = Observation(records.prepare(None, "Rate", True, config, b""), 0)
    body = b'{"x":1e99999999999999999999,"y":42}'
    for now, raw in enumerate([b'{"x":1,"y":2}', body]):
        entry.complete(data.receive(response(200, raw), config, b"", None), now, now)
    packet = entry.snapshot(1, 1)
    assert first(packet, x["id"]) is None
    assert first(packet, y["id"])["weather"]["value"] == "42.00"
    inspect = dict(config, inspect=True)
    assert [r["path"] for r in mappings.mapped(body, inspect, b"")["rows"]] == ["/y"]
    for c in (config, inspect):
        assert (
            data.receive(response(200, body), c, b"999999", None)["reason"] == "invalid"
        )
        assert (
            data.receive(response(200, b'{"x":1e}'), c, b"", None)["reason"]
            == "invalid"
        )


def test_superseded_hold_before_collection(catalog, monkeypatch):
    from postcardscene.connections.attempt import Attempt

    db, _, _ = fit_pair(catalog)
    saved = records.prepare(None, "Rate", True, JSON, b"")
    peer = records.prepare(None, "News", True, FEED, b"")
    with db.transaction(write=True) as session:
        for source in (saved, peer):
            records.save(session, None, source)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    now = time.monotonic()
    owner.scan(now)

    import select
    import subprocess
    import sys

    children = []

    def spawn():
        assert all(child.poll() is not None for child in children)
        code = "import time,json;print('!'+json.dumps(dict(delay=2400)),flush=True);print('{',flush=True);time.sleep(10)"
        child = subprocess.Popen(
            [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        children.append(child)
        return child

    monkeypatch.setattr(Attempt, "spawn", staticmethod(spawn))
    owner.dispatch(now)
    fields = dict(instance="", owner="user", config=FEED)
    assert owner.command("test", fields, b"")["reason"] == "waiting"
    assert select.select([children[0].stdout], [], [], 2)[0]
    owner.supervise()
    owner.dispatch(time.monotonic())
    assert owner.test["result"]["reason"] == "limit"
    assert children[0].poll() is None
    old = min((saved, peer), key=lambda source: source.instance)
    edited = records.prepare(old, "Changed", True, old.config, b"")
    with db.transaction(write=True) as db_session:
        records.save(db_session, old, edited)
    owner.scan(time.monotonic())
    owner.supervise()
    owner.settle()
    owner.dispatch(time.monotonic())
    assert len(children) == 1 and children[0].poll() is not None
    assert all(entry.reason == "pending" for entry in owner.entries.values())
