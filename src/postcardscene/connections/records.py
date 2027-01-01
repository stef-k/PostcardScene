"""Immutable read snapshots and short revision-checked writes."""

import json
import secrets
from dataclasses import dataclass, field, replace

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import JSON, ForeignKey, Index, String, func, select, text
from sqlalchemy.orm import Mapped, mapped_column

from postcardscene import domain
from postcardscene.persistence import Base

from . import data, files, weather
from .destination import KIND, origin
from .response import MAX


class Binding(Base):
    __tablename__ = "provider_connection"
    source_id: Mapped[int] = mapped_column(
        ForeignKey("source.id", ondelete="CASCADE"), primary_key=True
    )
    immich_account: Mapped[str | None] = mapped_column(String(36))
    revision: Mapped[str] = mapped_column(String(32))
    approved: Mapped[list] = mapped_column(JSON)
    review: Mapped[bool]
    version: Mapped[int | None]
    nonce: Mapped[bytes | None]
    ciphertext: Mapped[bytes | None]


class Fault(ValueError):
    """Fixed reason safe for status."""


@dataclass(frozen=True)
class Saved:
    instance: str
    revision: str
    name: str
    enabled: bool
    config: dict
    approved: list
    review: bool = False
    envelope: tuple = field(default=(None, None, None), repr=False)

    def aad(self):
        c = self.config
        if c.get("kind") in data.KINDS:
            return json.dumps(
                [
                    1,
                    self.instance,
                    c["kind"],
                    c["network"],
                    self.approved,
                    c["origin"],
                    c["path"],
                    c["auth"],
                    "X-Api-Key",
                ],
                separators=(",", ":"),
            ).encode()
        if c.get("kind") == "immich":
            return json.dumps(
                [
                    1,
                    self.instance,
                    "immich",
                    c["origin"],
                    c["account"],
                    c["network"],
                    self.approved,
                    c["auth"],
                ],
                separators=(",", ":"),
            ).encode()
        if "providers" in c:
            return json.dumps(
                weather.binding(self.instance, c), separators=(",", ":")
            ).encode()
        return json.dumps(
            [
                1,
                self.instance,
                KIND,
                c["network"],
                c["origin"],
                self.approved,
                c["project"],
                c["auth"],
            ],
            separators=(",", ":"),
        ).encode()

    def secret(self):
        version, nonce, cipher = self.envelope
        if self.config["auth"] == "anonymous":
            if self.envelope != (None, None, None):
                raise Fault("credential")
            return b""
        if version != 1:
            raise Fault("credential")
        try:
            token = AESGCM(files.key()).decrypt(nonce, cipher, self.aad())
            validate_token(token)
            return token
        except (InvalidTag, KeyError, OSError, TypeError, ValueError):
            raise Fault("credential") from None

    def authorize(self, grants):
        if self.review:
            raise Fault("review")
        if validate(self.config, grants) != self.approved:
            raise Fault("approval")


def validate_token(token):
    if not 1 <= len(token) <= 512 or not all(33 <= byte <= 126 for byte in token):
        raise Fault("token")


def provider(c):
    if c.get("kind") in data.KINDS:
        return c["kind"]
    if c.get("kind") == "immich":
        return "immich"
    return "weather" if "providers" in c else KIND


def validate(c, grants, *, enrolling=False, testing=False):
    if isinstance(c, dict) and "providers" in c:
        try:
            return weather.authority(c)
        except (KeyError, TypeError, ValueError, OverflowError):
            raise Fault("configuration") from None
    if not isinstance(c, dict):
        raise Fault("configuration")
    immich = provider(c) == "immich"
    specific = {"kind", "account", "originals"} if immich else {"project"}
    external = provider(c) in data.KINDS
    if external:
        try:
            data.validate(c, testing)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise Fault("configuration") from None
    elif set(c) != {"version", "network", "minutes", "origin", "auth"} | specific:
        raise Fault("configuration")
    if immich:
        from postcardscene.immich.selection import identity

        if type(c["originals"]) is not bool or c["auth"] != "token":
            raise Fault("configuration")
        try:
            if not enrolling or c["account"] is not None:
                identity(c["account"])
        except ValueError:
            raise Fault("account") from None
    if (
        type(c["version"]) is not int
        or c["version"] != 1
        or c["auth"] not in ("anonymous", "token")
        or c["network"] not in ("public", "private")
    ):
        raise Fault("configuration")
    if (
        not external
        and not immich
        and (type(c["project"]) is not int or not 1 <= c["project"] <= MAX)
    ):
        raise Fault("project")
    if type(c["minutes"]) is not int or not 5 <= c["minutes"] <= 1440:
        raise Fault("minutes")
    try:
        target = origin(c["origin"])
    except (ValueError, TypeError):
        raise Fault("origin") from None
    if target.url != c["origin"]:
        raise Fault("origin")
    if c["network"] == "public":
        if target.port != 443:
            raise Fault("origin")
        return []
    key = provider(c) + " " + target.url if immich or external else target.url
    if not grants.get(key):
        raise Fault("approval")
    return grants[key]


def snapshot(source, b):
    if (
        not isinstance(source.configuration, dict)
        or source.kind != provider(source.configuration)
        or b is None
        or (
            source.kind == "immich"
            and (
                not b.immich_account
                or source.configuration.get("account") != b.immich_account
            )
        )
    ):
        raise Fault("configuration")
    return Saved(
        source.instance,
        b.revision,
        source.name,
        source.enabled,
        source.configuration,
        b.approved,
        b.review,
        (b.version, b.nonce, b.ciphertext),
    )


def current(session, instance, revision):
    source = session.scalar(
        select(domain.Source).where(domain.Source.instance == instance)
    )
    if source is None:
        raise Fault("conflict")
    binding = session.get(Binding, source.id)
    value = snapshot(source, binding)
    if value.revision != revision:
        raise Fault("conflict")
    return source, binding, value


def prepare(old, name, enabled, config, token, *, clear=False, confirmed=False):
    if not 1 <= len(name.strip()) <= 128:
        raise Fault("name")
    if old and provider(old.config) != provider(config):
        raise Fault("configuration")
    if (
        old
        and provider(config) == "immich"
        and any(old.config[k] != config[k] for k in ("account", "origin"))
    ):
        raise Fault("account")
    grants = files.available() if config["network"] == "private" else {}
    approved = validate(config, grants)
    draft = Saved(
        old.instance if old else secrets.token_hex(32),
        secrets.token_hex(16),
        name.strip(),
        enabled,
        config,
        approved,
    )
    if not confirmed and (
        (old and old.review)
        or (old and old.approved != approved)
        or (
            "providers" not in config
            and approved
            and (not old or old.config["origin"] != config["origin"])
        )
    ):
        raise Fault("review")
    if config["auth"] == "anonymous":
        if token or (old and old.config["auth"] == "token" and not clear):
            raise Fault("clear")
        return draft
    if not token:
        if not old or old.review or draft.aad() != old.aad():
            raise Fault("token")
        old.secret()
        envelope = old.envelope
    else:
        validate_token(token)
        if provider(config) in data.KINDS:
            data.headers(config, token)
        nonce = secrets.token_bytes(12)
        try:
            envelope = (
                1,
                nonce,
                AESGCM(files.key()).encrypt(nonce, token, draft.aad()),
            )
        except (KeyError, ValueError, OSError):
            raise Fault("credential") from None

    return replace(draft, envelope=envelope)


def save(session, old, draft):
    if old:
        source, b, value = current(session, old.instance, old.revision)
        if value != old:
            raise Fault("conflict")
        if (old.enabled, old.config, old.approved, old.review, old.envelope) != (
            draft.enabled,
            draft.config,
            draft.approved,
            draft.review,
            draft.envelope,
        ):
            domain.guard_dependency(session, domain.Source, source.id)
            if source.kind == "mapped_json":
                valid = {f["id"] for f in draft.config["fields"]}
                for widget in session.scalars(
                    select(domain.Widget).where(domain.Widget.source_id == source.id)
                ):
                    if widget.configuration.get("mapping") not in valid:
                        raise Fault("used")
    else:
        if session.scalar(select(func.count()).select_from(Binding)) >= 32:
            raise Fault("capacity")
        source = domain.Source(
            kind=provider(draft.config),
            instance=draft.instance,
        )
        session.add(source)
    source.name, source.configuration, source.enabled = (
        draft.name,
        draft.config,
        draft.enabled,
    )
    if not old:
        session.flush()
        b = Binding(source_id=source.id)
        session.add(b)
    b.immich_account = draft.config.get("account")
    b.revision, b.approved, b.review = draft.revision, draft.approved, draft.review
    b.version, b.nonce, b.ciphertext = draft.envelope
    session.flush()


def revoke(session, *, all_connections):
    if all_connections:
        session.get(UtilitySettings, 1).revision = secrets.token_hex(16)
    for source, b in session.execute(select(domain.Source, Binding).join(Binding)):
        if (
            all_connections
            or b.version is not None
            or source.configuration.get("auth") == "token"
        ):
            b.version = b.nonce = b.ciphertext = None
            b.approved = []
            b.review = True
            b.revision = secrets.token_hex(16)


class UtilitySettings(Base):
    __tablename__ = "utility_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    revision: Mapped[str] = mapped_column(String(32))


class Component(Base):
    __tablename__ = "utility_component"
    __table_args__ = (
        Index(
            "single_source_id",
            "source_id",
            unique=True,
            sqlite_where=text("mapping_id IS NULL"),
        ),
        Index(
            "single_instance",
            "instance",
            unique=True,
            sqlite_where=text("mapping_id IS NULL"),
        ),
        Index("mapped_source_id", "source_id", "mapping_id", unique=True),
        Index("mapped_instance", "instance", "mapping_id", unique=True),
    )
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(8))
    instance: Mapped[str | None] = mapped_column(String(64))
    mapping_id: Mapped[str | None] = mapped_column(String(32))
    options: Mapped[dict] = mapped_column(JSON)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("source.id", ondelete="RESTRICT")
    )


def weather_source(session, source):
    if not source or source.kind != "weather" or not source.enabled:
        raise Fault("disabled")
    saved = snapshot(source, session.get(Binding, source.id))
    saved.authorize({})
    return saved


def data_source(session, source, kind, mapping=None):
    if (
        not source
        or not source.enabled
        or source.kind != kind
        or kind not in data.KINDS
    ):
        raise Fault("disabled")
    saved = snapshot(source, session.get(Binding, source.id))
    saved.authorize(files.available() if saved.config["network"] == "private" else {})
    saved.secret()
    if (
        kind == "mapped_json"
        and mapping is not None
        and not any(f["id"] == mapping for f in saved.config["fields"])
    ):
        raise Fault("conflict")
    return saved


class SecondFeed(Base):
    __tablename__ = "second_feed"
    widget_id: Mapped[int] = mapped_column(
        ForeignKey("widget.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id", ondelete="RESTRICT"))


def references(source_id):
    return (domain.Widget.source_id == source_id) | domain.Widget.id.in_(
        select(SecondFeed.widget_id).where(SecondFeed.source_id == source_id)
    )


def validate_panel(session, source, fields):
    if fields["kind"] in ("mapped_value", "headlines"):
        kind = "feed" if fields["kind"] == "headlines" else "mapped_json"
        try:
            mapping = fields["configuration"].get("mapping")
            if kind == "mapped_json" and not mapping:
                raise ValueError
            data_source(session, source, kind, mapping)
        except ValueError:
            raise domain.DomainError("Choose a reviewed Source and field.") from None
    elif source and source.kind in ("mapped_json", "feed"):
        raise domain.DomainError("Use a data panel for this Source.")
