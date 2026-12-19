(() => {
  const box = document.querySelector(".scanner");
  if (!box) return;
  const get = name => box.querySelector("[data-" + name + "]");
  const video = box.querySelector("video");
  const variants = [...document.querySelectorAll("[data-sale-picker-variant]")];
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d", {willReadFrequently:true});
  let decoder, stream, timer, generation = 0, choice;
  function load() {
    if (!decoder) decoder = new Promise((resolve,reject) => {
      const script = document.createElement("script");
      script.src = box.dataset.reader;
      script.onload = () => resolve(window.ifeDecode);
      script.onerror = () => { decoder = null; reject(new Error("decoder")); };
      document.head.append(script);
    });
    return decoder;
  }
  function stop() {
    generation++;
    clearTimeout(timer);
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    get("preview").hidden = true;
    get("camera").disabled = false;
  }
  function clear() {
    stop();
    choice = null;
    get("match").hidden = true;
    get("note").textContent = "";
  }
  function match(code) {
    clear();
    code = code.trim();
    get("entry").value = code;
    const matches = variants.filter(b => b.dataset.code === code || b.dataset.sku === code);
    if (!code || matches.length !== 1) {
      get("note").textContent = matches.length > 1 ? box.dataset.ambiguous : box.dataset.missing;
      return;
    }
    choice = matches[0];
    get("match").querySelector("strong").textContent =
      choice.dataset.salePickerLabel + " · ETB " + choice.dataset.price;
    get("match").hidden = false;
  }
  function decode(source, width, height) {
    const ratio = Math.min(1,1800 / Math.max(width,height));
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx.drawImage(source,0,0,canvas.width,canvas.height);
    try {return window.ifeDecode(canvas);} catch {return "";}
  }
  get("camera").onclick = async () => {
    clear();
    const ticket = generation;
    get("camera").disabled = true;
    get("preview").hidden = false;
    try {
      await load();
      if (ticket !== generation) return;
      const live = await navigator.mediaDevices.getUserMedia({
        video:{facingMode:{ideal:"environment"},width:{ideal:1280}},audio:false
      });
      if (ticket !== generation) {live.getTracks().forEach(t=>t.stop());return;}
      stream = live;
      video.srcObject = live;
      await video.play();
      const until = Date.now()+45000;
      function frame() {
        if (ticket !== generation) return;
        if (Date.now() > until) {
          stop();
          get("note").textContent = box.dataset.unreadable;
          return;
        }
        const text = video.readyState >= 2 && decode(video,video.videoWidth,video.videoHeight);
        if (text) match(text);
        else timer = setTimeout(frame,280);
      }
      frame();
    } catch {
      if (ticket === generation) { stop(); get("note").textContent = box.dataset.failed; }
    }
  };
  get("stop").onclick = stop;
  get("photo").onclick = () => { clear();get("file").click(); };
  get("file").onchange = async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    clear();
    const ticket = generation;
    let image;
    try {
      if (file.size > 16000000) throw new Error("file size");
      await load();
      image = await createImageBitmap(file);
      if (ticket !== generation) return;
      const result = decode(image,image.width,image.height);
      if (result) match(result);
      else get("note").textContent = box.dataset.unreadable;
    } catch {
      if (ticket === generation) get("note").textContent = box.dataset.unreadable;
    } finally { image?.close(); }
  };
  get("entry").oninput = clear;
  get("entry").onkeydown = e => {
    if (e.key === "Enter") { e.preventDefault(); match(e.target.value); }
  };
  get("lookup").onclick = () => match(get("entry").value);
  get("confirm").onclick = () => {
    if (!choice) return;
    const label = choice.dataset.salePickerLabel;
    choice.click();
    clear();
    get("entry").value = "";
    get("note").textContent = label + " · " + document.querySelector(".basket output").textContent;
  };
  window.addEventListener("pagehide",stop);
  document.addEventListener("visibilitychange",()=>{ if(document.hidden) stop(); });
})();
