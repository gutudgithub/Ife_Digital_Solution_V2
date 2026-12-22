(() => {
  const showLabel = document.body.dataset.showPassword || "Show password";
  const hideLabel = document.body.dataset.hidePassword || "Hide password";

  document.querySelectorAll('input[type="password"]').forEach((input) => {
    if (!input.id) {
      return;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "link-button password-toggle";
    button.setAttribute("aria-controls", input.id);
    button.setAttribute("aria-pressed", "false");
    button.textContent = showLabel;
    button.addEventListener("click", () => {
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      button.setAttribute("aria-pressed", String(!showing));
      button.textContent = showing ? showLabel : hideLabel;
      input.focus();
    });
    input.insertAdjacentElement("afterend", button);
  });

  // Never leave a password readable when the form is sent.
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", () => {
      form.querySelectorAll(".password-toggle").forEach((button) => {
        const input = document.getElementById(button.getAttribute("aria-controls"));
        if (input) {
          input.type = "password";
        }
      });
    });
  });
})();
