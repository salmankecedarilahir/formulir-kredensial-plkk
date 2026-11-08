// Halaman Aspek SDM: bantuan kecil di sisi browser (semua aturan tetap ditegakkan di server).
// Simpan otomatis pilihan SDM sebelum upload, "Ya semua", dan blok bukti ada di formulir.js.
(function () {
  "use strict";

  // Konfirmasi untuk aksi yang mengubah status daftar (keluarkan dokumen, buka kembali tahap 1).
  document.querySelectorAll("form.js-konfirmasi").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.dataset.konfirmasi)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    });
  });

  // Spesialisasi hanya relevan untuk kategori "Dokter spesialis"; teks lain hanya untuk "Spesialisasi lain".
  function aturSpesialisasi(wadah) {
    var kategori = wadah.querySelector("select.js-kategori");
    var spesialisasi = wadah.querySelector("select.js-spesialisasi");
    var lainnya = wadah.querySelector("input.js-spesialisasi-lainnya");
    if (!kategori || !spesialisasi) {
      return;
    }
    var spesialis = kategori.value === "DOKTER_SPESIALIS";
    spesialisasi.hidden = !spesialis;
    if (lainnya) {
      lainnya.hidden = !(spesialis && spesialisasi.value === "LAINNYA");
    }
  }
  document.querySelectorAll("tr[id^='kandidat-'], details.tambah form").forEach(function (wadah) {
    aturSpesialisasi(wadah);
    wadah.addEventListener("change", function () {
      aturSpesialisasi(wadah);
    });
  });

  // Alur daftar dokter lama: isian tabel kandidat akan hilang bila form lain dikirim sebelum disimpan.
  var kandidat = document.getElementById("form-kandidat");
  var berubah = false;
  if (kandidat) {
    kandidat.addEventListener("change", function () {
      berubah = true;
    });
    kandidat.addEventListener("submit", function () {
      berubah = false;
    });
    document.querySelectorAll("form.js-form-lain").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        if (berubah && !window.confirm(
          "Ada perubahan tabel kandidat yang belum disimpan dan akan hilang.\n" +
            "Pilih Batal lalu simpan terlebih dahulu, atau OK untuk melanjutkan."
        )) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      }, true);
    });
  }
})();
