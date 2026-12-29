"""Recovery and deliberate complete removal in disposable application roots."""

import io
import sys
import zipfile
from types import SimpleNamespace

import pytest
from test_native_install import bundle as bundle
from test_native_install import host, installer


def test_bootstrap_uses_web_cli_without_password_arguments(bundle):
    installer.load_support(bundle)
    calls = []
    sys.modules["postcardscene_install_lifecycle"].bootstrap(
        "/release/venv/bin/python", lambda args, **kw: calls.append((args, kw))
    )
    sys.modules["postcardscene_install_lifecycle"].create_admin(
        "/release/venv/bin/python", lambda args, **kw: calls.append((args, kw))
    )
    assert calls[0][1]["user"] == "postcardscene"
    assert "O_EXCL" in calls[0][0][-1] and "0o660" in calls[0][0][-1]
    assert [args[-2:] for args, _ in calls[1:]] == [
        ("auth", "init-secret"),
        ("db", "upgrade"),
        ("db", "check"),
        ("auth", "create-admin"),
    ]
    assert all(options["user"] == "postcardscene-web" for _, options in calls[1:])
    assert calls[-1][1]["interactive"] is True
    assert all("password" not in arg for args, _ in calls for arg in args)


@pytest.mark.parametrize("committed", [False, True])
def test_install_continues_interrupted_admin_without_rebootstrap(
    bundle, monkeypatch, tmp_path, committed
):
    from contextlib import nullcontext

    inputs = installer.validate_inputs(bundle)
    version, _, wheel, _, preflight, managed = inputs
    lifecycle = sys.modules["postcardscene_install_lifecycle"]
    root = tmp_path / "managed"
    root.mkdir()
    for name in ("DATABASE", "KEY", "MARKER"):
        path = tmp_path / name
        path.write_text(name)
        monkeypatch.setattr(managed, name, path)
    monkeypatch.setattr(lifecycle, "CONFIG", tmp_path / "config.py")
    lifecycle.CONFIG.write_bytes(managed.CONFIG)
    monkeypatch.setattr(lifecycle, "PROVIDER", tmp_path / "provider.key")
    lifecycle.PROVIDER.write_bytes(bytes(32))
    release = root / "releases" / version
    release.mkdir(parents=True)
    site = release / "venv/lib/python3.12/site-packages"
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        archive.extractall(site)
    (release / "runtime-requirements.txt").write_bytes(inputs[3])
    monkeypatch.setattr(managed, "ROOT", root)
    monkeypatch.setattr(managed, "RELEASES", root / "releases")
    monkeypatch.setattr(installer, "validate_inputs", lambda _: inputs)
    monkeypatch.setattr(installer.os, "geteuid", lambda: 0)
    monkeypatch.setattr(installer.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(lifecycle, "mutation_lock", nullcontext)
    monkeypatch.setattr(
        managed, "write_new", lambda path, data, mode: path.write_bytes(data)
    )
    monkeypatch.setattr(managed, "classify", lambda *a: "partial_or_unknown")
    monkeypatch.setattr(managed, "preserved_authority", lambda: (11, 12, 13, 14))
    monkeypatch.setattr(managed, "preserved_identities", managed.preserved_authority)
    for name in (
        "metadata",
        "installed_authority",
        "conflict_record",
        "service_authority",
        "require_no_processes",
    ):
        monkeypatch.setattr(managed, name, lambda *a, **kw: None)
    monkeypatch.setattr(
        lifecycle,
        "service_state",
        lambda pf, unit: {
            "UnitFileState": "masked" if unit.startswith("getty") else "disabled",
            "ActiveState": "inactive",
        },
    )
    preflight.preflight = lambda **kw: SimpleNamespace(ok=True)
    activated = []
    monkeypatch.setattr(managed, "activate_payload", activated.append)
    calls = []

    def run(args, **kw):
        if kw.get("interactive"):
            assert args[-2:] == ("auth", "create-admin")
            calls.append("admin")
            if len(calls) == 1:
                raise KeyboardInterrupt
        elif kw.get("capture"):
            return b"1\n" if committed else b"0\n"
        else:
            assert args[0] == "/usr/bin/systemctl"

    with pytest.raises(KeyboardInterrupt):
        lifecycle.finish_setup(bundle, version, wheel, preflight, run, resume=False)
    marker = root / "pending-admin"
    assert marker.exists() and not activated
    original = marker.read_bytes()
    marker.write_bytes(b"other candidate")
    with pytest.raises(installer.InstallError, match="administrator_setup_changed"):
        installer.Installation(bundle, run).install()
    assert not activated
    marker.write_bytes(original)
    template = site / "postcardscene/web/templates/login.html"
    content = template.read_bytes()
    if committed:
        template.write_bytes(b"!" * len(content))
    else:
        template.unlink()
    with pytest.raises(installer.InstallError, match="staged_application_invalid"):
        installer.Installation(bundle, run).install()
    assert marker.read_bytes() == original and calls == ["admin"] and not activated
    template.write_bytes(content)
    installer.Installation(bundle, run).install()
    assert activated == [managed.RELEASES / version]
    assert len(calls) == (1 if committed else 2)
    assert not marker.exists()


def test_process_quiescence_waits_boundedly_without_killing_foreign_processes(
    monkeypatch,
):
    states = iter((True, False))
    monkeypatch.setattr(host, "owned_processes", lambda _: next(states))
    monkeypatch.setattr(host.time, "sleep", lambda _: None)
    host.require_no_processes((11, 12, 13, 14))
    monkeypatch.setattr(host, "owned_processes", lambda _: True)
    times = iter((0, 16))
    monkeypatch.setattr(host.time, "monotonic", lambda: next(times))
    with pytest.raises(host.InstallError, match="owned_processes_remain"):
        host.require_no_processes((11, 12, 13, 14))


def test_process_inspection_checks_all_uid_authority_fields(tmp_path, monkeypatch):
    process = tmp_path / "123"
    process.mkdir()
    status = process / "status"
    monkeypatch.setattr(host, "Path", lambda _: tmp_path)
    status.write_text("Name:\ttest\nUid:\t0\t11\t0\t0\n")
    assert host.owned_processes((11, 12, 13, 14))
    status.write_text("Name:\ttest\nUid:\t0\t0\t0\t0\n")
    assert not host.owned_processes((11, 12, 13, 14))
