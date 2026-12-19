(() => {
  const picker = document.querySelector("[data-sale-picker]");
  const basket = document.querySelector(".basket");
  const template = document.querySelector("#sale-line-empty-template");
  const count = document.querySelector("[name$='-TOTAL_FORMS']");
  if (!picker || !basket || !template || !count) return;

  const search = picker.querySelector("[data-sale-picker-search]");
  const cards = [...picker.querySelectorAll("[data-sale-picker-product]")];
  const choices = new Map([...picker.querySelectorAll("[data-sale-picker-variant]")]
    .map(button => [button.dataset.salePickerVariant, button]));
  const lines = () => [...basket.querySelectorAll("[data-sale-line]")];
  const field = (line, name) => line.querySelector('[name$="-' + name + '"]');
  const active = line => !field(line, "DELETE").checked && field(line, "variant").value;
  const format = cents => "ETB " + (cents / 100n).toLocaleString("en") +
    "." + String(cents % 100n).padStart(2, "0");
  // Store prices in cents and quantities in thousandths. Round each line half up.
  function scaled(value, digits) {
    if (!/^\d*\.?\d+$/.test(value)) return null;
    const [whole, fraction = ""] = value.split(".");
    if (fraction.length > digits) return null;
    return BigInt(whole + fraction.padEnd(digits, "0"));
  }
  const branch=document.querySelector("#id_branch");
  const readStock = page => new Map(JSON.parse(page.querySelector("#branch-stock").textContent).map(([b,v,q])=>[b+":"+v,q]));
  let stock=readStock(document);
  const help=picker.querySelector("[data-stock-help]");
  const reload=picker.querySelector("[data-reload-stock]");
  const status=picker.querySelector("[data-sale-picker-status]");
  reload.addEventListener("click",async()=>{
    reload.disabled=true;
    try {
      const response=await fetch(location.href,{cache:"no-store",mode:"same-origin"});
      if(!response.ok || response.redirected)throw Error();
      const page=new DOMParser().parseFromString(await response.text(),"text/html");
      stock=readStock(page);
      refreshStock();
      status.textContent=status.dataset.ready;
    }catch{status.textContent=status.dataset.failed}
    finally{reload.disabled=false}
  });
  const notice=basket.querySelector("[data-stock-alert]");
  function refreshStock(){
    for(const [id,b] of choices){
      let label=b.querySelector("[data-stock]");
      if(!label){label=document.createElement("small");label.dataset.stock="";b.append(label)}
      const q=stock.get(branch.value+":"+id)||"0";
      b.classList.toggle("unavailable",Boolean(branch.value) && !scaled(q,3));
      label.textContent=branch.value ? " · "+(b.classList.contains("unavailable") ? notice.dataset.none : notice.dataset.left+" "+(q.includes(".")?q.replace(/0+$/,"").replace(/\.$/,""):q)) : "";
    }
    update();
  }
  branch.addEventListener("change",refreshStock);
  function update() {
    const requested=new Map();
    picker.querySelector("[data-sale-picker-status]").textContent = "";
    let total = 0n;
    let valid = true;
    let items = 0;
    for (const line of lines()) {
      const id = active(line);
      const amount = field(line, "quantity");
      line.hidden = field(line, "DELETE").checked ||
        (!id && !amount.value && !line.querySelector(".errorlist"));
      if (!id) continue;
      items++;
      requested.set(id,(requested.get(id)||0n)+(scaled(amount.value,3)||0n));
      const price = scaled(choices.get(id)?.dataset.price || "", 2);
      const qty = scaled(amount.value, 3);
      const subtotal = price && qty ? (price * qty + 500n) / 1000n : null;
      line.querySelector(".subtotal").textContent = subtotal === null ? "—" : format(subtotal);
      if (subtotal === null) valid = false;
      else total += subtotal;
    }
    const text = valid ? format(total) : "—";
    basket.querySelector("[data-empty]").hidden = items > 0;
    basket.querySelector("output").textContent = text;
    picker.querySelector(".basket-link span").textContent = text;
    const problems=[];
    if(branch.value)for(const [id,qty] of requested){
      const q=stock.get(branch.value+":"+id)||"0";
      if(qty>scaled(q,3))problems.push((choices.get(id)?.dataset.salePickerLabel||"")+" · "+notice.dataset.left+" "+(q.includes(".")?q.replace(/0+$/,"").replace(/\.$/,""):q));
    }
    help.hidden=!problems.length && !(choices.size && [...choices.values()].every(b=>b.classList.contains("unavailable")));
    notice.hidden=!problems.length;
    notice.textContent=problems.join(" / ");
    for(const [id,b] of choices){
      const qty=requested.get(id)||0n;
      let count=b.querySelector("[data-selected]");
      if(!count){count=document.createElement("b");count.dataset.selected="";b.append(count)}
      count.textContent=qty ? " ✓ × "+(qty/1000n)+(qty%1000n?"."+String(qty%1000n).padStart(3,"0").replace(/0+$/,""):"") : "";
    }
    basket.querySelector("[type=submit]").disabled = !items || problems.length>0;
  }
  function step(amount, delta) {
    const qty = scaled(amount.value || "0", 3);
    if (qty === null || qty + delta <= 0n) return;
    const next = qty + delta;
    amount.value = String(next / 1000n) + (next % 1000n ?
      "." + String(next % 1000n).padStart(3, "0").replace(/0+$/, "") : "");
  }
  function prepare(line) {
    const amount = field(line, "quantity");
    const remove = field(line, "DELETE");
    remove.closest(".form-row").hidden = true;
    const controls = document.createElement("div");
    controls.className = "quantity-controls";
    amount.before(controls);
    function button(label, text, handler) {
      const action = document.createElement("button");
      action.type = "button";
      action.textContent = text;
      action.setAttribute("aria-label", label);
      action.addEventListener("click", () => { handler(); update(); });
      controls.append(action);
    }
    button(basket.dataset.minus, "−", () => step(amount, -1000n));
    controls.append(amount);
    button(basket.dataset.plus, "+", () => step(amount, 1000n));
    const subtotal = document.createElement("strong");
    subtotal.className = "subtotal";
    controls.append(subtotal);
    button(basket.dataset.remove, basket.dataset.remove, () => {
      remove.checked = true;
      line.querySelectorAll("select, input:not([type=hidden]):not([type=checkbox])")
        .forEach(input => input.disabled = true);
      search.focus({preventScroll: true});
    });
  }
  function addLine() {
    const line = template.content.firstElementChild.cloneNode(true);
    for (const element of line.querySelectorAll("[name], [id], [for]")) {
      for (const attr of ["name", "id", "for"]) {
        if (element.hasAttribute(attr)) {
          element.setAttribute(attr, element.getAttribute(attr).replaceAll("__prefix__", count.value));
        }
      }
    }
    template.before(line);
    count.value = String(Number(count.value) + 1);
    prepare(line);
    return line;
  }
  function choose(button) {
    const id = button.dataset.salePickerVariant;
    const existing = lines().find(line => active(line) === id);
    if(!existing && !choices.has(id))return;
    const line = existing || lines().find(line => line.hidden) || addLine();
    const amount = field(line, "quantity");
    if (existing) step(amount, 1000n);
    else {
      field(line, "DELETE").checked = false;
      amount.disabled = field(line, "variant").disabled = false;
      field(line, "variant").value = id;
      amount.value = "1";
    }
    update();
    picker.querySelector("[data-sale-picker-status]").textContent =
      button.dataset.salePickerLabel + " × " + amount.value + " · " + basket.querySelector("output").textContent;
  }
  lines().forEach(prepare);
  refreshStock();
  basket.addEventListener("input", update);
  picker.addEventListener("click", event => {
    const button = event.target.closest("[data-sale-picker-variant]");
    if (button && !button.disabled) choose(button);
  });
  search.addEventListener("keydown", event => {
    if (event.key === "Enter") event.preventDefault();
  });
  search.addEventListener("input", () => {
    const terms = search.value.trim().toLocaleLowerCase().split(/\s+/);
    for (const card of cards) {
      const variants = [...card.querySelectorAll("[data-sale-picker-variant]")];
      for (const button of variants) {
        const text = (card.dataset.search + " " + button.dataset.salePickerLabel + " " + button.textContent).toLocaleLowerCase();
        button.hidden = !terms.every(term => text.includes(term));
      }
      card.hidden = variants.every(button => button.hidden);
    }
    picker.querySelector("[data-no-results]").hidden = !cards.length || cards.some(card => !card.hidden);
  });
  basket.querySelector(".basket-total").hidden = false;
  picker.hidden = false;
  update();
})();
