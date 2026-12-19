(() => {
  const rows = [...document.querySelectorAll(".label-row")];
  const id = new URLSearchParams(location.search).get("variant");
  const print = document.querySelector("[data-label-print]");
  const sheet = document.querySelector("[data-sheet]");
  const checked = row => row.querySelector("[type=checkbox]");
  function update() {
    const selected = rows.filter(r => checked(r).checked);
    const counts = selected.map(row => row.querySelector("[type=number]").valueAsNumber);
    const total = counts.reduce((sum,n)=>sum+n,0);
    const invalid = total>300 || counts.some(n=>!Number.isInteger(n)||n<1||n>100);
    print.disabled = invalid || !total;
    print.querySelector("span").textContent = invalid ? "—" : total;
    document.querySelector("[data-limit]").hidden = !invalid;
    sheet.replaceChildren();
    if (print.disabled) return;
    selected.forEach((row,i) => {
      const label = document.createElement("article");
      const title = document.createElement("div");
      title.textContent = row.querySelector("span").textContent;
      const price = row.querySelector("strong").cloneNode(true);
      const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
      JsBarcode(svg,row.dataset.code,{format:"CODE128",width:2,height:62,margin:22,marginTop:4,
        marginBottom:4,fontSize:18,displayValue:true});
      label.append(title,price,svg);
      for(let n=0;n<counts[i];n++) sheet.append(label.cloneNode(true));
    });
  }
  rows.forEach(row => {
    checked(row).checked = id === row.dataset.id;
    row.oninput = update;
  });
  document.querySelector("#label-search").oninput = event => {
    const q = event.target.value.trim().toLocaleLowerCase();
    rows.forEach(row => row.hidden = !row.textContent.toLocaleLowerCase().includes(q));
  };
  document.querySelector("[data-all]").onclick = () => {
    rows.filter(row=>!row.hidden).forEach(row=>checked(row).checked=true);update();
  };
  document.querySelector("[data-none]").onclick = () => {
    rows.forEach(row=>checked(row).checked=false);update();
  };
  print.onclick = () => window.print();
  update();
})();
