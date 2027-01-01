"""System-Python GTK3 layer-shell controls; no application secrets or GI in uv."""

import ctypes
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
        TrustedAction,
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
        TrustedAction,
        buttons,
        decode_state,
        valid_request_id,
    )


class _WaylandArray(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_size_t),
        ("alloc", ctypes.c_size_t),
        ("data", ctypes.POINTER(ctypes.c_uint32)),
    ]


class _WaylandArgument(ctypes.Union):
    _fields_ = [
        ("surface", ctypes.c_void_p),
        ("fd", ctypes.c_int),
        ("array", ctypes.POINTER(_WaylandArray)),
    ]


class MappingSync:
    """Observe hotspot mapping or keyboard focus on GTK's Wayland event queue."""

    def __init__(self, display, quit_main):
        self.quit_main = quit_main
        # GTK3 GI exposes only blocking sync. Use the same native display so
        # pointer events and callback.done dispatch in wire order.
        ptr = ctypes.c_void_p
        capsule = ctypes.pythonapi.PyCapsule_GetPointer
        capsule.argtypes = (ctypes.py_object, ctypes.c_char_p)
        capsule.restype = ptr
        gdk = ctypes.CDLL("libgdk-3.so.0")
        native = gdk.gdk_wayland_display_get_wl_display
        native.argtypes = (ptr,)
        native.restype = ptr
        self.display = native(capsule(display.__gpointer__, None))
        if not self.display:
            raise RuntimeError("Wayland display unavailable")
        client = ctypes.CDLL("libwayland-client.so.0")
        self.gdk, self.client, self.capsule = gdk, client, capsule
        self.keyboard_proxy = None
        self.interface = ctypes.addressof(
            ctypes.c_char.in_dll(client, "wl_callback_interface")
        )
        self.marshal = client.wl_proxy_marshal_constructor
        self.marshal.argtypes = (ptr, ctypes.c_uint32, ptr)
        self.marshal.restype = ptr
        self.listen = client.wl_proxy_add_listener
        self.listen.argtypes = (ptr, ptr, ptr)
        self.listen.restype = ctypes.c_int
        self.destroy = client.wl_proxy_destroy
        self.destroy.argtypes = (ptr,)
        self.destroy.restype = None
        # libwayland borrows the listener until proxy destruction.
        done = ctypes.CFUNCTYPE(None, ptr, ptr, ctypes.c_uint32)
        self.listener = (done * 1)(done(self._done))
        self.proxy = None

    def keyboard(self, window, callback):
        """Read only the keys already down at this panel's wl_keyboard.enter."""
        ptr, uint = ctypes.c_void_p, ctypes.c_uint32
        seat = self.gdk.gdk_wayland_seat_get_wl_seat
        seat.argtypes, seat.restype = (ptr,), ptr
        native = seat(
            self.capsule(window.get_display().get_default_seat().__gpointer__, None)
        )
        get_version = self.client.wl_proxy_get_version
        get_version.argtypes, get_version.restype = (ptr,), uint
        if not native or (version := get_version(native)) < 3:
            raise RuntimeError("Keyboard release unavailable")

        # GTK3 doesn't expose the enter array. Use the same seat and event
        # queue, then release the temporary proxy. GTK alone handles presses.
        interface = ctypes.addressof(
            ctypes.c_char.in_dll(self.client, "wl_keyboard_interface")
        )
        send = self.client.wl_proxy_marshal_flags
        send.argtypes, send.restype = (ptr, uint, ptr, uint, uint), ptr
        self.keyboard_proxy = send(
            native, 1, interface, version, 0, None
        )  # get_keyboard
        self.keyboard_version = version

        handler = ctypes.CFUNCTYPE(
            ctypes.c_int, ptr, ptr, uint, ptr, ctypes.POINTER(_WaylandArgument)
        )
        self.dispatch = handler(self._keyboard_event)
        add = self.client.wl_proxy_add_dispatcher
        add.argtypes, add.restype = (ptr, handler, ptr, ptr), ctypes.c_int
        if not self.keyboard_proxy or add(
            self.keyboard_proxy, self.dispatch, None, None
        ):
            raise RuntimeError("Keyboard focus unavailable")
        self.window, self.on_enter = window, callback

    def _keyboard_event(self, _data, proxy, opcode, _message, args):
        try:
            if opcode == 0:  # keymap carries an owned fd even when unused
                os.close(args[1].fd)
            elif opcode == 1 and proxy == self.keyboard_proxy:
                surface = self.gdk.gdk_wayland_window_get_wl_surface
                surface.argtypes, surface.restype = (ctypes.c_void_p,), ctypes.c_void_p
                current = surface(
                    self.capsule(self.window.get_window().__gpointer__, None)
                )
                if current and current == args[1].surface:
                    keys = args[2].array.contents
                    self.on_enter(keys.data[: keys.size // 4] if keys.size else [])
                    self.cancel()
            return 0
        except Exception:
            self.quit_main()
            return -1

    def request(self, callback):
        # wl_display.sync is opcode 0 with one new_id placeholder.
        self.proxy = self.marshal(self.display, 0, self.interface, None)
        if not self.proxy or self.listen(self.proxy, self.listener, None):
            self.cancel()
            # GTK signal exceptions do not terminate the helper. Let the
            # existing supervisor retire it on a failed native request.
            self.quit_main()
            return
        self.callback = callback

    def _done(self, _data, _proxy, _serial):
        callback = self.callback
        self.cancel()
        callback()

    def cancel(self):
        if self.keyboard_proxy:
            # wl_keyboard.release (opcode 0) with WL_MARSHAL_FLAG_DESTROY.
            self.client.wl_proxy_marshal_flags(
                self.keyboard_proxy, 0, None, self.keyboard_version, 1
            )
            self.keyboard_proxy = self.window = self.on_enter = None
        if self.proxy:
            self.destroy(self.proxy)
            self.proxy = self.callback = None


class Panel:
    def __init__(self, Gtk, Gdk, layer, emit, mapping_sync):
        self.mapping_sync = mapping_sync
        self.Gtk, self.Gdk, self.layer = Gtk, Gdk, layer
        self.emit = emit
        self.state = ControlState()
        self.cover = None
        self._build("")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            #psc-cover {background: black;}
            #psc-edge { background-color: transparent; background-image: none;
                        border: none; box-shadow: none; padding: 0; margin: 0; }
            #psc-controls { background: rgba(20, 25, 32, 0.94); color: #f5f7fa;
                            border: 1px solid #687481; border-radius: 8px; }
            #psc-controls button { background: #293440; color: #f5f7fa;
                                   padding: 10px; border: 1px solid #687481; }
            #psc-controls button:focus { background: #185483; color: white;
                outline: 3px solid #ffdc72; outline-offset: 1px; }
            #psc-controls label { font-size: 16px; }
        """)
        Gtk.StyleContext.add_provider_for_screen(
            self.panel.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build(self, tag):
        Gtk, Gdk, layer = self.Gtk, self.Gdk, self.layer

        def emit(action, event=None):
            if tag:
                if event is not None and event.send_event:
                    return
                stamp = f" {event.time}" if event is not None else ""
                self.emit(f"{tag} {action}{stamp}")

        self.panel = self.window(Gtk, layer, "PostcardScene controls")
        self.panel.set_name("psc-controls")
        self.box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.box.set_border_width(12)
        if self.state.trusted:
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self.panel.add(column)
            column.set_border_width(8)
            if self.state.trusted == TrustedAction.RETURN and not self.state.warning:
                column.add(
                    Gtk.Label(label="Returning ends setup. Pending edits may be lost.")
                )
            if self.state.warning:
                column.add(
                    Gtk.Label(
                        label="Setup will end soon due to inactivity.\n"
                        "Unsaved edits may be lost. Choose Continue to stay."
                    )
                )
            column.add(
                Gtk.Label(
                    label="Frame controls   •   F12 to focus   •   Tab to move   •   Enter to confirm"
                    + (
                        "   •   Esc to leave controls"
                        if self.state.warning
                        else "   •   Esc to hide"
                    )
                )
            )
            column.add(self.box)
        else:
            self.panel.add(self.box)
        self.controls = {}
        for action, label in buttons(self.state):
            button = Gtk.Button(label=label)
            button.set_no_show_all(True)
            button.connect(
                "clicked",
                lambda _button, action=action: emit(
                    action.value, Gtk.get_current_event()
                ),
            )
            self.box.pack_start(button, False, False, 0)
            self.controls[action] = button
        self.panel.add_events(Gdk.EventMask.SCROLL_MASK)
        self.panel.connect(
            "scroll-event", lambda _, event: emit(Action.ACTIVITY.value, event)
        )
        self._bind_keyboard(emit)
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

    def _bind_keyboard(self, emit):
        if self.state.keyboard:
            self.layer.set_keyboard_mode(self.panel, self.layer.KeyboardMode.EXCLUSIVE)
            keys = ConfirmationKeys(self.panel, self.Gdk, emit)
            self.mapping_sync.keyboard(self.panel, keys.enter)

    def _focus_target(self, state):
        if state.warning:
            return TrustedAction.CONTINUE
        if self.state.keyboard and self.state.trusted == state.trusted == "setup":
            # Carry only the action name across a playback repaint, never a
            # widget or a press. A disappearing video action must not arm setup.
            focused = self.panel.get_focus()
            for action, button in self.controls.items():
                if button is focused:
                    return action
        return state.trusted

    def update(self, state, tag):
        target = self._focus_target(state) if state.keyboard else None
        # A retired native mapping cannot attribute queued events or a held
        # click/contact to the replacement. Callbacks retain their own tag.
        self.destroy()
        self.state = state
        if state.covered and self.cover is None:
            self.cover = self.window(self.Gtk, self.layer, "Frame setup")
            self.cover.set_name("psc-cover")
            for edge in (
                self.layer.Edge.TOP,
                self.layer.Edge.LEFT,
                self.layer.Edge.RIGHT,
            ):
                self.layer.set_anchor(self.cover, edge, True)
            self.layer.set_keyboard_mode(self.cover, self.layer.KeyboardMode.EXCLUSIVE)
            self.cover.show_all()
        elif not state.covered and self.cover is not None:
            self.cover.destroy()
            self.cover = None
        self._build(tag)
        if state.visible:
            for button in self.controls.values():
                button.set_visible(True)
            self.panel.show_all()
            if state.keyboard:
                if target not in self.controls:
                    target = TrustedAction.DISMISS
                self.controls[target].grab_focus()
        elif state.enabled:
            self.hotspot.show_all()
            self.edge.observe_mapping(self.hotspot, self.mapping_sync)

    def destroy(self):
        self.mapping_sync.cancel()
        self.panel.destroy()
        self.hotspot.destroy()


class ConfirmationKeys:
    """Match press and release on a single focused native mapping."""

    def __init__(self, window, gdk, emit):
        self.emit = emit
        self.gdk = gdk
        self.down = None
        self.closed = False
        self.held = None
        self.display = window.get_display()
        window.connect("key-press-event", self.press)
        window.connect("key-release-event", self.release)
        window.connect("focus-out-event", lambda *_: self.dismiss(None))

    def enter(self, codes):
        # Wayland uses evdev codes. GTK and XKB add eight.
        self.pressed = {code + 8 for code in codes}
        down = set()
        if codes:
            keymap = self.gdk.Keymap.get_for_display(self.display)
        for code in codes:
            ok, _, keyvals = keymap.get_entries_for_keycode(code + 8)
            if not ok or any(self.activation(val) for val in keyvals):
                down.add(code + 8)
        self.held = down

    def dismiss(self, event):
        self.closed = True
        self.down = None
        self.emit(TrustedAction.DISMISS.value, event)
        return True

    def activation(self, keyval):
        return keyval in (
            self.gdk.KEY_Return,
            self.gdk.KEY_KP_Enter,
            self.gdk.KEY_space,
        )

    def press(self, window, event):
        if not self.activation(event.keyval):
            self.down = None
            if (
                self.held is not None
                and not self.closed
                and window.has_toplevel_focus()
                and event.hardware_keycode not in self.pressed
            ):
                self.pressed.add(event.hardware_keycode)
                if event.keyval == self.gdk.KEY_Escape:
                    return self.dismiss(event)
                self.emit(Action.ACTIVITY.value, event)
            return False
        # Overlap cancels the gesture. Repeats cannot arm another button
        # while any activation key from that gesture is still depressed.
        if self.held is None or event.hardware_keycode in self.held:
            return True
        if self.held:
            self.down = None
        elif not self.closed and window.has_toplevel_focus():
            self.down = window.get_focus()
        self.held.add(event.hardware_keycode)
        return True

    def release(self, window, event):
        if self.held is not None:
            self.pressed.discard(event.hardware_keycode)
        if not self.activation(event.keyval):
            # A layout change can give the same physical key a different symbol.
            if self.held and event.hardware_keycode in self.held:
                self.held.remove(event.hardware_keycode)
                self.down = None
            return False
        if self.held is None or event.hardware_keycode not in self.held:
            return True
        self.held.remove(event.hardware_keycode)
        down, self.down = self.down, None
        button = window.get_focus()
        if button and window.has_toplevel_focus() and down is button:
            button.clicked()
        return True


class Hotspot:
    """Events from one native mapping, including its initial pointer position."""

    def __init__(self, Gdk, emit):
        self.types, self.emit = Gdk.EventType, emit
        self.origin = None
        self.initial = True

    def observe_mapping(self, widget, mapping_sync):
        def focused():
            # A split read may have delivered the initial GTK enter already.
            if not self.initial:
                return
            self.initial = False
            pointer = widget.get_display().get_default_seat().get_pointer()
            if pointer is not None:
                window, x, y = pointer.get_window_at_position_double()
                if window == widget.get_window():
                    self.origin = x, y

        def painted(clock):
            clock.disconnect(handler)
            # Queue immediately after the first buffer commit. Sampling after
            # dispatch returns would include later enters in the same read.
            if widget.get_window() is not None:
                mapping_sync.request(focused)

        handler = widget.get_frame_clock().connect("after-paint", painted)

    def receive(self, _widget, event):
        kind = event.type
        if kind == self.types.ENTER_NOTIFY:
            if not self.initial and self.origin is None:
                self.emit(POINTER_ENTER)
            self.initial = False
            self.origin = event.x, event.y
        elif kind == self.types.LEAVE_NOTIFY:
            self.initial = False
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
            self.emit(Action.ACTIVITY.value, event)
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
            if self.panel.state.trusted:
                return False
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

    display = Gdk.Display.get_default()
    panel = Panel(Gtk, Gdk, GtkLayerShell, emit, MappingSync(display, Gtk.main_quit))
    sync = display.sync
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
