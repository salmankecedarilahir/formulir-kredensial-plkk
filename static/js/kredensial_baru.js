/*
 * Halaman "Buat Kredensial Baru": dropdown berjenjang
 *   Wilayah -> Kantor Cabang -> Nama Faskes -> Kode Faskes (otomatis).
 *
 * - Kantor Cabang dimuat setelah Wilayah dipilih; Faskes dimuat setelah Kantor Cabang dipilih.
 * - Mengganti tingkat atas mereset semua tingkat di bawahnya (pilihan lama tidak bisa tertinggal).
 * - Pencarian faskes berdasarkan nama/kode hanya menyaring faskes pada kantor cabang terpilih.
 * - Kode faskes readonly, terisi dari faskes terpilih.
 * - Bila klasifikasi jenis faskes aktif (elemen #jenis-faskes ada): jenis faskes terpilih ditampilkan, beserta tautan
 *   klasifikasi HANYA bila server menyertakannya (petugas berwenang). Tampilan saja; izin selalu diperiksa server.
 * Server tetap memvalidasi seluruh rantai (wilayah, kantor, faskes, kode); halaman ini hanya kemudahan.
 */
(function () {
  "use strict";

  const form = document.getElementById("form-kredensial-baru");
  if (!form) return;

  const wilayahSelect = form.querySelector("select[name=wilayah]");
  const kantorSelect = form.querySelector("select[name=kantor]");
  const faskesSelect = form.querySelector("select[name=faskes]");
  const cariInput = document.getElementById("cari-faskes");
  const kodeInput = document.getElementById("kode-faskes");
  const infoKantor = document.getElementById("info-kantor");
  const infoFaskes = document.getElementById("info-faskes");
  const infoJenis = document.getElementById("jenis-faskes");
  const urlKantor = form.dataset.kantorUrl;
  const urlFaskes = form.dataset.faskesUrl;

  // Daftar lengkap per tingkat: kantor [{id, nama}], faskes [{id, label, kode, jenis...}].
  // Diawali dari opsi yang dirender server (halaman dikirim ulang karena galat validasi).
  let daftarKantor = opsi(kantorSelect).map((o) => ({ id: o.value, nama: o.textContent.trim() }));
  let daftarFaskes = opsi(faskesSelect).map((o) => ({
    id: o.value,
    label: o.textContent.trim(),
    kode: o.dataset.kode || "",
    jenisLabel: o.dataset.jenisLabel || "",
    terverifikasi: o.dataset.terverifikasi === "1",
    keterangan: o.dataset.keterangan || "",
    urlKlasifikasi: o.dataset.urlKlasifikasi || "",
  }));
  let idKantor = kantorSelect.value;
  let idFaskes = faskesSelect.value;
  // Penanda permintaan terbaru per tingkat: respons yang terlambat dari pilihan lama diabaikan.
  let nomorKantor = 0;
  let nomorFaskes = 0;

  function opsi(select) {
    return Array.from(select.options).filter((o) => o.value);
  }

  function perbaruiKode() {
    const o = faskesSelect.selectedOptions[0];
    kodeInput.value = o && o.value ? o.dataset.kode || "" : "";
    perbaruiJenis();
  }

  function perbaruiJenis() {
    if (!infoJenis) return;
    const f = daftarFaskes.find((x) => x.id === faskesSelect.value);
    infoJenis.replaceChildren();
    infoJenis.hidden = !f;
    if (!f) return;
    const jenis = document.createElement("strong");
    jenis.textContent = f.jenisLabel;
    infoJenis.append("Jenis faskes: ", jenis);
    if (f.keterangan) infoJenis.append(` — ${f.keterangan}`);
    if (f.urlKlasifikasi) {
      const a = document.createElement("a");
      a.href = f.urlKlasifikasi;
      a.textContent = f.terverifikasi ? "Ubah klasifikasi" : "Klasifikasikan jenis faskes";
      infoJenis.append(" ", a);
    }
  }

  function renderKantor() {
    const teksKosong = !wilayahSelect.value
      ? "-- Pilih wilayah terlebih dahulu --"
      : daftarKantor.length || infoKantor.dataset.memuat
        ? "-- Pilih kantor cabang --"
        : "-- Tidak ada kantor cabang --";
    kantorSelect.replaceChildren(new Option(teksKosong, ""));
    for (const k of daftarKantor) kantorSelect.add(new Option(k.nama, k.id, false, k.id === idKantor));
    const adaWilayah = Boolean(wilayahSelect.value);
    kantorSelect.disabled = !adaWilayah || daftarKantor.length === 0;
    if (!adaWilayah) infoKantor.textContent = "Pilih wilayah terlebih dahulu.";
    else if (!daftarKantor.length && !infoKantor.dataset.memuat) infoKantor.textContent = "Tidak ada kantor cabang pada wilayah ini.";
    else if (daftarKantor.length) infoKantor.textContent = `${daftarKantor.length} kantor cabang di wilayah ini.`;
  }

  function renderFaskes() {
    const kata = cariInput.value.trim().toLowerCase();
    const cocok = kata
      ? daftarFaskes.filter((f) => f.label.toLowerCase().includes(kata) || f.kode.toLowerCase().includes(kata))
      : daftarFaskes;

    const teksKosong = !kantorSelect.value
      ? "-- Pilih kantor cabang terlebih dahulu --"
      : daftarFaskes.length || infoFaskes.dataset.memuat
        ? "-- Pilih faskes --"
        : "-- Tidak ada faskes --";
    faskesSelect.replaceChildren(new Option(teksKosong, ""));
    for (const f of cocok) {
      const o = new Option(f.label, f.id, false, f.id === idFaskes);
      o.dataset.kode = f.kode;
      if (f.jenisLabel) o.textContent = `${f.label} — ${f.jenisLabel}`;
      faskesSelect.add(o);
    }

    const adaKantor = Boolean(kantorSelect.value);
    faskesSelect.disabled = !adaKantor || daftarFaskes.length === 0;
    cariInput.disabled = !adaKantor || daftarFaskes.length === 0;
    if (!adaKantor) {
      infoFaskes.textContent = wilayahSelect.value ? "Pilih kantor cabang terlebih dahulu." : "Pilih wilayah dan kantor cabang terlebih dahulu.";
    } else if (!daftarFaskes.length && !infoFaskes.dataset.memuat) {
      infoFaskes.textContent = "Tidak ada faskes pada kantor cabang ini.";
    } else if (kata) {
      infoFaskes.textContent = `${cocok.length} dari ${daftarFaskes.length} faskes cocok dengan pencarian.`;
    } else if (daftarFaskes.length) {
      infoFaskes.textContent = `${daftarFaskes.length} faskes di kantor cabang ini.`;
    }
    perbaruiKode();
  }

  async function ambil(url) {
    const resp = await fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return (await resp.json()).results;
  }

  function resetFaskes() {
    nomorFaskes += 1; // batalkan permintaan faskes yang masih berjalan
    daftarFaskes = [];
    idFaskes = "";
    cariInput.value = "";
    delete infoFaskes.dataset.memuat;
    renderFaskes();
  }

  async function muatKantor() {
    const wilayahId = wilayahSelect.value;
    const nomor = ++nomorKantor;
    daftarKantor = [];
    idKantor = "";
    if (wilayahId) infoKantor.dataset.memuat = "1";
    else delete infoKantor.dataset.memuat;
    renderKantor(); // kosongkan dulu kantor, supaya tingkat faskes di bawahnya dirender dari keadaan yang sudah bersih
    resetFaskes(); // wilayah berubah: faskes dan kode ikut direset
    if (!wilayahId) return;

    infoKantor.textContent = "Memuat daftar kantor cabang...";
    try {
      const hasil = await ambil(`${urlKantor}?wilayah=${encodeURIComponent(wilayahId)}`);
      if (nomor !== nomorKantor) return; // sudah ada pilihan wilayah yang lebih baru
      daftarKantor = hasil.map((k) => ({ id: String(k.id), nama: k.nama }));
    } catch (err) {
      if (nomor !== nomorKantor) return;
      delete infoKantor.dataset.memuat;
      infoKantor.textContent = "Gagal memuat kantor cabang. Muat ulang halaman atau login kembali.";
      return;
    }
    delete infoKantor.dataset.memuat;
    renderKantor();
  }

  async function muatFaskes() {
    const wilayahId = wilayahSelect.value;
    const kantorId = kantorSelect.value;
    idKantor = kantorId;
    const nomor = ++nomorFaskes;
    daftarFaskes = [];
    idFaskes = "";
    cariInput.value = "";
    if (wilayahId && kantorId) infoFaskes.dataset.memuat = "1";
    else delete infoFaskes.dataset.memuat;
    renderFaskes();
    if (!wilayahId || !kantorId) return;

    infoFaskes.textContent = "Memuat daftar faskes...";
    try {
      const hasil = await ambil(
        `${urlFaskes}?wilayah=${encodeURIComponent(wilayahId)}&kantor=${encodeURIComponent(kantorId)}`
      );
      if (nomor !== nomorFaskes) return; // kantor berubah lagi saat menunggu
      daftarFaskes = hasil.map((f) => ({
        id: String(f.id),
        label: f.label,
        kode: f.kode,
        jenisLabel: f.jenis_label || "",
        terverifikasi: Boolean(f.terverifikasi),
        keterangan: f.keterangan || "",
        urlKlasifikasi: f.url_klasifikasi || "",
      }));
    } catch (err) {
      if (nomor !== nomorFaskes) return;
      delete infoFaskes.dataset.memuat;
      infoFaskes.textContent = "Gagal memuat daftar faskes. Muat ulang halaman atau login kembali.";
      return;
    }
    delete infoFaskes.dataset.memuat;
    renderFaskes();
  }

  wilayahSelect.addEventListener("change", muatKantor);
  kantorSelect.addEventListener("change", muatFaskes);
  faskesSelect.addEventListener("change", () => {
    idFaskes = faskesSelect.value;
    perbaruiKode();
  });
  cariInput.addEventListener("input", renderFaskes);

  renderKantor();
  renderFaskes();
})();
