/* Cascading PLKB uses existing offices only; stale fetches cannot repopulate a changed Kanwil. */
(() => {
  "use strict";
  const form = document.getElementById("form-plkb-baru");
  if (!form) return;
  const wilayah = form.elements.wilayah;
  const kantor = form.elements.kantor;
  const status = document.getElementById("status-kantor-plkb");
  const submit = document.getElementById("buat-plkb");
  const fallback = document.getElementById("muat-kantor-plkb");
  let active;
  fallback.hidden = true;
  wilayah.addEventListener("change", async () => {
    if (active) active.abort();
    const controller = new AbortController();
    active = controller;
    kantor.replaceChildren(new Option("-- Pilih kantor cabang --", ""));
    kantor.disabled = true;
    submit.disabled = true;
    status.textContent = "";
    if (!wilayah.value) {
      submit.disabled = false;
      return;
    }
    status.textContent = "Memuat Kantor Cabang…";
    try {
      const url = new URL(form.dataset.kantorUrl, window.location.origin);
      url.searchParams.set("wilayah", wilayah.value);
      const response = await fetch(url, { signal: controller.signal, credentials: "same-origin" });
      if (!response.ok) throw new Error("office request failed");
      const body = await response.json();
      if (active !== controller) return;
      for (const office of body.results) kantor.add(new Option(office.nama, office.id));
      kantor.disabled = false;
      submit.disabled = false;
      status.textContent = body.results.length ? "Pilih Kantor Cabang." : "Belum ada Kantor Cabang pada wilayah ini.";
      fallback.hidden = true;
    } catch (error) {
      if (active !== controller || error.name === "AbortError") return;
      status.textContent = "Kantor Cabang gagal dimuat. Gunakan tombol Tampilkan Kantor Cabang untuk mencoba lagi.";
      fallback.hidden = false;
    }
  });
})();
