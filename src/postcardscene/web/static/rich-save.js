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
    while (dirty && !failed) {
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
  return {
    request,
    changed,
    flush,
    go,
    version: () => version,
    pending: () => dirty,
  };
}
