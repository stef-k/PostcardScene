"""Exercise native panel wiring with a small toolkit double, without importing GI."""

from types import SimpleNamespace

from postcardscene.graphics.control_protocol import Action, ControlState
from postcardscene.graphics.overlay_helper import ConfirmationKeys, Panel


class Widget:
    def __init__(self, **kwargs):
        self.label = kwargs.get("label")
        self.visible = False
        self.no_show_all = False
        self.signals = {}
        self.children = []
        self.properties = {}

    def connect(self, event, callback):
        self.signals[event] = callback
        return event

    def add(self, child):
        self.children.append(child)

    def pack_start(self, child, *_):
        self.add(child)

    def show_all(self):
        self.visible = True
        for child in self.children:
            if not child.no_show_all:
                child.show_all()

    def hide(self):
        self.visible = False

    def set_visible(self, value):
        self.visible = value

    def set_no_show_all(self, value):
        self.no_show_all = value

    def set_label(self, value):
        self.label = value

    def grab_focus(self):
        self.properties["focused"] = True

    def clicked(self):
        self.signals["clicked"](self)

    def get_frame_clock(self):
        return self

    def disconnect(self, signal):
        del self.signals[signal]

    def get_window(self):
        return self

    def get_display(self):
        return self

    def sync(self):
        raise AssertionError("paint must not wait for compositor I/O")

    def get_default_seat(self):
        return self

    def get_pointer(self):
        return self

    def get_window_at_position_double(self):
        return self.pointer_window, 4, 1

    def get_screen(self):
        return SimpleNamespace(get_rgba_visual=lambda: "rgba")

    def __getattr__(self, name):
        # Record toolkit configuration, not a replica of GTK layout behavior.
        if name.startswith("set_") or name in {"realize", "destroy", "add_events"}:
            return lambda *args: self.properties.update({name: args})
        raise AttributeError(name)


def make_panel():
    css = []
    gtk = SimpleNamespace(
        get_current_event=lambda: None,
        Window=Widget,
        Box=Widget,
        Button=Widget,
        Label=Widget,
        Orientation=SimpleNamespace(HORIZONTAL=0, VERTICAL=1),
        CssProvider=lambda: SimpleNamespace(load_from_data=css.append),
        StyleContext=SimpleNamespace(add_provider_for_screen=lambda *_: None),
        STYLE_PROVIDER_PRIORITY_APPLICATION=600,
    )
    gdk = SimpleNamespace(
        KEY_Escape=1,
        KEY_Return=28,
        KEY_KP_Enter=96,
        KEY_space=57,
        EventMask=SimpleNamespace(
            ENTER_NOTIFY_MASK=1,
            LEAVE_NOTIFY_MASK=16,
            BUTTON_PRESS_MASK=2,
            TOUCH_MASK=4,
            POINTER_MOTION_MASK=8,
            SCROLL_MASK=32,
        ),
        EventType=SimpleNamespace(
            ENTER_NOTIFY="enter",
            LEAVE_NOTIFY="leave",
            MOTION_NOTIFY="motion",
            BUTTON_PRESS="press",
            TOUCH_BEGIN="touch",
        ),
    )
    settings = {}

    def record(name):
        return lambda window, *args: (
            settings.setdefault(window, {}).setdefault(name, []).append(args)
        )

    layer = SimpleNamespace(
        Edge=SimpleNamespace(BOTTOM="bottom", LEFT="left", RIGHT="right"),
        Layer=SimpleNamespace(OVERLAY="overlay"),
        KeyboardMode=SimpleNamespace(NONE="none", EXCLUSIVE="exclusive"),
        **{
            name: record(name)
            for name in (
                "init_for_window",
                "set_layer",
                "set_anchor",
                "set_exclusive_zone",
                "set_keyboard_mode",
            )
        },
    )
    events = []

    def queue(callback):
        panel.hotspot.done = callback

    panel = Panel(
        gtk,
        gdk,
        layer,
        events.append,
        SimpleNamespace(request=queue, cancel=lambda: None),
    )
    return panel, events, settings, css


def test_native_panel_buttons_and_exclusive_edge_input_geometry():
    panel, events, settings, css = make_panel()
    assert not panel.panel.visible and not panel.hotspot.visible
    assert panel.hotspot.properties["set_size_request"] == (1, 8)
    assert settings[panel.hotspot]["set_anchor"] == [
        ("bottom", True),
        ("left", True),
        ("right", True),
    ]
    for window in (panel.panel, panel.hotspot):
        assert settings[window]["set_exclusive_zone"] == [(0,)]
        assert settings[window]["set_layer"] == [("overlay",)]
        assert window.properties["set_visual"] == ("rgba",)
        assert window.properties["set_decorated"] == (False,)
        assert "set_app_paintable" not in window.properties
    assert b"background-color: transparent" in css[0]
    panel.update(ControlState(enabled=True), "first")
    assert panel.hotspot.visible and not panel.panel.visible
    old = panel.hotspot

    panel.update(ControlState(enabled=True, visible=True, paused=True), "second")
    assert old is not panel.hotspot and "destroy" in old.properties
    assert not panel.hotspot.visible and panel.panel.visible
    visible = {action for action, button in panel.controls.items() if button.visible}
    assert visible == {Action.PREVIOUS, Action.TOGGLE_PAUSE, Action.NEXT}
    assert panel.controls[Action.TOGGLE_PAUSE].label == "Play"
    panel.update(
        ControlState(enabled=True, visible=True, seekable=True, audio=True), "third"
    )
    events.clear()
    for action, button in panel.controls.items():
        assert button.visible
        button.signals["clicked"](button)
    assert events == [f"third {action.value}" for action in panel.controls]
    panel.update(ControlState(), "disabled")
    assert not panel.panel.visible and not panel.hotspot.visible


def test_playback_remap_requires_release_of_all_held_keys():
    panel, events, _, _ = make_panel()
    enter = SimpleNamespace(keyval=28, hardware_keycode=36)
    space = SimpleNamespace(keyval=57, hardware_keycode=65)

    def keyboard(window, enter_focus):
        window.enter_focus = enter_focus

    panel.mapping_sync.keyboard = keyboard
    panel.Gdk.Keymap = SimpleNamespace(get_for_display=lambda display: display)

    def paint(tag, seekable):
        panel.update(
            ControlState(
                enabled=True,
                visible=True,
                keyboard=True,
                trusted="setup",
                seekable=seekable,
            ),
            tag,
        )
        window = panel.panel
        window.has_toplevel_focus = lambda: True
        window.get_focus = lambda: panel.controls["dismiss"]
        return window

    first = paint("video", True)
    first.enter_focus([])
    assert panel.controls["setup"].properties["focused"]
    # Tab moves to Hide before the press. The replacement must keep that action.
    first.signals["key-press-event"](first, enter)
    current = paint("photo", False)
    assert panel.controls["dismiss"].properties["focused"]
    press = current.signals["key-press-event"]
    release = current.signals["key-release-event"]
    current.get_entries_for_keycode = lambda code: (True, [], [enter.keyval])
    current.enter_focus([28])
    press(current, space)
    release(current, space)
    release(current, enter)
    assert not events
    press(current, enter)
    release(current, enter)
    assert events == ["photo dismiss"]


def test_focused_tab_reports_original_time_once_per_press():
    panel, events, _, _ = make_panel()
    panel.mapping_sync.keyboard = lambda window, enter: enter([])
    panel.update(
        ControlState(enabled=True, visible=True, keyboard=True, trusted="setup"),
        "current",
    )
    window = panel.panel
    window.has_toplevel_focus = lambda: True
    tab = SimpleNamespace(
        keyval=0xFF09, hardware_keycode=23, time=1234, send_event=False
    )
    press = window.signals["key-press-event"]
    assert not press(window, tab)
    press(window, tab)
    window.signals["key-release-event"](window, tab)
    window.signals["focus-out-event"](window)
    assert events == ["current activity 1234", "current dismiss"]


def test_overlapping_keys_cannot_rearm_on_focus_change_and_repeat():
    window = Widget()
    window.has_toplevel_focus = lambda: True
    clicked = []
    focus = SimpleNamespace(clicked=lambda: clicked.append("hide"))
    window.get_focus = lambda: focus
    gdk = SimpleNamespace(KEY_Escape=1, KEY_Return=28, KEY_KP_Enter=96, KEY_space=57)
    keys = ConfirmationKeys(window, gdk, clicked.append)
    press = window.signals["key-press-event"]
    release = window.signals["key-release-event"]
    enter = SimpleNamespace(keyval=gdk.KEY_Return, hardware_keycode=36)
    space = SimpleNamespace(keyval=gdk.KEY_space, hardware_keycode=65)

    press(window, enter)
    release(window, enter)
    assert not clicked
    keys.enter([])
    press(window, enter)
    press(window, space)
    release(window, enter)
    # A cancelled pointer drag moved focus without clicking.
    focus = SimpleNamespace(clicked=lambda: clicked.append("return"))
    press(window, space)
    release(window, space)
    assert not clicked
    press(window, space)
    release(window, space)
    assert clicked == ["return"]


def test_edge_distinguishes_parked_pointer_from_fresh_input_across_remap():
    panel, events, _, _ = make_panel()
    panel.update(ControlState(enabled=True), "first")
    old = panel.hotspot

    def input_from(window, signal, kind, x=4, *, emulated=False):
        event = SimpleNamespace(
            type=kind,
            time=121,
            send_event=False,
            x=x,
            y=1,
            button=1,
            get_pointer_emulated=lambda: emulated,
        )
        assert window.signals[signal](window, event) is True

    old.pointer_window = None
    old.signals["after-paint"](old)
    # One dispatch batch. The barrier runs before Wayland focus changes,
    # then GTK delivers the queued enter with the pointer already inside.
    old.done()
    old.pointer_window = old
    input_from(old, "enter-notify-event", "enter")
    input_from(old, "motion-notify-event", "motion")
    input_from(old, "motion-notify-event", "motion", x=5)
    input_from(old, "button-press-event", "press")
    input_from(old, "touch-event", "touch")
    input_from(old, "button-press-event", "press", emulated=True)
    assert events == [
        "first pointer_enter",
        "first pointer_move",
        "first activity 121",
        "first activity 121",
    ]
    panel.update(ControlState(enabled=True, visible=True), "shown")
    panel.update(ControlState(enabled=True), "remap")
    edge = panel.hotspot
    events.clear()
    edge.signals["after-paint"](edge)
    # Opposite wire order in the same batch. Mapping acquired focus.
    edge.pointer_window = edge
    edge.done()
    input_from(edge, "enter-notify-event", "enter")
    input_from(edge, "motion-notify-event", "motion")
    input_from(edge, "enter-notify-event", "enter")
    assert events == []
    input_from(edge, "motion-notify-event", "motion", x=5)
    assert events == ["remap pointer_move"]
    input_from(edge, "leave-notify-event", "leave")
    input_from(edge, "enter-notify-event", "enter", x=5)
    input_from(old, "button-press-event", "press")
    assert events[-2:] == ["remap pointer_enter", "first activity 121"]


def test_mapping_with_early_gtk_entry_or_unavailable_pointer():
    panel, events, _, _ = make_panel()
    enter = SimpleNamespace(type="enter", x=4, y=1)
    panel.update(ControlState(enabled=True), "parked")
    edge = panel.hotspot
    edge.signals["after-paint"](edge)
    edge.pointer_window = edge
    edge.signals["enter-notify-event"](edge, enter)
    edge.done()
    assert events == []

    panel.update(ControlState(enabled=True), "new")
    edge = panel.hotspot
    edge.signals["after-paint"](edge)
    edge.get_pointer = lambda: None
    edge.done()
    edge.signals["enter-notify-event"](edge, enter)
    assert events == ["new pointer_enter"]
