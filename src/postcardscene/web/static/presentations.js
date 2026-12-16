for (const cancel of document.querySelectorAll("details button[type=button]")) {
  cancel.addEventListener("click", () => {
    cancel.form.reset();
    const panel = cancel.closest("details");
    panel.open = false;
    panel.querySelector("summary").focus();
  });
}

for (const form of document.querySelectorAll("main form")) {
  form.addEventListener("submit", event => {
    if (form.ariaBusy === "true") event.preventDefault();
    form.ariaBusy = "true";
  });
}
