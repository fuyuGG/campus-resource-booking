for (const type of document.querySelectorAll("[data-capacity-source]")) {
  const capacity = type.form.elements.booking_capacity;
  const setDefault = () => { capacity.value = type.selectedOptions[0].dataset.capacity; };
  const setLimit = () => { capacity.max = type.selectedOptions[0].dataset.limit; };
  setLimit();
  type.addEventListener("change", setLimit);
  if (!capacity.value) setDefault();
  type.addEventListener("change", setDefault);
}

for (const scope of document.querySelectorAll("[data-booking-scope]")) {
  const all = scope.querySelector('[value="ALL"]');
  const departments = scope.querySelectorAll('input:not([value="ALL"])');
  scope.addEventListener("change", event => {
    if (event.target === all && all.checked) {
      for (const department of departments) department.checked = false;
    } else if (event.target !== all && event.target.checked) {
      all.checked = false;
    }
  });
}

// Apply navigation filters only. Editing a booking, resource or schedule always requires a save.
for (const form of document.querySelectorAll("form.filters")) {
  if (form.method.toLowerCase() !== "get") continue;
  form.addEventListener("change", event => {
    if (!event.target.matches('select, input[type="date"]')) return;
    const pairs = [["start", "end"], ["week_start", "week_end"]];
    for (const [start, end] of pairs) {
      const first = form.elements[start], last = form.elements[end];
      if (first?.value && last?.value && first.value > last.value) {
        if (event.target === first) last.value = first.value;
        else if (event.target === last) first.value = last.value;
      }
    }
    if (form.reportValidity()) form.requestSubmit();
  });
}

for (const dialog of document.querySelectorAll("dialog[data-auto-open]")) {
  dialog.removeAttribute("open");
  dialog.showModal();
  const feedback = document.querySelector("main > .notice");
  if (feedback) dialog.prepend(feedback);
  dialog.querySelectorAll("[data-dismiss]").forEach(link => link.addEventListener("click", event => {
    event.preventDefault();
    dialog.close();
  }));
  dialog.addEventListener("close", () => {
    history.replaceState(null, "", location.pathname);
    document.getElementById(dialog.dataset.trigger)?.focus();
  }, {once:true});
}

// Position confirmation next to the action while keeping it within the viewport.
document.querySelectorAll("[popovertarget]").forEach(button => {
  const panel = document.getElementById(button.getAttribute("popovertarget"));
  if (!panel || button.getAttribute("popovertargetaction") === "hide") return;
  button.addEventListener("click", () => {
    const box = button.getBoundingClientRect();
    const width = Math.min(335, innerWidth - 24);
    panel.style.width = width + "px";
    panel.style.left = Math.max(12, Math.min(box.right - width, innerWidth - width - 12)) + "px";
    panel.style.top = Math.max(12, Math.min(box.bottom + 5, innerHeight - 210)) + "px";
  });
});

for (const trigger of document.querySelectorAll("[data-open]")) {
  const dialog = document.getElementById(trigger.dataset.open);
  trigger.addEventListener("click", () => dialog.showModal());
  dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
}

for (const toast of document.querySelectorAll(".error-toast")) {
  const dismiss = () => toast.remove();
  toast.querySelector("button").addEventListener("click", dismiss);
  const timer = window.setTimeout(dismiss, 12000);
  for (const event of ["pointerenter", "focusin"]) {
    toast.addEventListener(event, () => window.clearTimeout(timer), {once:true});
  }
}
