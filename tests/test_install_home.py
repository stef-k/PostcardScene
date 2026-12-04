"""Root-owned home publication and recovery without adopting foreign authority."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from test_native_install import bundle as bundle
from test_native_install import installer

pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="requires root ownership")


@pytest.fixture
def managed_home(bundle, tmp_path, monkeypatch):
    installer.load_support(bundle)
    home = sys.modules["postcardscene_install_home"]
    monkeypatch.setattr(home, "HOME", tmp_path / "postcardscene")
    monkeypatch.setattr(home, "check_storage", lambda: None)
    monkeypatch.setattr(home.host, "trusted_parent", lambda _: None)
    account = SimpleNamespace(
        pw_dir=str(home.host.DATABASE.parent), pw_uid=1001, pw_gid=1002
    )
    monkeypatch.setattr(home.pwd, "getpwnam", lambda _: account)
    return home, account, (1001, 1003, 1002, 1004)


def test_published_home_recovers_before_passwd_change(managed_home):
    home, account, identities = managed_home

    def interrupted(args):
        if args[0].endswith("usermod"):
            raise KeyboardInterrupt
        subprocess.run(args, check=True)

    with pytest.raises(KeyboardInterrupt):
        home.provision(identities, interrupted)
    assert home.inspect(identities) == "published"
    original = home.HOME.stat()

    def finish(args):
        assert args == ("/usr/sbin/usermod", "--home", str(home.HOME), "postcardscene")
        account.pw_dir = str(home.HOME)

    home.provision(identities, finish)
    assert home.inspect(identities) == "ready"
    assert os.path.samestat(home.HOME.stat(), original)
    home.provision(identities, lambda _: pytest.fail("changed ready account"))


@pytest.mark.parametrize(
    "kind", ["empty", "symlink", "owned_unmarked", "nested_symlink"]
)
def test_collisions_never_authorize_account_change(managed_home, kind):
    home, account, identities = managed_home
    foreign = home.HOME.parent / "unrelated"
    foreign.mkdir()
    (foreign / "keep").touch()
    if kind == "symlink":
        home.HOME.symlink_to(foreign, target_is_directory=True)
    elif kind == "empty":
        home.HOME.mkdir(mode=0o700)
    else:
        for path in home.directories(home.HOME):
            path.mkdir(mode=0o700)
            os.chown(path, *identities[::2])
        if kind == "nested_symlink":
            home_record = home.HOME / home.RECORD
            home_record.write_bytes(home.RECORD_BYTES)
            path = home.HOME / home.COMMON / home.CONTEXTS[1]
            (path / "profile/BrowserMetrics").rmdir()
            (path / "profile").rmdir()
            path.rmdir()
            path.symlink_to(foreign)
    with pytest.raises((OSError, home.InstallError)):
        home.provision(identities, lambda _: pytest.fail("modified colliding home"))
    assert account.pw_dir == str(home.host.DATABASE.parent)
    assert (foreign / "keep").is_file()


def test_existing_managed_home_keeps_legacy_data_with_fresh_chrome_profiles(
    managed_home,
):
    home, account, identities = managed_home
    runtime, _, shared, _ = identities
    home.HOME.mkdir(mode=0o700)
    os.chown(home.HOME, runtime, shared)
    account.pw_dir = str(home.HOME)
    (home.HOME / home.RECORD).write_bytes(home.RECORD_BYTES)
    legacy = home.HOME / "snap/chromium/common/postcardscene/trusted_image/profile"
    legacy.mkdir(parents=True)
    data = legacy / "Cookies"
    data.write_bytes(b"old profile remains untouched")
    old = data.stat()
    home.provision(identities, lambda args: subprocess.run(args, check=True))
    for role in home.CONTEXTS:
        root = home.HOME / "chrome" / role
        assert (root / home.MARKER).read_bytes() == role.encode("ascii")
        assert (root / "profile/BrowserMetrics").is_dir()
    assert data.read_bytes() == b"old profile remains untouched"
    assert os.path.samestat(old, data.stat())
    home.provision(identities, lambda _: pytest.fail("replaced an existing home"))
