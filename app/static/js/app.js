/* IconsTrail: small enhancements. Every page still works without this file. */
(() => {
  "use strict";

  // ---------- Course picker (multi-select filter) ----------
  document.querySelectorAll("[data-course-picker]").forEach((picker) => {
    const details = picker.querySelector("details");
    const summary = picker.querySelector("[data-picker-summary]");
    const boxes = [...picker.querySelectorAll('input[type="checkbox"]')];
    const allLabel = picker.dataset.allLabel;
    const search = picker.querySelector("[data-picker-search]");
    const tools = picker.querySelector("[data-picker-tools]");
    if (tools) tools.hidden = false;
    if (search) search.hidden = false;

    const update = () => {
      const ticked = boxes.filter((b) => b.checked);
      if (ticked.length === 0 || ticked.length === boxes.length) {
        summary.textContent = allLabel;
      } else if (ticked.length === 1) {
        summary.textContent = ticked[0].closest("label").textContent.trim();
      } else {
        summary.textContent = `${ticked.length} of ${boxes.length} selected`;
      }
    };
    boxes.forEach((b) => b.addEventListener("change", update));

    picker.querySelectorAll("[data-picker]").forEach((button) => {
      button.addEventListener("click", () => {
        const on = button.dataset.picker === "all";
        boxes.forEach((b) => {
          if (!b.closest("label").hidden) b.checked = on;
        });
        update();
      });
    });

    if (search) {
      search.addEventListener("input", () => {
        const term = search.value.trim().toLowerCase();
        boxes.forEach((b) => {
          const label = b.closest("label");
          label.hidden = term !== "" && !label.textContent.toLowerCase().includes(term);
        });
      });
    }

    // Close with Escape (focus returns to the button) or by clicking elsewhere
    details.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && details.open) {
        details.open = false;
        details.querySelector("summary").focus();
      }
    });
    document.addEventListener("click", (event) => {
      if (details.open && !picker.contains(event.target)) details.open = false;
    });
    update();
  });
})();
