const choice = document.getElementById("active_sequence_id");
const proposed = document.getElementById("proposed");

function describe() {
  proposed.textContent = "Proposed selection · " + (choice.selectedOptions[0]?.text ?? "Unavailable");
  proposed.hidden = false;
}

choice.addEventListener("change", describe);
window.addEventListener("pageshow", describe);
describe();
