// Tolak file yang melebihi batas ukuran sebelum dikirim (input file ber-atribut data-maks-byte).
// Di Vercel, body di atas 4,5 MB ditolak platform (HTTP 413) sebelum sampai ke aplikasi, sehingga tanpa
// pemeriksaan ini pengguna melihat halaman galat platform, bukan pesan aplikasi. Server tetap memvalidasi ulang.
(function () {
  "use strict";

  function pesanTerlaluBesar(input) {
    var maks = parseInt(input.getAttribute("data-maks-byte"), 10);
    var file = input.files && input.files[0];
    if (!maks || !file || file.size <= maks) {
      return "";
    }
    return "Ukuran file melebihi batas " + Math.floor(maks / (1024 * 1024)) + " MB. Perkecil file " +
      "(mis. scan ulang dengan resolusi lebih rendah atau kompres PDF/foto) lalu pilih lagi.";
  }

  function tampilkan(input, pesan) {
    var id = (input.id || input.name) + "-batas-ukuran";
    var elemen = document.getElementById(id);
    if (!pesan) {
      if (elemen) {
        elemen.remove();
      }
      return;
    }
    if (!elemen) {
      elemen = document.createElement("p");
      elemen.id = id;
      elemen.className = "field__error";
      elemen.setAttribute("role", "alert");
      input.insertAdjacentElement("afterend", elemen);
    }
    elemen.textContent = pesan;
  }

  document.addEventListener("change", function (event) {
    var input = event.target;
    if (input.matches && input.matches("input[type=file][data-maks-byte]")) {
      tampilkan(input, pesanTerlaluBesar(input));
    }
  });

  // Fase capture: berjalan sebelum handler form lain (mis. yang mengubah tombol menjadi "Memproses...").
  document.addEventListener("submit", function (event) {
    // form.elements juga memuat input di luar <form> yang memakai atribut form= (upload bukti).
    var inputs = Array.prototype.filter.call(event.target.elements || [], function (el) {
      return el.matches && el.matches("input[type=file][data-maks-byte]");
    });
    for (var i = 0; i < inputs.length; i++) {
      var pesan = pesanTerlaluBesar(inputs[i]);
      if (pesan) {
        tampilkan(inputs[i], pesan);
        event.preventDefault();
        event.stopImmediatePropagation();
        inputs[i].focus();
        return;
      }
    }
  }, true);
})();
