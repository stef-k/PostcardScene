"""Read the host's narrowly scoped Google Chrome Stable APT signing authority."""

import stat

PACKAGE = "google-chrome-stable"
LAUNCHER = "/opt/google/chrome/google-chrome"
REPO = "https://dl.google.com/linux/chrome-stable/deb"
KEY = "/usr/share/keyrings/google-chrome.gpg"
SOURCE = "/etc/apt/sources.list.d/google-chrome.sources"
INDEX = (
    "/var/lib/apt/lists/dl.google.com_linux_chrome-stable_deb_dists_stable_InRelease"
)
SIGNER = "EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796"


class AuthorityError(Exception):
    """Fixed Chrome source and signing authority failure."""


def verify_source(host):
    expected = {
        "Types: deb",
        f"URIs: {REPO}/",
        "Suites: stable",
        "Components: main",
        "Architectures: arm64",
        f"Signed-By: {KEY}",
    }
    for path in (SOURCE, KEY, INDEX):
        if not host.exists(path):
            raise AuthorityError("chrome_apt_authority_invalid")
        info = host.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise AuthorityError("chrome_apt_authority_invalid")
    lines = [line.strip() for line in host.read(SOURCE).splitlines()]
    fields = [line for line in lines if line and not line.startswith("#")]
    allowed = expected | {"X-Repolib-Name: Google Chrome", "Enabled: yes"}
    if not expected <= set(fields) <= allowed or len(fields) != len(set(fields)):
        raise AuthorityError("chrome_apt_authority_invalid")
    status, target = host.command(
        (
            "/usr/bin/apt-get",
            "indextargets",
            "--format",
            "$(SOURCESENTRY) $(TRUSTED)",
            "Site: " + REPO,
            "Identifier: Packages",
            "Architecture: arm64",
        )
    )
    if status or target.split() != [SOURCE + ":1", "yes"]:
        raise AuthorityError("chrome_apt_authority_invalid")
    status, keys = host.command(
        (
            "/usr/bin/gpg",
            "--no-options",
            "--homedir",
            "/nonexistent",
            "--batch",
            "--trust-model",
            "always",
            "--no-default-keyring",
            "--keyring",
            KEY,
            "--with-colons",
            "--list-keys",
        )
    )
    records = keys.splitlines()
    if (
        status
        or sum(line.startswith("pub:") for line in records) != 1
        or next((line for line in records if line.startswith("fpr:")), "")
        != f"fpr:::::::::{SIGNER}:"
    ):
        raise AuthorityError("chrome_apt_authority_invalid")
    status, signatures = host.command(
        (
            "/usr/bin/gpgv",
            "--status-fd",
            "1",
            "--keyring",
            KEY,
            INDEX,
        )
    )
    if status or not any(
        line.startswith("[GNUPG:] VALIDSIG ") and line.split()[-1] == SIGNER
        for line in signatures.splitlines()
    ):
        raise AuthorityError("chrome_apt_authority_invalid")
