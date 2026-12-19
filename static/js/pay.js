(() => {
  const form = document.querySelector(".pay-form");
  if (!form) return;
  const get = selector => form.querySelector(selector);
  const cash = get("#id_cash_received");
  const ref = get("#id_telebirr_reference");
  const submit = get(".pay-submit");
  const chips = get(".pay-chips");
  const methods = form.querySelectorAll("[name=payment_method]");
  const bar = document.querySelector(".pay-switch");
  const scan = bar.querySelector('[data-mode="scan"]');
  const qr = get('[name=payment_method][value="static_qr"]');
  const cashOption = get('[value="cash"][name=payment_method]');
  let manual = get('[name=payment_method]:checked:not([value=cash])') || get('[value="static_qr"]');
  if(scan){
    qr.closest("label").hidden=true;
    if(manual===qr)manual=get('[name=payment_method][value="telebirr"]');
  }
  let saving = false;
  function cents(value) {
    const match = /^(\d{1,16})(?:[.,](\d{1,2}))?$/.exec(value.trim());
    return match ? BigInt(match[1])*100n + BigInt((match[2] || "").padEnd(2,"0")) : null;
  }
  const due = cents(form.dataset.due);
  if (due === null) return;
  const decimal = n => String(n/100n) + "." + String(n%100n).padStart(2,"0");
  const money = n => "ETB " + (n / 100n).toLocaleString("en-US") + "." + decimal(n).slice(-2);
  function update() {
    const method = get("[name=payment_method]:checked")?.value;
    form.querySelectorAll("[data-panel]").forEach(panel => {
      panel.hidden = !panel.dataset.panel.split(" ").includes(method);
      panel.querySelectorAll("input").forEach(input => {
        input.disabled = panel.hidden;
        input.required = !panel.hidden && input !== split;
      });
    });
    const portion = split?.value ? cents(split.value) : 0n;
    const ok = portion !== null && portion < due && (!split || split.validity.valid);
    get("[data-remaining]").textContent = ok ? money(due-portion) : "—";
    const full=get("[data-full-only]");
    if(full) full.hidden=portion!==0n;
    let valid = Boolean(method && method !== "cash" && checked.checked && ref.value.trim() && ok);
    if (method === "cash" && cash) {
      const amount = cents(cash.value);
      const short = amount !== null && amount < due;
      const invalid = cash.value.trim() && amount === null;
      const output = get(".pay-change");
      output.classList.toggle("short",Boolean(invalid || short));
      output.querySelector("span").textContent = invalid ? form.dataset.invalid :
        short ? form.dataset.short : form.dataset.change;
      output.querySelector("b").textContent = amount === null ? "—" :
        money(short ? due - amount : amount - due);
      valid = amount !== null && !short;
      chips.querySelectorAll("button").forEach(b => {
        b.setAttribute("aria-pressed",String(amount !== null && b.value === decimal(amount)));
      });
    }
    submit.disabled = saving || form.hidden || !valid;
  }
  if (cash) {
    get("[data-exact]").value = decimal(due);
    const seen = new Set();
    for (const step of [5000n,10000n,20000n,50000n,100000n,500000n]) {
      const next = (due/step + 1n)*step;
      if (seen.has(next) || next >= 10n**18n) continue;
      seen.add(next);
      const b = document.createElement("button");
      b.type = "button";
      b.value = decimal(next);
      b.textContent = (next/100n).toLocaleString("en-US");
      chips.append(b);
      if (seen.size === 3) break;
    }
    chips.hidden = false;
    chips.addEventListener("click", event => {
      const b = event.target.closest("button");
      if (b) { cash.value = b.value; update(); }
    });
    cash.addEventListener("input",update);
  }
  ref.addEventListener("input",()=>{get("#id_payment_checked").checked=false;update();});
  ref.autocomplete = "off";
  const split=get("#id_split_cash");
  split?.addEventListener("input",()=>{checked.checked=false;update();});
  const checked = get("#id_payment_checked");
  checked.addEventListener("change",update);
  function choose(mode, reset = true) {
    if (saving) return;
    if (reset) { if(split) split.value=""; checked.checked = false; ref.value = ""; }
    if(mode==="scan")qr.checked=true;
    get("fieldset").hidden = mode !== "manual";
    if (mode === "manual") manual.checked = true;
    else if (mode === "cash") cashOption.checked = true;
    bar.querySelectorAll("button").forEach(button => {
      button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    });
    update();
  }
  methods.forEach(option => option.addEventListener("change", () => {
    if (option !== cashOption) manual = option;
    choose(option === cashOption ? "cash" : "manual");
  }));
  bar.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button && button.getAttribute("aria-pressed") !== "true") choose(button.dataset.mode);
  });
  cashOption.closest("label").hidden = true;
  bar.hidden = false;
  choose(scan && qr.checked ? "scan" : cashOption.checked ? "cash" : "manual", false);
  form.addEventListener("submit",event => {
    update();
    if (submit.disabled) {event.preventDefault();return;}
    if (cash && !cash.disabled) cash.value = decimal(cents(cash.value));
    saving = true;
    submit.disabled = true;
  });
  window.addEventListener("pageshow",()=>{saving=false;update();});
  update();
})();
