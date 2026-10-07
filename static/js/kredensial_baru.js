/*
 * Halaman "Buat Kredensial Baru":
 * - memuat daftar faskes sesuai wilayah terpilih,
 * - pencarian faskes berdasarkan nama/kode,
 * - menampilkan kode faskes (readonly) dari faskes terpilih.
 * Server tetap memvalidasi faskes terhadap wilayah; kode faskes tidak dikirim.
 */
(function () {
  "use strict";

  const form = document.getElementById("form-kredensial-baru");
  if (!form) return;

  const wilayahSelect = form.querySelector("select[name=wilayah]");
  const faskesSelect = form.querySelector("select[name=faskes]");
  const cariInput = document.getElementById("cari-faskes");
  const kodeInput = document.getElementById("kode-faskes");
  const info = document.getElementById("info-faskes");
  const apiUrl = form.dataset.faskesUrl;

  // Daftar lengkap faskes untuk wilayah aktif: [{id, label, kode}]. Label = nama faskes,
  // ditambah kode bila nama yang sama dipakai lebih dari satu faskes.
  let daftarFaskes = Array.from(faskesSelect.options)
    .filter((opt) => opt.value)
    .map((opt) => ({ id: opt.value, label: opt.textContent.trim(), kode: opt.dataset.kode || "" }));
  // Disimpan terpisah agar pilihan kembali muncul setelah pencarian dikosongkan.
  let idTerpilih = faskesSelect.value;
  let permintaanTerakhir = 0;

  function perbaruiKode() {
    const opt = faskesSelect.selectedOptions[0];
    kodeInput.value = opt && opt.value ? opt.dataset.kode || "" : "";
  }

  function render() {
    const kata = cariInput.value.trim().toLowerCase();
    const cocok = kata
      ? daftarFaskes.filter(
          (f) => f.label.toLowerCase().includes(kata) || f.kode.toLowerCase().includes(kata)
        )
      : daftarFaskes;

    faskesSelect.replaceChildren(new Option(daftarFaskes.length ? "-- Pilih faskes --" : "-- Tidak ada faskes --", ""));
    for (const f of cocok) {
      const opt = new Option(f.label, f.id, false, f.id === idTerpilih);
      opt.dataset.kode = f.kode;
      faskesSelect.add(opt);
    }

    const adaWilayah = Boolean(wilayahSelect.value);
    faskesSelect.disabled = !adaWilayah;
    cariInput.disabled = !adaWilayah || daftarFaskes.length === 0;
    if (!adaWilayah) {
      info.textContent = "Pilih wilayah terlebih dahulu.";
    } else if (kata) {
      info.textContent = `${cocok.length} dari ${daftarFaskes.length} faskes cocok dengan pencarian.`;
    } else {
      info.textContent = `${daftarFaskes.length} faskes di wilayah ini.`;
    }
    perbaruiKode();
  }

  async function muatFaskes() {
    const wilayahId = wilayahSelect.value;
    const nomor = ++permintaanTerakhir;
    daftarFaskes = [];
    idTerpilih = "";
    cariInput.value = "";
    render();
    if (!wilayahId) return;

    info.textContent = "Memuat daftar faskes...";
    try {
      const resp = await fetch(`${apiUrl}?wilayah=${encodeURIComponent(wilayahId)}`, {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (nomor !== permintaanTerakhir) return; // sudah ada pilihan wilayah yang lebih baru
      daftarFaskes = data.results.map((f) => ({ id: String(f.id), label: f.label, kode: f.kode }));
      render();
    } catch (err) {
      if (nomor !== permintaanTerakhir) return;
      info.textContent = "Gagal memuat daftar faskes. Muat ulang halaman atau login kembali.";
    }
  }

  wilayahSelect.addEventListener("change", muatFaskes);
  faskesSelect.addEventListener("change", () => {
    idTerpilih = faskesSelect.value;
    perbaruiKode();
  });
  cariInput.addEventListener("input", render);

  render();
})();
