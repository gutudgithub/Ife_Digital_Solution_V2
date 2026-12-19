(() => {
  const root = document.querySelector(".insights");
  const find = selector => root.querySelector(selector);
  const form = find(".filter-form");
  const periods = find(".periods");
  periods.hidden = false;
  for (const button of periods.children) {
    const end = periods.dataset.today;
    const start = new Date(end + "T00:00:00Z");
    start.setUTCDate(start.getUTCDate() - Number(button.dataset.days) + 1);
    const date = start.toISOString().slice(0, 10);
    button.setAttribute("aria-pressed", form.elements.namedItem("start_date").value === date && form.elements.namedItem("end_date").value === end);
    button.onclick = () => {
      form.elements.namedItem("start_date").value = date;
      form.elements.namedItem("end_date").value = end;
      form.bucket.value = button.dataset.days === "365" ? "monthly" :
        button.dataset.days === "90" ? "weekly" : "daily";
      form.requestSubmit();
    };
  }

  const points = [...root.querySelectorAll(".exact tr[data-period]")].map(row => {
    const values = key => row.dataset[key].split(",").map(s => s === "" ? null : Number(s));
    return { label: row.dataset.period, amounts: values("amounts"), rates: values("rates"),
      cells: [...row.cells].slice(1).map(cell => cell.textContent.trim()) };
  });
  if (!points.length) return;
  const plot = find(".plot");
  const svg = find(".plot svg");
  const modes = [...find(".mode").children];
  const buttons = [...find(".series").children];
  const [prev, date, next] = find(".stepper").children;
  const colors = ["#007963", "#5356bf", "#c05c16"];
  const last = points.length - 1;
  let index = last;
  let mode = "amounts";
  let left, right, top, bottom, x, y;
  const selected = button => button.getAttribute("aria-pressed") === "true";
  const visible = () => buttons.filter(b => !b.hidden && selected(b));
  function element(parent, tag, attrs, text) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    if (text !== undefined) el.textContent = text;
    parent.append(el);
    return el;
  }
  function inspect(n) {
    index = Math.max(0, Math.min(last, n));
    const point = points[index];
    date.textContent = point.label;
    prev.disabled = index === 0;
    next.disabled = index === last;
    const labels = [point.label];
    svg.querySelector("g")?.remove();
    const cursor = element(svg, "g", {});
    const cx = x(index);
    element(cursor, "line", {x1:cx,x2:cx,y1:top,y2:bottom,stroke:"#6d8984","stroke-dasharray":"4 3"});
    buttons.forEach((button, i) => {
      if (button.hidden) return;
      const active = selected(button);
      button.disabled = active && visible().length === 1;
      const value = point.cells[i];
      button.querySelector("b").textContent = active ? value : "—";
      if (!active) return;
      labels.push(button.dataset[mode] + " " + value);
      const amount = point[mode][i % 3];
      if (amount !== null) element(cursor, "circle", {cx,cy:y(amount),r:6-i%3*1.5,
        fill:colors[i%3],stroke:"white","stroke-width":1.25});
    });
    plot.setAttribute("aria-valuenow", index + 1);
    plot.setAttribute("aria-valuetext", labels.join(", "));
  }
  function render() {
    const width = plot.clientWidth;
    if (!width) return;
    const height = plot.clientHeight;
    svg.replaceChildren();
    svg.setAttribute("viewBox", [0,0,width,height].join(" "));
    modes.forEach(b => b.setAttribute("aria-pressed", b.dataset.mode === mode));
    buttons.forEach(b => { b.hidden = !b.dataset[mode]; });
    const series = visible().map(button => {
      const id = buttons.indexOf(button) % 3;
      return {color:colors[id], values:points.map(p => p[mode][id])};
    });
    const nums = series.flatMap(s => s.values).filter(n => n !== null);
    const flat = nums.length && nums.every(n => n === 0);
    find("[data-flat]").hidden = !flat;
    find("[data-missing]").hidden = nums.length > 0;
    const min = Math.min(0, ...nums);
    const max = Math.max(0, ...nums);
    const scale = max - min || 1;
    const step = 10 ** Math.floor(Math.log10(scale / 4));
    const unit = [1,2,2.5,5,10].find(n => n * step * 4 >= scale) * step;
    const low = Math.floor(min/unit);
    const high = Math.ceil((max || (min ? 0 : 1))/unit);
    const format = new Intl.NumberFormat("en", {notation:"compact",maximumSignificantDigits:4});
    const tick = n => format.format(n) + (mode === "rates" ? "%" : "");
    left = flat || !nums.length ? 30 : Math.max(44, 16+7*Math.max(tick(high*unit).length,tick(low*unit).length));
    right = width - 40;
    left = Math.max(left,40);
    top = 15;
    bottom = height - 33;
    x = i => left + (right-left)*(last ? i/last : .5);
    y = n => bottom - (bottom-top)*(n/unit-low)/(high-low);
    if (nums.length) for (let j=low; j<=high; j++) {
      if (flat && j !== 0) continue;
      const cy = y(j*unit);
      element(svg,"line",{x1:left,x2:right,y1:cy,y2:cy,stroke:j ? "#e4ecea" : "#acbfbb"});
      element(svg,"text",{x:left-9,y:cy+4,"text-anchor":"end"},tick(j*unit));
    }
    // Keep ticks aligned with real buckets, using a single interval.
    const slots = Math.max(1,Math.floor((right-left)/90));
    const stride = Math.max(1,slots < 3 && last > slots ? last : Math.ceil(last/slots));
    for (let i=last%stride;i<=last;i+=stride) {
      const day = points[i].label.slice(0,10);
      const label = new Date(day+"T00:00:00Z").toLocaleDateString(document.documentElement.lang,
        {timeZone:"UTC",day:"numeric",month:"short"});
      element(svg,"text",{x:x(i),y:height-8,"text-anchor":"middle"},label);
    }
    series.forEach(({color,values},s) => {
      let path="";
      values.forEach((v,i) => {
        if (v === null) return;
        const cx=x(i), cy=y(v);
        path += (i && values[i-1] !== null ? "L" : "M")+cx+" "+cy;
        if (last<32 || (values[i-1]==null && values[i+1]==null)) {
          element(svg,"circle",{cx,cy,r:flat ? 2.8 : 3,fill:color,stroke:"white"});
        }
      });
      if (path) element(svg,"path",{d:path,stroke:color,fill:"none","stroke-width":2.5,
        "stroke-linejoin":"round","stroke-dasharray": ["none","7 4","2 4"][s]});
    });
    inspect(index);
  }
  plot.setAttribute("aria-valuemax",points.length);
  const locate = event => inspect(Math.round(last*(event.clientX-plot.getBoundingClientRect().left-left)/(right-left)));
  plot.onpointermove = e => { if (e.pointerType === "mouse") locate(e); };
  plot.onclick = locate;
  plot.onkeydown = event => {
    const dest = {ArrowLeft:index-1,ArrowRight:index+1,ArrowDown:index-1,ArrowUp:index+1,Home:0,End:last};
    if (Object.hasOwn(dest,event.key)) {event.preventDefault(); inspect(dest[event.key]);}
  };
  prev.onclick = () => inspect(index-1);
  next.onclick = () => inspect(index+1);
  modes.forEach(b => b.onclick = () => {mode=b.dataset.mode;render();});
  buttons.forEach(b => b.onclick = () => {b.setAttribute("aria-pressed",!selected(b));render();});
  find("[data-reset]").onclick = () => {
    buttons.forEach(b=>b.setAttribute("aria-pressed","true"));
    index=last; mode="amounts";render();
  };
  find(".explore").hidden=false;
  render();
  new ResizeObserver(render).observe(plot);
  find("[data-static-graphs]").hidden=true;
  find(".exact").open=false;
})();
