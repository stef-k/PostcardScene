"""Local commands require the service account's host/filesystem authority."""

import click
from flask import current_app
from flask.cli import AppGroup
from sqlalchemy.exc import SQLAlchemyError

from postcardscene.accounts import set_password, validate_password, validate_username
from postcardscene.persistence import DatabaseError
from postcardscene.session_secret import initialize_secret, read_secret

auth_cli = AppGroup("auth", help="Host-authorized administrator setup and recovery.")


@auth_cli.command("init-secret")
def init_secret():
    """Provision a signing key once, without printing or replacing it."""
    try:
        initialize_secret(current_app.config["SESSION_SECRET_PATH"])
    except (OSError, ValueError) as error:
        raise click.ClickException(
            "Signing-key setup failed; verify private path and ownership."
        ) from error
    click.echo("Signing key ready.")


def prompt_field(label, validate, *, hidden=False, value=None):
    while True:
        if value is None:
            value = click.prompt(
                label, hide_input=hidden, default="", show_default=False
            )
        try:
            validate(value)
            return value
        except ValueError as error:
            click.echo(f"{error} Try again.", err=True)
            value = None


def prompt_password():
    while True:
        password = prompt_field("Password", validate_password, hidden=True)
        confirmation = click.prompt(
            "Confirm password", hide_input=True, default="", show_default=False
        )
        if confirmation == password:
            return password
        click.echo("Passwords do not match. Try again.", err=True)


def change_password(username, initial):
    try:
        read_secret(current_app.config["SESSION_SECRET_PATH"])
        if initial:
            click.echo(
                "Create your PostcardScene administrator in this window. "
                "Your Ubuntu account stays unchanged."
            )
        click.echo(
            "Use 1–64 characters for the username, with no spaces at either end. "
            "Enter a new password of 12–128 characters twice. It stays hidden."
        )
        username = prompt_field("Username", validate_username, value=username)
        password = prompt_password()
        set_password(
            current_app.extensions["postcardscene.database"],
            username,
            password,
            initial=initial,
        )
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    except (OSError, DatabaseError, SQLAlchemyError) as error:
        raise click.ClickException(
            "Administrator update failed; verify signing key, database and migrations."
        ) from error
    click.echo(
        "Administrator created." if initial else "Password reset; all sessions revoked."
    )


@auth_cli.command("create-admin")
@click.option("--username")
def create_admin(username):
    """Create the initial administrator; refuses an existing account."""
    change_password(username, True)


@auth_cli.command("reset-password")
@click.option("--username")
def reset_password(username):
    """Reset the existing administrator's password and revoke every session."""
    change_password(username, False)
