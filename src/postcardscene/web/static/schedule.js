const weekly = document.getElementById("weekly").closest("form");
let dirty = weekly.hasAttribute("data-draft");
weekly.addEventListener("input", () => { dirty = true; });
for (const row of weekly.querySelectorAll("fieldset")) {
    const day = row.querySelector("select");
    const start = row.querySelector("[name$='-start']");
    const end = row.querySelector("[name$='-end']");
    function describe() {
        const overnight = start.value && end.value && (end.value === "00:00" || end.value < start.value);
        row.querySelector("[data-end-day]").textContent = overnight
            ? "Ends " + day.options[(day.selectedIndex + 1) % 7].text : "";
    }
    row.addEventListener("input", describe);
    describe();
}
for (const confirmation of document.querySelectorAll("[data-sleep-confirmation]")) {
    const form = confirmation.closest("form");
    form.addEventListener("input", () => confirmation.remove(), {once: true});
    confirmation.querySelector("[data-cancel-sleep]").addEventListener("click", () => {
        confirmation.remove();
        const action = form === weekly ? '[value="save"]' : 'button[type="submit"]';
        form.querySelector(action).focus();
    });
}
for (const form of document.getElementById("override").parentElement.querySelectorAll("form")) {
    form.addEventListener("submit", event => {
        if (!dirty) return;
        event.preventDefault();
        const dialog = document.getElementById("discard-week");
        dialog.addEventListener("close", () => {
            if (dialog.returnValue !== "discard") return;
            dirty = false;
            form.requestSubmit(event.submitter);
        }, {once: true});
        dialog.returnValue = "";
        dialog.showModal();
    });
}
