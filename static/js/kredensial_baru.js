/*
 * Halaman "Buat Kredensial Baru": dropdown berjenjang
 *   Wilayah -> Kantor Cabang -> Nama Faskes -> Kode Faskes (otomatis).
 *
 * - Kantor Cabang dimuat setelah Wilayah dipilih; Faskes dimuat setelah Kantor Cabang dipilih.
 * - Mengganti tingkat atas mereset semua tingkat di bawahnya (pilihan lama tidak bisa tertinggal).
 * - Nama Faskes memakai SATU kontrol cari + pilih (combobox #pilih-faskes): mengetik menyaring faskes pada kantor cabang
 *   terpilih berdasarkan nama atau kode, lalu satu faskes dipilih dari daftarnya (klik, atau panah + Enter). Nilai yang
 *   dikirim tetap <select name=faskes> yang disembunyikan; mengetik ulang membatalkan pilihan sampai faskes dipilih lagi.
 * - Kode faskes readonly, terisi dari faskes terpilih.
 * - Bila klasifikasi jenis faskes aktif (elemen #jenis-faskes ada): untuk faskes terpilih ditampilkan jenis formulir yang
 *   ditentukan otomatis oleh routing server ("Jenis formulir: Rumah Sakit/Pratama (ditentukan otomatis)"), atau alasan
 *   server bila faskes belum dapat dipakai, beserta tautan klasifikasi HANYA bila server menyertakannya (petugas
 *   berwenang). Nama faskes master tampil tanpa label jenis/status verifikasi; status aslinya tidak berubah dan tetap
 *   diperiksa server. Tampilan saja; izin selalu diperiksa server.
 * - Bila faskes baru aktif (form[data-faskes-baru]): tombol "+ Faskes Baru / Tidak Ada di Daftar" tersedia setelah kantor
 *   cabang dipilih. Tombol itu membuka panel nama, jenis faskes, dan jenis formulir (3a-3c), mengosongkan dan menonaktifkan
 *   pemilih faskes, serta menyembunyikan dan menonaktifkan Kode Faskes (faskes baru tidak punya kode; tidak ikut terkirim).
 *   "Batal" / mengganti wilayah atau kantor menutup panel, mengosongkan isiannya, dan menghapus peringatan yang sudah tampil.
 *   Rekomendasi formulir dan peringatan kombinasi tidak lazim hanya bantuan; pilihan dan konfirmasi diperiksa server.
 * Server tetap memvalidasi seluruh rantai (wilayah, kantor, faskes, kode); halaman ini hanya kemudahan.
 */
(function () {
  "use strict";

  const form = document.getElementById("form-kredensial-baru");
  if (!form) return;

  const wilayahSelect = form.querySelector("select[name=wilayah]");
  const kantorSelect = form.querySelector("select[name=kantor]");
  const faskesSelect = form.querySelector("select[name=faskes]");
  const pemilih = document.getElementById("pemilih-faskes");
  const pilihInput = document.getElementById("pilih-faskes");
  const daftarEl = document.getElementById("daftar-faskes");
  const labelFaskes = document.getElementById("label-faskes");
  const kodeInput = document.getElementById("kode-faskes");
  const fieldKode = document.getElementById("field-kode");
  const nomorPeriode = document.getElementById("nomor-periode");
  const infoKantor = document.getElementById("info-kantor");
  const infoFaskes = document.getElementById("info-faskes");
  const infoJenis = document.getElementById("jenis-faskes");
  const urlKantor = form.dataset.kantorUrl;
  const urlFaskes = form.dataset.faskesUrl;
  const BATAS_TAMPIL = 200; // opsi yang dirender sekaligus; selebihnya dipersempit dengan mengetik
  const LABEL_FORMULIR_OTOMATIS = { RS: "Rumah Sakit", PRATAMA: "Pratama" };

  // Faskes baru (kosong = fitur mati).
  const nilaiBaru = form.dataset.faskesBaru || "";
  const labelBaru = form.dataset.labelFaskesBaru || "";
  const bagianBaru = document.getElementById("faskes-baru");
  const tombolBaru = document.getElementById("tombol-faskes-baru");
  const tombolBatalBaru = document.getElementById("batal-faskes-baru");
  const namaBaru = form.querySelector("input[name=nama_faskes_baru]");
  const radioJenis = Array.from(form.querySelectorAll("input[name=jenis_faskes_baru]"));
  const radioFormulir = Array.from(form.querySelectorAll("input[name=formulir_faskes_baru]"));
  const infoRekomendasi = document.getElementById("rekomendasi-formulir");
  const infoKombinasi = document.getElementById("kombinasi-tidak-lazim");
  const dataUi = document.getElementById("faskes-baru-ui");
  const ui = dataUi ? JSON.parse(dataUi.textContent) : { rekomendasi: {}, label_formulir: {}, label_jenis: {} };
  const teksRekomendasiAwal = infoRekomendasi ? infoRekomendasi.textContent : "";

  // Daftar lengkap per tingkat: kantor [{id, nama}], faskes [{id, label, kode, jenis...}].
  // Diawali dari opsi yang dirender server (halaman dikirim ulang karena galat validasi).
  let daftarKantor = opsi(kantorSelect).map((o) => ({ id: o.value, nama: o.textContent.trim() }));
  let daftarFaskes = opsi(faskesSelect)
    .filter((o) => o.value !== nilaiBaru)
    .map((o) => ({
      id: o.value,
      label: o.textContent.trim(),
      kode: o.dataset.kode || "",
      terverifikasi: o.dataset.terverifikasi === "1",
      formulir: o.dataset.formulir || "",
      bisaDibuat: o.dataset.bisaDibuat !== "0",
      keterangan: o.dataset.keterangan || "",
      urlKlasifikasi: o.dataset.urlKlasifikasi || "",
    }));
  let idKantor = kantorSelect.value;
  let alurBaru = Boolean(nilaiBaru) && faskesSelect.value === nilaiBaru;
  let idFaskes = alurBaru ? "" : faskesSelect.value;
  // Penanda permintaan terbaru per tingkat: respons yang terlambat dari pilihan lama diabaikan.
  let nomorKantor = 0;
  let nomorFaskes = 0;
  // Combobox: opsi yang sedang tampil dan yang disorot keyboard (-1 = tidak ada).
  let tampil = [];
  let aktif = -1;

  function opsi(select) {
    return Array.from(select.options).filter((o) => o.value);
  }

  function faskesTerpilih() {
    return daftarFaskes.find((x) => x.id === idFaskes) || null;
  }

  function teksFaskes(f) {
    return f.label; // nama saja: jenis/status verifikasi tidak ditampilkan di pemilih (status asli tetap di server)
  }

  function perbaruiKode() {
    // Faskes baru: kolom kode tidak ada (disembunyikan + nonaktif, jadi tidak ikut terkirim).
    if (fieldKode) fieldKode.hidden = alurBaru;
    kodeInput.disabled = alurBaru;
    const f = alurBaru ? null : faskesTerpilih();
    kodeInput.value = f ? f.kode : "";
    if (nomorPeriode) nomorPeriode.textContent = alurBaru ? "4" : "5";
    perbaruiJenis();
  }

  function perbaruiJenis() {
    if (!infoJenis) return;
    const f = alurBaru ? null : faskesTerpilih();
    infoJenis.replaceChildren();
    infoJenis.hidden = !f;
    if (!f) return;
    const formulir = f.bisaDibuat && LABEL_FORMULIR_OTOMATIS[f.formulir];
    if (formulir) {
      const label = document.createElement("strong");
      label.textContent = formulir;
      infoJenis.append("Jenis formulir: ", label, " (ditentukan otomatis)");
    } else if (f.keterangan) {
      infoJenis.append(f.keterangan); // belum dapat dipakai membuat kredensial: alasan dari server
    }
    if (f.urlKlasifikasi) {
      const a = document.createElement("a");
      a.href = f.urlKlasifikasi;
      a.textContent = f.terverifikasi ? "Ubah klasifikasi" : "Klasifikasikan jenis faskes";
      infoJenis.append(" ", a);
    }
  }

  // --- Faskes baru ------------------------------------------------------------------------------

  function hapusPeringatanServer() {
    // Peringatan + konfirmasi dari server berlaku untuk isian saat itu saja; isian berubah -> server menilai ulang.
    const kotak = document.getElementById("peringatan-faskes-baru");
    if (kotak) kotak.remove();
  }

  function resetBaru() {
    if (namaBaru) namaBaru.value = "";
    for (const r of [...radioJenis, ...radioFormulir]) r.checked = false;
    hapusPeringatanServer();
    perbaruiRekomendasi();
  }

  function aturAlurBaru(baru) {
    if (!bagianBaru) return;
    if (alurBaru && !baru) resetBaru(); // kembali ke daftar: isian faskes baru tidak boleh ikut terkirim
    if (baru) {
      idFaskes = ""; // faskes master yang sempat dipilih tidak dipakai lagi
      if (pilihInput) pilihInput.value = "";
    }
    alurBaru = baru;
    bagianBaru.hidden = !baru;
    if (tombolBaru) {
      tombolBaru.hidden = baru;
      tombolBaru.setAttribute("aria-expanded", String(baru));
    }
    renderFaskes();
  }

  function terpilih(radios) {
    const r = radios.find((x) => x.checked);
    return r ? r.value : "";
  }

  function perbaruiRekomendasi() {
    if (!infoRekomendasi) return;
    const jenis = terpilih(radioJenis);
    const formulir = terpilih(radioFormulir);
    const rekomendasi = ui.rekomendasi[jenis] || "";
    infoKombinasi.hidden = true;
    infoKombinasi.textContent = "";
    if (!jenis) {
      infoRekomendasi.textContent = teksRekomendasiAwal;
      return;
    }
    const radioRekomendasi = radioFormulir.find((r) => r.value === rekomendasi);
    const belumTersedia = radioRekomendasi && radioRekomendasi.disabled ? " (belum tersedia saat ini)" : "";
    infoRekomendasi.textContent =
      `Rekomendasi untuk ${ui.label_jenis[jenis]}: ${ui.label_formulir[rekomendasi]}${belumTersedia}. ` +
      "Anda tetap dapat memilih formulir lain.";
    if (formulir && formulir !== rekomendasi) {
      infoKombinasi.textContent =
        `Kombinasi tidak lazim: ${ui.label_jenis[jenis]} biasanya memakai ${ui.label_formulir[rekomendasi]}, ` +
        `tetapi dipilih ${ui.label_formulir[formulir]}. Anda akan diminta konfirmasi sebelum draft dibuat.`;
      infoKombinasi.hidden = false;
    }
  }

  // --- Dropdown berjenjang ----------------------------------------------------------------------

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

  function teksInfoDaftar() {
    if (!kantorSelect.value) {
      return wilayahSelect.value ? "Pilih kantor cabang terlebih dahulu." : "Pilih wilayah dan kantor cabang terlebih dahulu.";
    }
    if (alurBaru) return "Mode faskes baru: daftar faskes tidak dipakai. Pilih “Batal, pilih dari daftar” untuk kembali.";
    if (!daftarFaskes.length) {
      return nilaiBaru
        ? `Tidak ada faskes pada kantor cabang ini di daftar. Gunakan tombol “${labelBaru}” bila faskes belum terdaftar.`
        : "Tidak ada faskes pada kantor cabang ini.";
    }
    return `${daftarFaskes.length} faskes di kantor cabang ini. Ketik nama atau kode untuk mencari.`;
  }

  // Sinkronkan <select name=faskes> (nilai yang dikirim) + combobox + tombol faskes baru dengan keadaan saat ini.
  function renderFaskes() {
    const adaKantor = Boolean(kantorSelect.value);
    const memuat = Boolean(infoFaskes.dataset.memuat);
    const teksKosong = !adaKantor
      ? "-- Pilih kantor cabang terlebih dahulu --"
      : daftarFaskes.length || memuat || nilaiBaru
        ? "-- Pilih faskes --"
        : "-- Tidak ada faskes --";
    faskesSelect.replaceChildren(new Option(teksKosong, ""));
    if (nilaiBaru && adaKantor && !memuat) faskesSelect.add(new Option(labelBaru, nilaiBaru, false, alurBaru));
    for (const f of daftarFaskes) {
      const o = new Option(teksFaskes(f), f.id, false, !alurBaru && f.id === idFaskes);
      o.dataset.kode = f.kode;
      faskesSelect.add(o);
    }
    faskesSelect.disabled = !adaKantor || (daftarFaskes.length === 0 && !(nilaiBaru && !memuat));

    if (pilihInput) {
      pilihInput.disabled = !adaKantor || memuat || alurBaru || daftarFaskes.length === 0;
      pilihInput.placeholder = !adaKantor
        ? "Pilih kantor cabang terlebih dahulu"
        : memuat
          ? "Memuat daftar faskes..."
          : alurBaru
            ? "Tidak dipakai (mode faskes baru)"
            : daftarFaskes.length
              ? "Cari nama atau kode faskes..."
              : "Tidak ada faskes di daftar";
      const f = alurBaru ? null : faskesTerpilih();
      if (document.activeElement !== pilihInput || f) pilihInput.value = f ? teksFaskes(f) : "";
      tutupDaftar();
    }
    if (tombolBaru) tombolBaru.disabled = !adaKantor || memuat;
    if (!memuat) infoFaskes.textContent = teksInfoDaftar();
    perbaruiKode();
  }

  // --- Combobox Nama Faskes ---------------------------------------------------------------------

  function cocokDengan(kata) {
    const k = kata.trim().toLowerCase();
    if (!k) return daftarFaskes;
    return daftarFaskes.filter((f) => f.label.toLowerCase().includes(k) || f.kode.toLowerCase().includes(k));
  }

  function kataCari() {
    // Teks yang sama dengan faskes terpilih bukan pencarian: tampilkan seluruh daftar agar mudah berganti pilihan.
    const f = faskesTerpilih();
    return f && pilihInput.value === teksFaskes(f) ? "" : pilihInput.value;
  }

  function bukaDaftar() {
    if (!pilihInput || pilihInput.disabled) return;
    const kata = kataCari();
    const cocok = cocokDengan(kata);
    tampil = cocok.slice(0, BATAS_TAMPIL);
    aktif = tampil.findIndex((f) => f.id === idFaskes);
    daftarEl.replaceChildren();
    tampil.forEach((f, i) => {
      const li = document.createElement("li");
      li.id = `opsi-faskes-${f.id}`;
      li.className = "pemilih__opsi";
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(f.id === idFaskes));
      li.dataset.indeks = String(i);
      const nama = document.createElement("span");
      nama.className = "pemilih__nama";
      nama.textContent = f.label;
      const meta = document.createElement("span");
      meta.className = "pemilih__meta";
      meta.textContent = f.kode;
      li.append(nama, meta);
      daftarEl.append(li);
    });
    if (!cocok.length || cocok.length > tampil.length) {
      const li = document.createElement("li");
      li.className = "pemilih__info";
      li.setAttribute("role", "presentation");
      li.textContent = cocok.length
        ? `Menampilkan ${tampil.length} dari ${cocok.length} faskes. Ketik untuk mempersempit pencarian.`
        : nilaiBaru
          ? `Tidak ada faskes yang cocok. Tidak ketemu? Gunakan tombol “${labelBaru}”.`
          : "Tidak ada faskes yang cocok.";
      daftarEl.append(li);
    }
    daftarEl.hidden = false;
    pilihInput.setAttribute("aria-expanded", "true");
    sorot(aktif);
    if (kata.trim()) {
      infoFaskes.textContent = `${cocok.length} dari ${daftarFaskes.length} faskes cocok dengan pencarian.`;
      if (nilaiBaru && !cocok.length) infoFaskes.textContent += ` Tidak ketemu? Gunakan tombol “${labelBaru}”.`;
    } else {
      infoFaskes.textContent = teksInfoDaftar();
    }
  }

  function tutupDaftar() {
    if (!daftarEl) return;
    daftarEl.hidden = true;
    daftarEl.replaceChildren();
    tampil = [];
    aktif = -1;
    pilihInput.setAttribute("aria-expanded", "false");
    pilihInput.removeAttribute("aria-activedescendant");
  }

  function sorot(i) {
    aktif = i;
    for (const li of daftarEl.querySelectorAll(".pemilih__opsi")) {
      li.classList.toggle("pemilih__opsi--aktif", li.dataset.indeks === String(i));
    }
    const li = i >= 0 ? daftarEl.querySelector(`[data-indeks="${i}"]`) : null;
    if (li) {
      pilihInput.setAttribute("aria-activedescendant", li.id);
      li.scrollIntoView({ block: "nearest" });
    } else {
      pilihInput.removeAttribute("aria-activedescendant");
    }
  }

  function pilih(f) {
    idFaskes = f.id;
    faskesSelect.value = f.id;
    pilihInput.value = teksFaskes(f);
    tutupDaftar();
    infoFaskes.textContent = teksInfoDaftar();
    perbaruiKode();
  }

  function batalkanPilihan() {
    if (!idFaskes) return;
    idFaskes = "";
    faskesSelect.value = "";
    perbaruiKode();
  }

  // --- Pemuatan data ----------------------------------------------------------------------------

  async function ambil(url) {
    const resp = await fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return (await resp.json()).results;
  }

  function keluarAlurBaru() {
    // Tingkat atas berubah: faskes baru ikut direset (panel ditutup, isiannya dikosongkan).
    if (!alurBaru) return;
    resetBaru();
    alurBaru = false;
    bagianBaru.hidden = true;
    if (tombolBaru) {
      tombolBaru.hidden = false;
      tombolBaru.setAttribute("aria-expanded", "false");
    }
  }

  function resetFaskes() {
    nomorFaskes += 1; // batalkan permintaan faskes yang masih berjalan
    daftarFaskes = [];
    idFaskes = "";
    keluarAlurBaru();
    if (pilihInput) pilihInput.value = "";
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
    keluarAlurBaru();
    if (pilihInput) pilihInput.value = "";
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
        terverifikasi: Boolean(f.terverifikasi),
        formulir: f.formulir || "",
        bisaDibuat: f.bisa_dibuat !== false,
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

  // --- Event ------------------------------------------------------------------------------------

  wilayahSelect.addEventListener("change", muatKantor);
  kantorSelect.addEventListener("change", muatFaskes);
  // Tanpa combobox (elemen tidak ada) <select> tetap dapat dipakai langsung.
  faskesSelect.addEventListener("change", () => {
    if (nilaiBaru && faskesSelect.value === nilaiBaru) {
      aturAlurBaru(true);
      return;
    }
    idFaskes = faskesSelect.value;
    if (alurBaru) aturAlurBaru(false);
    else perbaruiKode();
  });

  if (pilihInput) {
    // Combobox menggantikan <select> yang terlihat; label "3. Nama Faskes" menunjuk ke combobox.
    pemilih.hidden = false;
    faskesSelect.hidden = true;
    faskesSelect.tabIndex = -1;
    labelFaskes.htmlFor = pilihInput.id;

    pilihInput.addEventListener("input", () => {
      batalkanPilihan(); // teks diubah: pilihan lama tidak berlaku sampai faskes dipilih lagi dari daftar
      bukaDaftar();
    });
    pilihInput.addEventListener("focus", bukaDaftar);
    pilihInput.addEventListener("click", () => {
      if (daftarEl.hidden) bukaDaftar();
    });
    pilihInput.addEventListener("keydown", (e) => {
      const terbuka = !daftarEl.hidden;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!terbuka) {
          bukaDaftar();
          return;
        }
        if (!tampil.length) return;
        const arah = e.key === "ArrowDown" ? 1 : -1;
        sorot(aktif < 0 ? (arah > 0 ? 0 : tampil.length - 1) : (aktif + arah + tampil.length) % tampil.length);
      } else if (e.key === "Enter") {
        if (!terbuka) return; // daftar tertutup: Enter tetap mengirim form seperti biasa
        e.preventDefault(); // daftar terbuka: Enter memilih, tidak mengirim form
        const f = aktif >= 0 ? tampil[aktif] : tampil.length === 1 ? tampil[0] : null;
        if (f) pilih(f);
      } else if (e.key === "Escape") {
        if (!terbuka) return;
        e.preventDefault();
        tutupDaftar();
        const f = faskesTerpilih();
        if (f) pilihInput.value = teksFaskes(f);
      } else if (e.key === "Tab") {
        tutupDaftar();
      }
    });
    pilihInput.addEventListener("blur", () => {
      tutupDaftar();
      const f = faskesTerpilih();
      if (f) pilihInput.value = teksFaskes(f);
      infoFaskes.textContent = teksInfoDaftar();
    });
    // mousedown: cegah input kehilangan fokus sebelum klik opsi diproses.
    daftarEl.addEventListener("mousedown", (e) => e.preventDefault());
    daftarEl.addEventListener("click", (e) => {
      const li = e.target.closest(".pemilih__opsi");
      if (li) pilih(tampil[Number(li.dataset.indeks)]);
    });
  }

  if (tombolBaru) {
    tombolBaru.addEventListener("click", () => {
      aturAlurBaru(true);
      if (namaBaru) namaBaru.focus();
    });
  }
  if (tombolBatalBaru) {
    tombolBatalBaru.addEventListener("click", () => {
      aturAlurBaru(false);
      if (pilihInput && !pilihInput.disabled) pilihInput.focus();
      else if (tombolBaru) tombolBaru.focus();
    });
  }
  if (namaBaru) namaBaru.addEventListener("input", hapusPeringatanServer);
  for (const r of [...radioJenis, ...radioFormulir]) {
    r.addEventListener("change", () => {
      hapusPeringatanServer();
      perbaruiRekomendasi();
    });
  }

  renderKantor();
  renderFaskes();
  perbaruiRekomendasi();
})();
