// WitUS Guardrail Lab: live marks on the Run form. The server draws the same marks when the page loads, so
// the form works without this file. It only keeps the marks in step as you change the form:
// which preset value each knob uses, which knobs now differ (custom settings), and the scenario's own seed.
(function () {
  "use strict";
  var form = document.querySelector("form[data-run-form]");
  if (!form) return;
  var titles = JSON.parse(form.getAttribute("data-titles"));

  function knobCount(n) {
    return n + (n === 1 ? " knob" : " knobs");
  }

  function update() {
    var checked = form.querySelector('input[name="preset"]:checked');
    if (!checked) return;
    var preset = checked.value;
    var changes = [];
    form.querySelectorAll("[data-knob]").forEach(function (field) {
      var select = field.querySelector("select");
      var presetValue = select.getAttribute("data-" + preset);
      select.options[0].textContent = "Use the preset: " + presetValue;
      field.querySelectorAll("[data-preset]").forEach(function (chip) {
        var mine = chip.getAttribute("data-preset") === preset;
        chip.classList.toggle("current", mine);
        chip.querySelector(".mark").hidden = !mine;
      });
      var picked = select.value;
      var changed = picked !== "" && picked !== presetValue;
      field.classList.toggle("changed", changed);
      var note = field.querySelector(".changed-note");
      note.hidden = !changed;
      note.textContent = changed
        ? "Custom: you picked " + picked + ". " + titles[preset] + " uses " + presetValue + "."
        : "";
      if (changed) {
        changes.push(field.getAttribute("data-title") + " " + picked + " (the preset uses " + presetValue + ")");
      }
    });
    var status = document.getElementById("settings-status");
    status.classList.toggle("custom", changes.length > 0);
    status.textContent = changes.length
      ? "Your settings: Custom. They start from " + titles[preset] + " and change " +
        knobCount(changes.length) + ": " + changes.join(", ") + "."
      : "Your settings: " + titles[preset] + ", exactly as the preset sets them.";

    var target = form.querySelector("#target");
    var option = target && target.options[target.selectedIndex];
    var seed = option && option.getAttribute("data-seed");
    if (seed) {
      form.querySelector("[data-seed-default]").textContent = seed;
      form.querySelector("#seed").placeholder = seed;
    }
  }

  form.addEventListener("change", update);
  update();
})();
