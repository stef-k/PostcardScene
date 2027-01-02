"""Validate isolated Test reads before charging the shared slot."""

from dataclasses import replace

from postcardscene.connections import data as external
from postcardscene.connections import weather
from postcardscene.connections.records import Fault, validate, validate_token


class TestAdmission:
    def begin(self, saved, fields, token, epoch):
        if self.occupied("periodic"):
            raise Fault("busy")
        config = dict(fields["config"])
        if config.get("kind") == "immich":
            raise Fault("configuration")
        member = config.pop("operation", None)
        if member:
            return self.weather_test(saved, fields, config, member, token, epoch)
        if "providers" in config or (saved and "providers" in saved.config):
            raise Fault("configuration")
        approved = validate(config, self.grants, testing=True)
        if config.get("kind") in external.KINDS:
            return self.data_test(saved, fields, config, approved, token, epoch)
        if saved and saved.config.get("kind") in external.KINDS:
            raise Fault("configuration")
        if token:
            validate_token(token)
            if config["auth"] != "token":
                raise Fault("token")
        elif config["auth"] == "token":
            if not saved or any(
                config[k] != saved.config[k]
                for k in ("project", "origin", "network", "auth")
            ):
                raise Fault("token")
            token = None
        return self.start_test(saved, fields, config, approved, token, epoch)

    def data_test(self, saved, fields, c, approved, token, epoch):
        if saved and saved.config.get("kind") != c["kind"]:
            raise Fault("configuration")
        if c["auth"] == "token":
            if (
                not token
                and saved
                and saved.aad() == replace(saved, config=c, approved=approved).aad()
            ):
                token = None
            if token is not None:
                validate_token(token)
                external.headers(c, token)
        elif token:
            raise Fault("clear")
        return self.start_test(
            saved, fields, c | dict(inspect=True), approved, token, epoch
        )

    def weather_test(self, saved, fields, c, member, token, epoch):
        if saved and "providers" not in saved.config:
            raise Fault("configuration")
        if member == weather.SEARCH:
            weather.query(c["query"])
            if set(c) != {"query"}:
                raise Fault("configuration")
        else:
            validate(c, {})
            if member not in c["providers"]:
                raise Fault("configuration")
        if member == weather.PIRATE:
            if not token and saved and saved.aad() == replace(saved, config=c).aad():
                token = None
            if token is not None:
                validate_token(token)
        elif token:
            raise Fault("token")
        c["operation"] = member
        return self.start_test(saved, fields, c, [], token, epoch)
