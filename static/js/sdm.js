// Halaman Aspek SDM: bantuan kecil di sisi browser (semua aturan tetap ditegakkan di server).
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

  // Isian tabel kandidat dan pilihan SDM akan hilang bila form lain dikirim sebelum disimpan.
  var berubah = { "form-kandidat": false, "form-sdm": false };
  Object.keys(berubah).forEach(function (id) {
    var form = document.getElementById(id);
    if (!form) {
      return;
    }
    form.addEventListener("change", function () {
      berubah[id] = true;
    });
    form.addEventListener("submit", function () {
      berubah[id] = false;
    });
  });

  document.querySelectorAll("form.js-form-lain").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      var ada = berubah["form-kandidat"] || berubah["form-sdm"];
      if (
        ada &&
        !window.confirm(
          "Ada perubahan yang belum disimpan (tabel kandidat atau pilihan SDM) dan akan hilang.\n" +
            "Pilih Batal lalu simpan terlebih dahulu, atau OK untuk melanjutkan."
        )
      ) {
        event.preventDefault();
        return;
      }
      // Ekstraksi/OCR lokal bisa memakan waktu: cegah klik ganda.
      var tombol = form.querySelector("button.js-sibuk");
      if (tombol) {
        window.setTimeout(function () {
          tombol.disabled = true;
          tombol.textContent = "Memproses...";
        }, 0);
      }
    });
  });
})();
