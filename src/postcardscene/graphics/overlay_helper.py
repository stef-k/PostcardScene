"""System-Python GTK3 layer-shell controls; no application secrets or GI in uv."""

import os
import signal
import sys
from dataclasses import replace

if __package__:
    from .control_protocol import (
        MAX_MESSAGE_BYTES,
        POINTER_ENTER,
        POINTER_MOVE,
        Action,
        ControlState,
        buttons,
        decode_state,
        valid_request_id,
    )
else:
    from control_protocol import (
        MAX_MESSAGE_BYTES,
        POINTER_ENTER,
        POINTER_MOVE,
        Action,
        ControlState,
        buttons,
        decode_state,
        valid_request_id,
    )


class Panel:
    def __init__(self, Gtk, Gdk, layer, emit):
        self.Gtk, self.Gdk, self.layer = Gtk, Gdk, layer
        self.emit = emit
        self.state = ControlState()
        self._build("")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            #psc-edge { background-color: transparent; background-image: none;
                        border: none; box-shadow: none; padding: 0; margin: 0; }
            #psc-controls { background: rgba(20, 25, 32, 0.94); color: #f5f7fa;
                            border: 1px solid #687481; border-radius: 8px; }
            #psc-controls button { background: #293440; color: #f5f7fa;
                                   padding: 10px; border: 1px solid #687481; }
            #psc-controls button:focus { border: 2px solid #a9d9ff; }
        """)
        Gtk.StyleContext.add_provider_for_screen(
            self.panel.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build(self, tag):
        Gtk, Gdk, layer = self.Gtk, self.Gdk, self.layer

        def emit(action):
            if tag:
                self.emit(f"{tag} {action}")

        self.panel = self.window(Gtk, layer, "PostcardScene controls")
        self.panel.set_name("psc-controls")
        self.box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.box.set_border_width(12)
        self.panel.add(self.box)
        self.controls = {}
        for action, label in buttons(self.state):
            button = Gtk.Button(label=label)
            button.set_no_show_all(True)
            button.connect("clicked", lambda _button, event=action: emit(event.value))
            self.box.pack_start(button, False, False, 0)
            self.controls[action] = button
        self.hotspot = self.window(Gtk, layer, "PostcardScene edge reveal")
        self.hotspot.set_name("psc-edge")
        layer.set_anchor(self.hotspot, layer.Edge.LEFT, True)
        layer.set_anchor(self.hotspot, layer.Edge.RIGHT, True)
        self.hotspot.set_size_request(1, 8)
        self.hotspot.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.TOUCH_MASK
        )
        self.edge = Hotspot(Gdk, emit)
        for event in (
            "enter-notify-event",
            "leave-notify-event",
            "motion-notify-event",
            "button-press-event",
            "touch-event",
        ):
            self.hotspot.connect(event, self.edge.receive)
        for window in (self.panel, self.hotspot):
            # GTK paints the CSS background; app-paintable would skip that scrim.
            visual = window.get_screen().get_rgba_visual()
            if visual is None:
                raise RuntimeError("unavailable")
            window.set_visual(visual)
        self.panel.realize()
        self.hotspot.realize()

    @staticmethod
    def window(Gtk, layer, title):
        window = Gtk.Window(title=title)
        window.set_decorated(False)
        layer.init_for_window(window)
        layer.set_layer(window, layer.Layer.OVERLAY)
        layer.set_anchor(window, layer.Edge.BOTTOM, True)
        layer.set_exclusive_zone(window, 0)
        layer.set_keyboard_mode(window, layer.KeyboardMode.NONE)
        window.connect("delete-event", lambda *_: True)
        return window

    def update(self, state, tag):
        # A retired native mapping cannot attribute queued events or a held
        # click/contact to the replacement. Callbacks retain their own tag.
        self.destroy()
        self.state = state
        self._build(tag)
        if state.visible:
            for button in self.controls.values():
                button.set_visible(True)
            self.panel.show_all()
        elif state.enabled:
            self.hotspot.show_all()
            self.edge.observe_mapping(self.hotspot)

    def destroy(self):
        self.panel.destroy()
        self.hotspot.destroy()


class Hotspot:
    """Events from one native mapping, including its initial pointer position."""

    def __init__(self, Gdk, emit):
        self.types, self.emit = Gdk.EventType, emit
        self.origin = None

    def observe_mapping(self, widget):
        # Wayland assigns pointer focus when the first buffer is committed,
        # after show_all. Sample that focus before GTK delivers the queued enter.
        def painted(clock):
            clock.disconnect(handler)
            display = widget.get_display()
            display.sync()
            pointer = display.get_default_seat().get_pointer()
            if pointer is None:
                return
            window, x, y = pointer.get_window_at_position_double()
            if window == widget.get_window():
                self.origin = x, y

        handler = widget.get_frame_clock().connect("after-paint", painted)

    def receive(self, _widget, event):
        kind = event.type
        if kind == self.types.ENTER_NOTIFY:
            if self.origin is None:
                self.emit(POINTER_ENTER)
            self.origin = event.x, event.y
        elif kind == self.types.LEAVE_NOTIFY:
            self.origin = None
        elif kind == self.types.MOTION_NOTIFY:
            position = event.x, event.y
            if self.origin is not None and position != self.origin:
                self.emit(POINTER_MOVE)
            self.origin = position
        elif kind == self.types.TOUCH_BEGIN or (
            kind == self.types.BUTTON_PRESS
            and event.button == 1
            and not event.get_pointer_emulated()
        ):
            self.emit(Action.ACTIVITY.value)
        return True


class Commands:
    """Bounded stream framing; tested without loading GI."""

    def __init__(self, panel, sync, emit):
        self.panel, self.sync, self.emit = panel, sync, emit
        self.pending = bytearray()

    def feed(self, chunk):
        if not chunk:
            return False
        self.pending.extend(chunk)
        while b"\n" in self.pending:
            line, _, rest = self.pending.partition(b"\n")
            self.pending[:] = rest
            if len(line) + 1 > MAX_MESSAGE_BYTES:
                return False
            if line == b"stop":
                return False
            if not self._apply(line):
                return False
        return len(self.pending) < MAX_MESSAGE_BYTES

    def _apply(self, line):
        tag, _, command = line.partition(b" ")
        if not valid_request_id(tag):
            return False
        if command in (b"show", b"hide"):
            state = replace(self.panel.state, enabled=True, visible=command == b"show")
            reply = "shown" if state.visible else "hidden"
        else:
            try:
                state = decode_state(command)
            except ValueError:
                return False
            reply = "updated"
        self.panel.update(state, tag.decode("ascii"))
        self.sync()
        self.emit(f"{tag.decode('ascii')} {reply}")
        return True


def run():
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import Gdk, GLib, Gtk, GtkLayerShell

    if os.environ.get("GDK_BACKEND") != "wayland" or not GtkLayerShell.is_supported():
        return 1
    os.set_blocking(0, False)
    os.set_blocking(1, False)

    def emit(word):
        try:
            data = word.encode("ascii") + b"\n"
            if os.write(1, data) != len(data):
                Gtk.main_quit()
        except OSError:
            Gtk.main_quit()

    panel = Panel(Gtk, Gdk, GtkLayerShell, emit)
    sync = Gdk.Display.get_default().sync
    commands = Commands(panel, sync, emit)

    def command(_fd, condition):
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            Gtk.main_quit()
            return False
        try:
            chunk = os.read(0, MAX_MESSAGE_BYTES)
        except BlockingIOError:
            return True
        if not commands.feed(chunk):
            Gtk.main_quit()
            return False
        return True

    GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, command)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    sync()
    emit("ready")
    try:
        Gtk.main()
    finally:
        panel.destroy()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        sys.exit(1)  # No raw toolkit/platform diagnostics, even on direct invocation.
