export function ask(question, action) {
  const dialog = document.getElementById("decision");
  dialog.querySelector("p").textContent = question;
  dialog.querySelector('[value="accept"]').textContent = action;
  dialog.returnValue = "";
  return new Promise((resolve) => {
    dialog.onclose = () => resolve(dialog.returnValue === "accept");
    dialog.showModal();
    dialog.querySelector('[value="cancel"]').focus();
  });
}

export function autosave(state, editor, notify, refresh, blocked) {
  const el = (id) => document.getElementById(id);
  let timer,
    writing,
    dirty = false,
    failed = false,
    leave = false,
    version = 0;
  let decisions = {};
  async function request(action, fields = {}) {
    const response = await fetch(location.pathname, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": editor.dataset.csrf,
      },
      body: JSON.stringify({ action, revision: state.revision, ...fields }),
    });
    if (response.redirected) throw new Error("Sign in and reopen the draft.");
    if (response.status === 413) throw new Error("Reduce the draft to 4 MiB.");
    const data = await response.json();
    if (!response.ok || data.error)
      throw new Error(data.error || "Sign in again or reload.");
    return data;
  }
  async function send() {
    const current = version;
    const sent = decisions;
    decisions = {};
    try {
      const data = await request("update", {
        show: state.show,
        decisions: sent,
      });
      if (!data.revision) throw new Error("Missing acknowledgment.");
      state.revision = data.revision;
      if (current === version) {
        dirty = false;
        notify(
          "Draft saved · " +
            data.modified +
            (data.warning ? " · Storage low" : ""),
        );
        refresh();
      }
    } catch (error) {
      failed = true;
      decisions = { ...sent, ...decisions };
      notify("Checking save status");
      let same = false;
      try {
        const reply = await fetch(location.pathname + "?status=1");
        same = (await reply.json()).revision === state.revision;
      } catch {}
      el("repair").hidden = false;
      el("retry").disabled = !same;
      notify(
        same
          ? "Changes not saved. " + error.message
          : "Save uncertain or another tab changed the draft. Reload before editing.",
      );
    }
  }
  async function flush() {
    clearTimeout(timer);
    if (blocked()) return false;
    while (dirty && !failed && !blocked()) {
      if (!writing)
        writing = send().finally(() => {
          writing = null;
        });
      await writing;
    }
    return !failed && !dirty && !blocked();
  }
  function changed(decision = {}) {
    Object.assign(decisions, decision);
    dirty = true;
    version++;
    clearTimeout(timer);
    el("confirmSave").hidden = true;
    if (!failed) {
      notify("Saving…");
      timer = setTimeout(flush, 350);
    }
  }
  function go(url) {
    leave = true;
    location.assign(url);
  }
  el("retry").onclick = () => {
    failed = false;
    el("repair").hidden = true;
    flush();
  };
  el("discard").onclick = () => {
    leave = true;
    location.reload();
  };
  el("closeDraft").onclick = async () => {
    if (await flush()) go(editor.dataset.home);
  };
  window.onbeforeunload = (e) => {
    if (!leave && (dirty || blocked())) {
      e.preventDefault();
      e.returnValue = true;
    }
  };
  editor.addEventListener("focusout", (e) => {
    if (e.target.matches("input,textarea") && dirty) flush();
  });
  const $ = el,
    show = state.show;
  let proof;
  $("review").onclick = async () => {
    if (!(await flush())) return;
    const reviewed = version;
    const data = await request("review");
    if (reviewed !== version) return;
    proof = data.proof;
    $("confirmSave").hidden = false;
    $("confirmSave").querySelector("p").textContent =
      (state.original ? "Copy of " + state.original.join(" ") + " · " : "") +
      "Save " +
      show.name +
      " as a new inactive show with " +
      show.scenes.length +
      " Scenes? " +
      data.pending +
      " catalogs pending. Missing or offline media may be omitted.";
    const list = $("confirmSave").querySelector("ol");
    list.replaceChildren();
    show.scenes.forEach(({ scene }, i) => {
      const row = document.createElement("li");
      const jump = document.createElement("button");
      jump.className = "btn btn-theme";
      jump.textContent = scene.name;
      jump.onclick = () => {
        $("scenes").children[i].click();
        $("preview").scrollIntoView();
      };
      row.append(
        jump,
        " · " +
          (scene.override || scene.seconds || "Inherited") +
          " · " +
          scene.transition,
      );
      scene.layers.forEach(({ widget, opacity, fit }, j) => {
        const entry = document.createElement("div");
        entry.textContent = [
          widget.name,
          widget.kind,
          fit,
          opacity + "%",
          data.summaries[i][j],
        ]
          .filter(Boolean)
          .join(" · ");
        row.append(entry);
      });
      list.append(row);
    });
    $("save").focus();
  };
  for (const [id, action] of [
    ["save", "save"],
    ["deleteDraft", "delete"],
  ])
    $(id).onclick = async () => {
      if (
        action === "delete" &&
        !(await ask("Permanently delete this draft?", "Delete draft"))
      )
        return;
      if (!(await flush())) return;
      editor.disabled = true;
      try {
        go((await request(action, action === "save" ? { proof } : {})).url);
      } catch (e) {
        notify(e.message + " Check Presentations before retrying.");
        $("repair").hidden = false;
        $("retry").disabled = true;
      }
    };
  return {
    request,
    changed,
    flush,
    go,

    pending: () => dirty,
  };
}
