for (const cancel of document.querySelectorAll("details button[type=button]")) {
  const panel = cancel.closest("details");
  cancel.addEventListener("click", () => {
    const name = panel.querySelector("input[name=name]");
    if (name) {
      name.value = name.dataset.original ?? name.defaultValue;
      name.removeAttribute("aria-invalid");
      name.removeAttribute("aria-describedby");
      panel.querySelector("#rename-error")?.remove();
    }
    panel.open = false;
    panel.querySelector("summary").focus();
  });
  panel.classList.add("enhanced");
  cancel.hidden = false;
}

for (const form of document.querySelectorAll("main form")) {
  form.addEventListener("submit", event => {
    if (form.ariaBusy === "true") event.preventDefault();
    form.ariaBusy = "true";
  });
}

function reveal(message, target = message) {
  target.focus({preventScroll: true});
  message.scrollIntoView({block: "center", behavior: "instant"});
}

// History traversal restores scroll after pageshow, including on a fresh GET.
window.addEventListener("pageshow", () => {
  for (const form of document.querySelectorAll("main form")) form.ariaBusy = "false";
  const url = new URL(location.href);
  if (url.searchParams.has("receipt")) {
    url.searchParams.delete("receipt");
    if (url.hash === "#deleted") url.hash = "";
    history.replaceState(null, "", url);
  }
  requestAnimationFrame(() => {
    const feedback = document.querySelector("#recovery:not([hidden]), [data-outcome]");
    if (feedback) return reveal(feedback);
    const deleted = document.getElementById("deleted");
    if (!deleted) return;
    const target = document.querySelector('[aria-describedby="deleted"]');
    reveal(deleted, target);
  });
});

// Keep a lost deletion reply in the manager instead of a browser POST error.
for (const button of document.querySelectorAll("button[value=delete]")) {
  const form = button.form;
  form.addEventListener("submit", async event => {
    if (event.submitter !== button || event.defaultPrevented) return;
    event.preventDefault();
    document.getElementById("deleted")?.remove();
    document.querySelector('[aria-describedby="deleted"]')?.removeAttribute("aria-describedby");
    const recovery = document.getElementById("recovery");
    const progress = button.parentElement.querySelector("[role=status]");
    progress.textContent = "Deleting draft…";
    const body = new FormData(form, button);
    const destination = form.getAttribute("action");
    const draft = form.querySelector("a[id^=draft-]");
    const controller = new AbortController();
    window.addEventListener("pagehide", () => controller.abort(), {once: true});
    try {
      const response = await fetch(destination, {
        method: "POST", body, headers: {Accept: "application/json"},
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
      });
      const result = await response.json();
      if (controller.signal.aborted) return;
      if (response.ok && result.url) return location.replace(result.url);
      if (!result.error) throw new Error("Unconfirmed deletion");
      recovery.textContent = result.error + " Check the latest drafts before trying again.";
      form.ariaBusy = "false";
    } catch {
      if (controller.signal.aborted) return;
      progress.textContent = "Checking draft deletion…";
      body.set("action", "status");
      let detail = "Couldn’t check the draft.";
      try {
        const check = await fetch(draft.href, {
          method: "POST", body,
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
        });
        const state = await check.json();
        if (state.revision === body.get("revision")) detail = "The draft still matched at last check.";
        else if (state.unavailable) detail = "This draft is no longer available.";
        else if (state.conflict) detail = state.error;
      } catch {
        // The check itself may be unavailable.
      }
      if (controller.signal.aborted) return;
      recovery.textContent = "Couldn’t confirm deletion. " + detail +
        " Check Drafts and saved presentations before trying again.";
      const link = document.createElement("a");
      link.href = destination;
      link.textContent = " Check Presentations";
      recovery.append(link);
      button.disabled = true;
      form.ariaBusy = "false";
    }
    progress.textContent = "";
    recovery.hidden = false;
    reveal(recovery);
  });
}
