"""Small versioned form deltas for the guided workspace."""

from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path

from flask import render_template, request, url_for

from postcardscene import guided_photos as guided
from postcardscene.photo_client import PhotoClient, photos
from postcardscene.photo_drafts import (
    Conflict,
    Revoked,
    StorageError,
    Unavailable,
    approved,
    copy_name,
)
from postcardscene.photo_groups import Folder, Group, mounted_conflicts
from postcardscene.photo_overlap import Binding, Comparison, GroupFailure, effective
from postcardscene.presentations import ConfirmationError
from postcardscene.web.presentation_receipts import receipt

ERRORS = {
    "no_picks": "No eligible picks. Check for missing, renamed or unsupported photos. Restore the original names or change your choices.",
    "runtime": "Photo setup is unavailable. Check that the runtime is running with the same approved roots.",
    "invalid": "Check the approved folder path. Use a direct path without links. For changed photos, refresh under Advanced → Sources.",
    "unavailable": "Folder unavailable. Check the path, mount and runtime read permissions.",
    "empty": "No files found. Include subfolders or choose another folder.",
    "unsupported": "No supported photos found in the sample. Try a folder with JPEG or PNG photos.",
    "limit": "Sample limit reached. Try a smaller folder or smaller images.",
    "timeout": "Photo setup took too long. Check storage and try again.",
}


def approved_path(book, kind, path):
    if kind not in ("local_directory", "mounted_directory"):
        raise ValueError(ERRORS["invalid"])
    return approved(path, book.policy)


class NetworkReserved(ValueError):
    """A mounted Source or draft choice reserves this Local folder."""


def check_location(session, draft, kind, path):
    """Check a direct folder against Source and editor declarations."""
    if kind == "local_directory":
        probe = Group(Folder(None, kind, path, False, None))
        if 0 in mounted_conflicts(session, (probe, *draft.content.groups)):
            raise NetworkReserved("Choose Network for mounted folders.")


def location(book, draft):
    kind = request.form["kind"]
    path = approved_path(book, kind, request.form["path"])
    with book.database.transaction() as session:
        check_location(session, draft, kind, path)
    return kind, path


def browse(book, draft, action):
    kind, path = location(book, draft)
    reply = photos(action, path, kind=kind)
    if "error" in reply:
        raise ConfirmationError(reply["error"])
    with book.database.transaction() as session:
        book.load(session, draft.summary.id, draft.summary.revision)
    root = next(
        root for root in book.policy.allowed_roots if Path(path).is_relative_to(root)
    )
    crumbs = [root]
    for part in Path(path).relative_to(root).parts:
        crumbs.append(crumbs[-1] / part)
    return dict(
        path=path,
        kind=kind,
        html=render_template("photo_folder.html", crumbs=crumbs, **reply),
    )


def inspect_photo(book, draft):
    kind, path = location(book, draft)
    disconnected = request.environ.get("waitress.client_disconnected")
    with closing(PhotoClient(disconnected=disconnected)) as client:
        reply = photos(
            "picks", path, candidates=[request.form["exact"]], kind=kind, client=client
        )
    with book.database.transaction() as session:
        current = book.load(session, draft.summary.id, draft.summary.revision)
        check_location(session, current, kind, path)
    if reply.get("unsupported"):
        raise ValueError("Unsupported or damaged photo. Try another image.")
    if reply.get("error") == "no_picks":
        raise ValueError(
            "Photo missing or changed. Reopen this folder to refresh the list."
        )
    if "error" in reply:
        raise ConfirmationError(reply["error"])
    return dict(photo=reply["images"][0]["photo"])


def add(book, draft):
    kind, path = location(book, draft)
    picks = request.form.getlist("pick")
    if "exact" in request.form:
        name = request.form["exact"]
        result = photos("lookup", path, candidates=name, kind=kind)
        if "error" in result:
            raise ConfirmationError(result["error"])
        if not result["names"]:
            raise ValueError(
                "Photo not found. Check the exact file name and extension."
            )
        picks = [name]
    scope = request.form.get("scope")
    if not picks and scope not in ("direct", "recursive"):
        raise ValueError("Choose a folder scope or direct photos.")
    return book.add(
        draft.summary, kind, path, recursive=scope == "recursive", picks=picks or None
    )


def decision(book, draft):
    form = request.form
    try:
        broad, narrow = int(form["broad"]), int(form["narrow"])
        names = draft.content.groups[narrow].picks or ()
        positions = form["covered"].split(maxsplit=len(names))
        if len(positions) > len(names):
            raise ValueError
        covered = tuple(names[int(i)] for i in positions)
    except (ValueError, IndexError):
        raise ValueError("Check overlap again.") from None
    pair = Comparison(
        broad,
        narrow,
        covered,
        form["evidence"],
        form["status"],
        form.get("choice") or None,
        form["ticket"],
    )
    return guided.decide(book, draft.summary, pair, form["intent"])


def mutate(book, draft, action):
    form = request.form
    if action == "settings":
        return book.change(
            draft.summary,
            **{key: form[key] for key in ("name", "seconds", "fit", "mode")},
        )
    if action == "add":
        return add(book, draft)
    if action == "remove":
        return book.remove(draft.summary, int(form["index"]), form.get("photo"))
    if action == "decide":
        return decision(book, draft)
    raise ValueError("Unknown draft action.")


def comparison(rows, pairs, pair):
    # Return small positions instead of posting hundreds of names back in a ticket.
    picks = rows[pair.narrow].group.picks or ()
    positions = {name: i for i, name in enumerate(picks)}
    fields = asdict(pair)
    fields["covered"] = " ".join(str(positions[n]) for n in pair.covered)
    proposal = [replace(p, choice="broader") if p == pair else p for p in pairs]
    order = [i + 1 for i, _ in effective(rows, proposal)]
    return pair, fields, order


def selection(draft, pairs=()):
    rows = [Binding(g, False, ()) for g in draft.content.groups]
    selected = effective(rows, pairs)
    count = sum(len(g.picks or ()) for _, g in selected)
    folders = sum(g.picks is None for _, g in selected)
    return dict(
        revision=draft.summary.revision,
        modified=draft.summary.modified_ns // 1000000,
        low=draft.low_space,
        groups=len(rows),
        folders=folders,
        count=count,
        blocked=draft.conflicts,
        repeat=any(p.status == "uncertain" or p.choice == "both" for p in pairs),
        unresolved=sum(not p.resolved for p in pairs),
        html=render_template(
            "photo_selection.html",
            draft=draft,
            order=[i for i, _ in selected],
            comparisons=[comparison(rows, pairs, p) for p in pairs],
            included={
                (p.narrow, name): i
                for i, p in enumerate(pairs, 1)
                if p.choice == "broader"
                for name in p.covered
            },
        ),
    )


def operation(book, draft, action):
    expected = draft.summary
    if action == "status":
        return dict(revision=expected.revision)
    if action in ("browse", "list_photos"):
        return browse(book, draft, action)
    if action == "inspect":
        return inspect_photo(book, draft)
    if action == "save":
        identity, instance, low = guided.save_with_instance(
            book,
            expected,
            request.form.get("proof"),
            as_copy=request.form.get("intent") == "copy",
        )
        url = url_for("presentations.review", identity=identity)
        outcome = "saved-low" if low else "saved"
        return dict(url=url, receipt=receipt(book, url, outcome, instance=instance))
    if action == "compare":
        return selection(draft, guided.compare(book, expected))
    if action == "preview":
        result = guided.preview(book, expected)
        with book.database.transaction() as session:
            current = book.load(session, expected.id, result.summary.revision)
        return selection(current, result.comparisons) | dict(
            proof=result.proof,
            recovery=result.recovery,
            reviewed_name=current.content.name.strip(),
            preview=render_template(
                "photo_preview.html",
                recovery=result.recovery,
                suggestion=copy_name(current.content.name.strip()),
                samples=zip(result.groups, result.samples, strict=True),
            ),
        )
    changed = mutate(book, draft, action)
    return selection(changed) | dict(
        duplicate=action == "add" and draft.content.groups == changed.content.groups
    )


def editor(book, identity):
    try:
        with book.database.transaction() as session:
            draft = book.load(session, identity, request.form["revision"])
        return operation(book, draft, request.form["action"])
    except Revoked as exc:
        return dict(error=str(exc), expired=True), 401
    except Conflict as exc:
        return dict(
            error=str(exc), conflict=True, unavailable=isinstance(exc, Unavailable)
        ), 409
    except StorageError as exc:
        return dict(error=str(exc), storage=True), 503
    except GroupFailure as exc:
        return dict(error=ERRORS.get(str(exc), ERRORS["invalid"]), index=exc.index), 422
    except ConfirmationError as exc:
        return dict(error=ERRORS.get(str(exc), ERRORS["invalid"])), 422
    except ValueError as exc:
        return dict(error=str(exc)), 422
