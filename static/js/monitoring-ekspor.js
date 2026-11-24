/* global fflate */
/* Private browser export. Every file is fetched through its own authenticated, integrity-checked request.
   - "Download Semua Pengajuan" (filtered): the operator builds and saves bounded parts one by one.
   - "Download Semua Formulir per Kanwil": one click builds ONE ZIP for the whole Kanwil. ZIP output is moved into
     browser Blob storage in small segments, so the JavaScript heap never holds the whole archive.
   No client-side persistence. */
(() => {
  "use strict";
  const form = document.querySelector("#ekspor-form");
  const message = document.querySelector("#ekspor-pesan");
  const kanwilMode = form.dataset.salinan === "true";
  const maxZip = Number(form.dataset.maxZip);
  const maxFile = Number(form.dataset.maxFile);
  const MIB = 1024 * 1024;
  const encoder = new TextEncoder();
  const decoder = new TextDecoder("utf-8", {fatal: true});
  if (!window.crypto?.subtle || !window.fflate || !window.AbortSignal?.timeout) return;

  const csrf = () => form.elements.csrfmiddlewaretoken.value;
  const id = (m) => `${m.sumber}:${m.id}`;
  const safe = (value, length = 26) => String(value ?? "").normalize("NFKD")
    .replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^[-_]+|[-_]+$/g, "").slice(0, length).replace(/[-_]+$/, "") || "tanpa-nama";
  function html(value) {
    const escaped = String(value).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
    return `<!doctype html><html lang="id"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'">` +
      `<title>Ringkasan data tersimpan</title><h1>Ringkasan pengajuan</h1><p>Data sensitif. Nilai null, kosong, atau BELUM_DIJAWAB tidak diisi oleh ekspor. ` +
      `Ini bukan formulir PDF resmi.</p><pre>${escaped}</pre></html>`;
  }
  const columns = ["sumber", "id", "nama", "kode", "kategori", "formulir", "kanwil", "cabang", "periode", "nomor", "status",
    "status_label", "dibuat", "disimpan", "dihapus_pada"];
  function csvCell(value) {
    let s = String(value ?? "");
    if (/^[\t\r\n]/.test(s) || /^[=+\-@]/.test(s.normalize("NFKC").replace(/^[\s\u0000-\u001f\u007f​-‏‪-‮⁠-⁯]+/, ""))) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  }
  const csv = (rows, cols = columns) => "﻿" + [cols.join(","), ...rows.map(m => cols.map(col => csvCell(m[col])).join(","))].join("\r\n") + "\r\n";
  const json = (value) => JSON.stringify(value, null, 2);
  const pause = (ms) => new Promise(resolve => setTimeout(resolve, ms));
  const hash = async (data) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
    byte => byte.toString(16).padStart(2, "0")).join("");
  const mb = (bytes) => `${(bytes / MIB).toLocaleString("id-ID", {maximumFractionDigits: 1})} MB`;
  const waktu = (iso) => {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "waktu reset" : d.toLocaleString("id-ID", {dateStyle: "medium", timeStyle: "short"});
  };

  class Kegagalan extends Error {
    constructor(code, retry = false, stop = false) { super(code); this.retry = retry; this.stop = stop; }
  }
  const quotaCodes = new Set(["KUOTA_REQUEST_AKUN", "KUOTA_BYTE_AKUN", "KUOTA_REQUEST_INVENTARIS", "KUOTA_BYTE_INVENTARIS"]);
  // Short-lived contention reported by the server with Retry-After: wait and repeat the same request.
  const busyCodes = new Set(["EKSPOR_SEDANG_BERJALAN", "BATAS_STREAM_GLOBAL", "TERLALU_BANYAK_INVENTARIS"]);
  async function errorInfo(response) {
    // Error bodies are small JSON objects ({galat, pesan, tersedia_setelah}); anything else is discarded unread.
    if (!response.headers.get("Content-Type")?.startsWith("application/json")) {
      await response.body?.cancel().catch(() => {});
      return {};
    }
    try {
      const info = JSON.parse(await response.text());
      return info && typeof info === "object" ? info : {};
    } catch (_) { return {}; }
  }
  async function requestBytes(path, {size, limit, body, type = "application/json", timeout = 50000, framed = false, pdf = false}) {
    const url = new URL(path, location.href);
    if (url.origin !== location.origin) throw new Kegagalan("URL_TIDAK_SAH", false, true);
    let response;
    try {
      // Accept JSON so that the maintenance middleware answers an ended session with JSON instead of an HTML page.
      response = await fetch(url, {method: body ? "POST" : "GET", body, credentials: "same-origin", mode: "same-origin",
        redirect: "manual", cache: "no-store", signal: AbortSignal.timeout(timeout),
        headers: {Accept: "application/json;q=0.9, */*;q=0.8", ...(body ? {"X-CSRFToken": csrf()} : {})}});
    } catch (e) {
      throw new Kegagalan(e.name === "TimeoutError" ? "TIMEOUT" : "JARINGAN", true);
    }
    if (response.type === "opaqueredirect" || [401, 403].includes(response.status)) {
      await response.body?.cancel().catch(() => {});
      throw new Kegagalan("SESI_ATAU_IZIN", false, true);
    }
    if (!response.ok) {
      const info = await errorInfo(response);
      if (response.status === 503 && info.galat === "PEMELIHARAAN") {
        // During maintenance a request without a valid operator session is refused before any view runs.
        throw new Kegagalan("SESI_ATAU_IZIN", false, true);
      }
      if (response.status === 429 && response.headers.has("Retry-After") && quotaCodes.has(info.galat)) {
        const error = new Kegagalan(info.galat);
        error.tersediaSetelah = info.tersedia_setelah;
        throw error;
      }
      const error = new Kegagalan(`HTTP_${response.status}`, response.status >= 500 || response.status === 429);
      error.galat = typeof info.galat === "string" ? info.galat : undefined;
      error.pesan = typeof info.pesan === "string" ? info.pesan : undefined;
      error.tersediaSetelah = info.tersedia_setelah;
      if (response.status === 429 && busyCodes.has(error.galat)) {
        error.busy = true;
        error.retry = false;
        error.retryAfter = Number(response.headers.get("Retry-After")) || 2;
      } else if (error.galat === "BATAS_INVENTARIS_AKTIF") {
        error.retry = false;
      }
      throw error;
    }
    // Content-Length is optional: Vercel may stream chunked and gzip-encoded without it. A declared length is only
    // comparable with the expected file size for an unencoded body; the received byte count and SHA-256 are always checked.
    const encoding = (response.headers.get("Content-Encoding") || "identity").trim().toLowerCase();
    const declared = response.headers.get("Content-Length");
    const wrongLength = size != null && declared !== null && encoding === "identity" && declared !== String(size);
    if (!response.headers.get("Content-Type")?.startsWith(type) || wrongLength) {
      await response.body?.cancel();
      throw new Kegagalan("RESPONS_TIDAK_VALID");
    }
    const buffer = new Uint8Array(size ?? limit);
    let offset = 0;
    const reader = response.body.getReader();
    try {
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        if (offset + value.length > buffer.length) throw new Kegagalan("BATAS_BYTE");
        buffer.set(value, offset);
        offset += value.length;
      }
      if (size != null && offset !== size) throw new Kegagalan("STREAM_TERPOTONG", true);
      const bytes = buffer.subarray(0, offset);
      if (pdf) return {bytes: bytes.slice(), digest: response.headers.get("X-Ekspor-SHA256"),
        status: response.headers.get("X-Ekspor-Status"), lampiran: response.headers.get("X-Ekspor-Lampiran"),
        catatan: (response.headers.get("X-Ekspor-Catatan") || "").split(",").filter(Boolean)};
      return framed ? {bytes, panjang: response.headers.get("X-Ekspor-Jawaban-Bytes")} : bytes;
    } catch (e) {
      if (e instanceof Kegagalan) throw e;
      throw new Kegagalan(e.name === "TimeoutError" ? "TIMEOUT" : "STREAM_TERPUTUS", true);
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  const requestJson = async (path, opts = {}) => JSON.parse(decoder.decode(await requestBytes(path, {limit: 512 * 1024, ...opts})));
  async function retry(action) {
    // Transport failures: one retry. Busy answers (another stream of this account, national stream slots): wait as
    // advised and repeat, up to about a minute in total (the server-side lease of an abandoned stream is 60 s).
    let busyWaits = 0;
    for (let attempt = 0; ; ) {
      try { return await action(); }
      catch (e) {
        if (e.busy && busyWaits < 10) {
          busyWaits++;
          await pause(Math.min(15000, e.retryAfter * 1000 * Math.min(busyWaits, 4)));
          continue;
        }
        if (!e.retry || attempt >= 1) throw e;
        attempt++;
        await pause(600);
      }
    }
  }

  // Incremental SHA-256 (FIPS 180-4) over the ZIP as it is written: WebCrypto has no streaming digest, and hashing the
  // finished Blob would load the whole archive into memory.
  class Sha256 {
    constructor() {
      this.state = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
      this.block = new Uint8Array(64);
      this.used = 0;
      this.total = 0;
      this.w = new Uint32Array(64);
    }
    static K = new Uint32Array([
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
      0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
      0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
      0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
      0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
      0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
    compress(bytes, at) {
      const w = this.w, k = Sha256.K, s = this.state;
      for (let t = 0; t < 16; t++, at += 4) w[t] = (bytes[at] << 24) | (bytes[at + 1] << 16) | (bytes[at + 2] << 8) | bytes[at + 3];
      for (let t = 16; t < 64; t++) {
        const x = w[t - 15], y = w[t - 2];
        w[t] = (((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3)) + w[t - 7] +
          (((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10)) + w[t - 16];
      }
      let a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7];
      for (let t = 0; t < 64; t++) {
        const t1 = (h + (((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))) + ((e & f) ^ (~e & g)) + k[t] + w[t]) | 0;
        const t2 = ((((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))) + ((a & b) ^ (a & c) ^ (b & c))) | 0;
        h = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
      }
      s[0] += a; s[1] += b; s[2] += c; s[3] += d; s[4] += e; s[5] += f; s[6] += g; s[7] += h;
    }
    update(data) {
      let i = 0;
      this.total += data.length;
      if (this.used) {
        i = Math.min(64 - this.used, data.length);
        this.block.set(data.subarray(0, i), this.used);
        this.used += i;
        if (this.used < 64) return;
        this.compress(this.block, 0);
        this.used = 0;
      }
      for (; i + 64 <= data.length; i += 64) this.compress(data, i);
      if (i < data.length) {
        this.block.set(data.subarray(i), 0);
        this.used = data.length - i;
      }
    }
    hex() {
      const bits = this.total * 8;
      const tail = new Uint8Array(this.used < 56 ? 64 : 128);
      tail.set(this.block.subarray(0, this.used));
      tail[this.used] = 0x80;
      const view = new DataView(tail.buffer);
      view.setUint32(tail.length - 8, Math.floor(bits / 2 ** 32));
      view.setUint32(tail.length - 4, bits >>> 0);
      for (let i = 0; i < tail.length; i += 64) this.compress(tail, i);
      return Array.from(this.state, v => v.toString(16).padStart(8, "0")).join("");
    }
  }

  // Streaming ZIP writer. With `spill`, written bytes are moved into Blob segments (browser Blob storage, which Chromium
  // keeps on disk when large) so the JavaScript heap only holds the current file and the last few MiB of output.
  class Paket {
    constructor({limit = maxZip, spill = Infinity, digest = null} = {}) {
      this.chunks = [];
      this.pending = 0;
      this.segments = [];
      this.paths = new Set();
      this.size = 0;
      this.entries = 0;
      this.limit = limit;
      this.spillAt = spill;
      this.digest = digest;
      this.zip = new fflate.Zip((error, bytes) => {
        if (error) throw error;
        this.size += bytes.byteLength;
        if (this.size > this.limit) throw new Kegagalan("BATAS_ZIP");
        this.digest?.update(bytes);
        this.chunks.push(bytes);
        this.pending += bytes.byteLength;
        if (this.pending >= this.spillAt) this.spill();
      });
    }
    spill() {
      if (!this.chunks.length) return;
      this.segments.push(new Blob(this.chunks));
      this.chunks = [];
      this.pending = 0;
    }
    add(path, bytes, {directory = false} = {}) {
      const normalized = path.toLowerCase();
      if (this.paths.has(normalized) || !path.split("/").every(s => /^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9]+)?$/.test(s))) {
        throw new Kegagalan("PATH_ZIP_TIDAK_VALID");
      }
      // The bundled writer has no ZIP64: stay below the classic ZIP entry limit.
      if (++this.entries > 65000) throw new Kegagalan("BATAS_ENTRI_ZIP");
      this.paths.add(normalized);
      const entry = new fflate.ZipPassThrough(directory ? path + "/" : path);
      this.zip.add(entry);
      entry.push(typeof bytes === "string" ? encoder.encode(bytes) : bytes, true);
    }
    finish() {
      this.zip.end();
      this.spill();
      const blob = new Blob(this.segments, {type: "application/zip"});
      this.segments = [];
      return blob;
    }
  }

  async function report(job, nomor, summary, extra = {}) {
    const body = new URLSearchParams({job: job.id, bagian: nomor, hasil: summary.hasil,
      jawaban_gagal: summary.jawaban_gagal + 1, file_gagal: summary.file_gagal + 1, ...extra});
    await requestJson(form.dataset.lapor, {body, timeout: 15000});
  }

  if (kanwilMode) {
    kanwil();
  } else {
    filtered();
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Download Semua Formulir per Kanwil: one click = one complete ZIP for that Kanwil.
  // ---------------------------------------------------------------------------------------------------------------
  function kanwil() {
    const rows = [...document.querySelectorAll("#ekspor-kanwil tbody tr")].map(tr => ({
      wilayah: tr.dataset.wilayah, nama: tr.dataset.nama, button: tr.querySelector("[data-aksi=unduh]"),
      status: tr.querySelector(".status-unduhan"), link: tr.querySelector(".simpan-zip"),
    }));
    // ZIP file names written by the browser for each status read by the server (X-Ekspor-Status).
    const STATUS = {DRAFT: "DRAFT", IN_PROGRESS: "SEDANG-DIISI", READY_FOR_EXPORT: "SIAP-TTD",
      WAITING_SIGNED_DOCUMENT: "MENUNGGU-TTD", COMPLETED: "SELESAI"};
    let busy = false;
    let zipUrl;
    let zipRow;

    function setBusy(value) {
      busy = value;
      rows.forEach(r => { r.button.disabled = value; });
    }
    function release() {
      if (zipUrl) URL.revokeObjectURL(zipUrl);
      zipUrl = undefined;
      if (zipRow) {
        zipRow.link.hidden = true;
        zipRow.link.removeAttribute("href");
      }
    }
    function explain(e, kanwilNama) {
      const code = e instanceof Kegagalan ? (e.galat || e.message) : "PEMBUATAN_ZIP_GAGAL";
      if (code === "SESI_ATAU_IZIN") return "Sesi Monitoring berakhir atau izin berubah. Masuk kembali, lalu klik Download ZIP lagi.";
      if (code === "BATAS_INVENTARIS_AKTIF") return `Masih ada terlalu banyak inventaris aktif dari menu Download Semua Pengajuan. Coba lagi setelah ${waktu(e.tersediaSetelah)}.`;
      if (busyCodes.has(code)) return "Unduhan lain untuk akun ini masih berjalan (mungkin di tab lain). Tutup tab lain tersebut, tunggu sebentar, lalu klik Download ZIP lagi.";
      if (quotaCodes.has(code)) return `Batas unduhan akun tercapai (pengaman sistem). Klik Download ZIP lagi setelah ${waktu(e.tersediaSetelah)}.`;
      if (code === "BAGIAN_TIDAK_TERSEDIA") return "Proses unduhan ini sudah tidak berlaku (dimulai ulang di tab lain atau masa berlakunya habis). Klik Download ZIP lagi.";
      if (code === "BATAS_INVENTARIS" && e.pesan) return e.pesan;
      if (["BATAS_ZIP", "BATAS_ENTRI_ZIP"].includes(code)) return `ZIP ${kanwilNama} melampaui batas satu file ZIP (4 GB atau 65.000 file). Tidak ada ZIP yang dibuat.`;
      if (["TIMEOUT", "JARINGAN"].includes(code)) return "Koneksi ke server terputus. Periksa jaringan, lalu klik Download ZIP lagi.";
      return `ZIP belum bisa dibuat (kode ${code}). Klik Download ZIP lagi.`;
    }

    rows.forEach(row => {
      row.button.disabled = false;
      row.button.addEventListener("click", () => download(row));
    });
    message.textContent = rows.length ? "Pilih Kanwil, lalu klik Download ZIP." : "Belum ada Kanwil.";

    async function download(row) {
      if (busy) return;
      setBusy(true);
      release();
      rows.forEach(r => { if (r !== row && r.status.dataset.aktif) { r.status.textContent = ""; delete r.status.dataset.aktif; } });
      row.status.dataset.aktif = "1";
      const top = `KANWIL-${safe(row.nama, 40)}`;
      const progress = (text) => { row.status.textContent = ` ${text}`; message.textContent = `${row.nama}: ${text}`; };
      let job;
      try {
        progress("menyiapkan daftar formulir…");
        const body = new FormData(form);
        body.set("wilayah", row.wilayah);
        // A busy answer (another tab still streaming) is waited out; the server supersedes older inventories.
        job = await retry(() => requestJson(form.action, {body}));
        if (String(job.cakupan?.kanwil?.id) !== row.wilayah) throw new Kegagalan("INVENTARIS_TIDAK_COCOK", false, true);
        const hasil = await assemble(job, top, progress);
        const lengkap = hasil.summary.hasil === "LENGKAP";
        const filename = `${top}${lengkap ? "" : "-TIDAK-LENGKAP"}.zip`;
        zipUrl = URL.createObjectURL(hasil.blob);
        zipRow = row;
        row.link.href = zipUrl;
        row.link.download = filename;
        const zipInfo = {sha256_zip: hasil.sha256, byte_zip: String(hasil.blob.size)};
        const angka = `${job.jumlah - hasil.summary.jawaban_gagal}/${job.jumlah} formulir · ` +
          `${job.jumlah_file - hasil.summary.file_gagal}/${job.jumlah_file} lampiran/PDF · ${mb(hasil.blob.size)}`;
        if (lengkap) {
          // Standard browser download of the single finished ZIP; the browser chooses the folder (normally Downloads).
          const link = document.createElement("a");
          link.href = zipUrl;
          link.download = filename;
          link.hidden = true;
          document.body.append(link);
          link.click();
          link.remove();
          row.link.textContent = "Simpan ZIP lagi";
          row.link.hidden = false;
          progress(`LENGKAP · ${angka} · diserahkan ke browser (${new Date().toLocaleTimeString("id-ID")}) sebagai ${filename}` +
            ` · SHA-256 ${hasil.sha256}`);
          message.textContent = `${filename} (${mb(hasil.blob.size)}) diserahkan ke browser untuk diunduh. Halaman ini tidak dapat ` +
            "memastikan file sudah tersimpan: periksa folder unduhan. Jika tidak muncul, klik Simpan ZIP lagi.";
          await report(job, 0, hasil.summary, {unduhan: "DISERAHKAN", ...zipInfo}).catch(() => {});
        } else {
          // Never present an incomplete archive as the Kanwil ZIP: no automatic download, distinct file name.
          row.link.textContent = "Simpan ZIP TIDAK LENGKAP";
          row.link.hidden = false;
          row.button.textContent = "Coba lagi";
          progress(`TIDAK LENGKAP · ${angka} · ${hasil.gagal.length} item gagal: ${hasil.gagal.slice(0, 3).join("; ")}` +
            `${hasil.gagal.length > 3 ? "; …" : ""}`);
          message.textContent = `ZIP ${row.nama} TIDAK LENGKAP dan tidak diunduh otomatis. Klik Coba lagi, atau simpan ZIP ` +
            "tidak lengkap (daftar item yang gagal ada di RINGKASAN-UNDUHAN.txt di dalamnya).";
          await report(job, 0, hasil.summary, zipInfo).catch(() => {});
        }
      } catch (e) {
        progress(`gagal: ${explain(e, row.nama)}`);
        row.button.textContent = "Coba lagi";
        if (job && !e.stop) {
          await report(job, 0, {hasil: "GAGAL", jawaban_gagal: job.jumlah, file_gagal: job.jumlah_file}).catch(() => {});
        }
      } finally {
        setBusy(false);
      }
    }

    async function assemble(job, top, progress) {
      const occurred = new Date().toISOString();
      const digest = new Sha256();
      const archive = new Paket({limit: maxZip, spill: 8 * MIB, digest});
      const fatal = (e) => e.stop || e.busy || !(e instanceof Kegagalan) || quotaCodes.has(e.message)
        || ["BATAS_ZIP", "BATAS_ENTRI_ZIP", "PATH_ZIP_TIDAK_VALID", "INVENTARIS_TIDAK_COCOK"].includes(e.message);
      // Folder per Kantor Cabang from master data, so every KC of the Kanwil is present (also empty ones).
      archive.add(top, "", {directory: true});
      const kcFolder = new Map();
      const taken = new Set(["kc-belum-terpetakan"]);
      for (const k of job.cakupan.kantor) {
        let name = `KC-${safe(k.nama, 30)}`;
        if (taken.has(name.toLowerCase())) name = `${name}-${k.id}`;
        taken.add(name.toLowerCase());
        kcFolder.set(k.id, name);
        archive.add(`${top}/${name}`, "", {directory: true});
      }
      if (job.cakupan.belum_terpetakan) archive.add(`${top}/KC-BELUM-TERPETAKAN`, "", {directory: true});
      const folder = (m) => `${top}/${kcFolder.get(m.kantor_id) || "KC-BELUM-TERPETAKAN"}/` +
        `${safe(m.kategori, 12)}-${safe(m.nama, 30)}-ID-${safe(m.id, 36)}${m.nomor > 1 ? `-PENGAJUAN-${m.nomor}` : ""}`;
      const filePath = (f) => {
        const prefix = f.jenis === "formulir" ? "PDF-RESMI" : f.jenis === "ttd" ? "PDF-BERTANDA-TANGAN" : "Dokumen";
        const location = f.jenis === "dokumen" ? "LAMPIRAN/" : "";
        return `${folder(f.anggota)}/${location}${prefix}-${f.id}-${safe(f.nama.replace(/\.[^.]*$/, ""), 20)}.${f.ext || "bin"}`;
      };
      const total = job.jumlah + job.jumlah_file;
      const lampiranPdf = new Set(["TERGABUNG", "TIDAK_ADA", "TERPISAH"]);
      let done = 0;
      const tick = (text) => progress(`${text} · ${++done}/${total} item · ZIP ${mb(archive.size)}`);
      const members = [];
      const docs = [];
      const again = [];

      async function addPdf(m, item) {
        const pdf = await retry(() => requestBytes(m.url, {limit: 4 * MIB, type: "application/pdf", pdf: true}));
        const status = Object.hasOwn(STATUS, pdf.status) ? STATUS[pdf.status] : undefined;
        const sha = await hash(pdf.bytes);
        if (!status || !pdf.bytes.length || sha !== pdf.digest || !lampiranPdf.has(pdf.lampiran)) throw new Kegagalan("PDF_TIDAK_VALID");
        // Export PDF rendered with the submission's original generator and template (same as the individual export).
        const path = `${folder(m)}/FORMULIR-${status}.pdf`;
        archive.add(path, pdf.bytes);
        Object.assign(item, {path, sha256: sha, status_dibaca: pdf.status, lampiran_pdf: pdf.lampiran,
          catatan_pdf: pdf.catatan, hasil: "OK", galat: undefined});
      }
      async function addFile(f, doc) {
        if (f.galat || !Number.isSafeInteger(f.byte) || f.byte < 1 || f.byte > maxFile) throw new Kegagalan(f.galat || "BATAS_FILE");
        const raw = await retry(() => requestBytes(f.url, {size: f.byte, type: "application/octet-stream"}));
        const sha = await hash(raw);
        if (f.sha256 && sha !== f.sha256) throw new Kegagalan("HASH_TIDAK_COCOK");
        const path = filePath(f);
        archive.add(path, raw);
        Object.assign(doc, {path, hasil: "OK", byte: raw.byteLength, sha256: sha, galat: undefined,
          verifikasi: f.sha256 ? "COCOK_DENGAN_HASH_SUMBER" : "HASH_EKSPOR_TANPA_HASH_SUMBER"});
      }
      async function attempt(task, record, source, kind) {
        try {
          await task(source, record);
        } catch (e) {
          if (fatal(e)) throw e;
          record.galat = e.galat || e.message;
          if (e.retry) again.push({task, record, source, kind});  // transient: one more round at the end
        }
      }

      for (const part of job.bagian) {
        const data = await retry(() => requestJson(part.url));
        if (data.anggota.length !== part.jumlah || data.lampiran.length !== part.jumlah_file) throw new Kegagalan("INVENTARIS_TIDAK_COCOK");
        for (const m of data.anggota) {
          const {url, ...record} = m;
          const item = {...record, hasil: "GAGAL"};
          if (m.galat) item.galat = m.galat;
          else await attempt(addPdf, item, m, "pdf");
          members.push(item);
          tick("membuat PDF formulir");
        }
        for (const f of data.lampiran) {
          const doc = {pengajuan: id(f.anggota), id: f.id, jenis: f.jenis, tipe: f.tipe, current: f.current, nama_asli: f.nama,
            byte_sumber: f.byte, sha256_sumber: f.sha256 || null, hasil: "GAGAL", ...(f.galat ? {galat: f.galat} : {})};
          if (f.galat || !f.url) doc.galat = f.galat || "CAKUPAN_BERUBAH";
          else await attempt(addFile, doc, f, "file");
          docs.push(doc);
          tick("mengambil lampiran");
        }
      }
      if (again.length) {
        progress(`mengulang ${again.length} item yang terputus…`);
        await pause(3000);
        for (const {task, record, source} of again.splice(0)) await attempt(task, record, source);
      }
      if (new Set(members.map(id)).size !== members.length || members.length !== job.jumlah || docs.length !== job.jumlah_file) {
        throw new Kegagalan("INVENTARIS_TIDAK_COCOK");
      }
      const summary = {jawaban_gagal: members.filter(m => m.hasil !== "OK").length,
        file_gagal: docs.filter(d => d.hasil !== "OK").length};
      summary.hasil = summary.jawaban_gagal || summary.file_gagal ? "PARSIAL" : "LENGKAP";
      const gagal = [
        ...members.filter(m => m.hasil !== "OK").map(m => `PDF formulir ${m.nama} (ID ${m.id}): ${m.galat}`),
        ...docs.filter(d => d.hasil !== "OK").map(d => `Lampiran ${d.nama_asli || d.id} (${d.pengajuan}): ${d.galat}`),
      ];
      const terpisah = members.filter(m => m.hasil === "OK" && m.lampiran_pdf === "TERPISAH");
      progress("menutup ZIP…");
      const recap = encoder.encode(csv(members));
      archive.add(`${top}/RINGKASAN-UNDUHAN.txt`, [
        `${job.cakupan.kanwil.nama} · ${summary.hasil === "LENGKAP" ? "LENGKAP" : "TIDAK LENGKAP"}`,
        document.querySelector("#ekspor-periode").textContent.trim(),
        `Formulir: ${job.jumlah - summary.jawaban_gagal}/${job.jumlah} PDF formulir (template Export PDF asli aplikasi).`,
        `Lampiran asli, PDF resmi, dan PDF bertanda tangan: ${job.jumlah_file - summary.file_gagal}/${job.jumlah_file}.`,
        `Kantor Cabang: ${job.cakupan.kantor.length} folder.` +
          (job.cakupan.belum_terpetakan ? ` ${job.cakupan.belum_terpetakan} pengajuan tanpa cabang valid ada di KC-BELUM-TERPETAKAN.` : ""),
        `${job.cakupan.dihapus} draft yang dihapus tidak disertakan.`,
        "Setiap file diperiksa jumlah byte dan SHA-256-nya terhadap data tersimpan; hasil per file ada di MANIFEST.json.",
        "PDF formulir memakai generator Export PDF yang sama dengan export individual dan berisi seluruh jawaban yang " +
          "tersimpan saat pengajuan dibaca, termasuk Draft. Jawaban yang belum diisi dibiarkan kosong; tanda tangan tidak dibuat.",
        ...(terpisah.length ? ["", "PDF FORMULIR TANPA LAMPIRAN TERGABUNG (lampiran asli tetap ada di folder LAMPIRAN):",
          ...terpisah.map(m => `${m.nama} (ID ${m.id})`)] : []),
        ...(gagal.length ? ["", "ITEM YANG GAGAL:", ...gagal] : []),
      ].join("\r\n"));
      archive.add(`${top}/REKAP-FORMULIR.csv`, recap);
      archive.add(`${top}/MANIFEST.json`, json({versi: 3, jenis: "ZIP_PER_KANWIL", kanwil: job.cakupan.kanwil,
        id_ekspor: job.id, filter: job.filter, waktu_inventaris: job.waktu_inventaris, waktu_ekspor: occurred,
        snapshot_atomik_isi: false, jumlah_pengajuan: job.jumlah, jumlah_file: job.jumlah_file, ...summary,
        sha256_csv: await hash(recap), kantor_cabang: job.cakupan.kantor, pengajuan: members, dokumen: docs}));
      const blob = archive.finish();
      return {blob, sha256: digest.hex(), summary, gagal};
    }

    window.addEventListener("pagehide", release);
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Download Semua Pengajuan (filtered national export): bounded parts, built and saved one by one.
  // ---------------------------------------------------------------------------------------------------------------
  function filtered() {
    const list = document.querySelector("#ekspor-bagian");
    const save = document.querySelector("#ekspor-simpan");
    const index = document.querySelector("#ekspor-indeks");
    const overview = document.querySelector("#ekspor-rekap");
    const submit = form.querySelector("button[type=submit]");
    let busy = false;
    let job;
    let result;
    let activeUrl;
    let indexUrl;
    submit.disabled = false;
    message.textContent = "Pilih cakupan dan siapkan inventaris.";

    const folder = (m) => `KANWIL-${safe(m.kanwil)}-${m.wilayah_id}/CABANG-${safe(m.cabang)}-${m.kantor_id ?? 0}/` +
      `F-${safe(m.nama)}-${safe(m.sumber)}-${safe(m.id, 36)}`;
    function filePath(f) {
      const prefix = f.jenis === "formulir" ? "Formulir" : f.jenis === "ttd" ? "Bertanda-Tangan" : "Dokumen";
      const ext = ["pdf", "jpg", "png", "xlsx"].includes(f.ext) ? f.ext : "bin";
      return `${folder(f.anggota)}/Lampiran/${prefix}-${f.id}-${safe(f.nama.replace(/\.[^.]*$/, ""), 28)}.${ext}`;
    }
    function clearArchive() {
      if (activeUrl) URL.revokeObjectURL(activeUrl);
      activeUrl = undefined;
      save.removeAttribute("href");
      save.hidden = true;
    }
    function setBusy(value) {
      busy = value;
      submit.disabled = value;
      list.querySelectorAll("button").forEach(node => { node.disabled = value; });
      index.disabled = value;
      overview.disabled = value;
    }
    const namedPart = (part) => `PLKK-Nasional-${job.waktu_inventaris.slice(0, 10)}-${job.id.slice(0, 8)}-K${part.wilayah_id}` +
      `-bagian-${String(part.nomor).padStart(3, "0")}`;
    function statusSummary() {
      const summaries = job.bagian.map(b => result.get(b.nomor));
      const complete = summaries.filter(b => b?.hasil === "LENGKAP").length;
      const partial = summaries.filter(b => ["PARSIAL", "GAGAL"].includes(b?.hasil)).length;
      return `${complete}/${job.bagian.length} bagian lengkap; ${partial} parsial/gagal. Lengkap berarti ZIP dapat disimpan, bukan konfirmasi tersimpan.`;
    }

    async function assemble(part, progress) {
      const summary = {hasil: "GAGAL", jawaban_gagal: part.jumlah, file_gagal: part.jumlah_file};
      const occurred = new Date().toISOString();
      const fatal = (e) => e.stop || !(e instanceof Kegagalan) || ["BATAS_ZIP", "PATH_ZIP_TIDAK_VALID"].includes(e.message);
      const data = await retry(() => requestJson(part.url));
      if (data.anggota.length !== part.jumlah || data.lampiran.length !== part.jumlah_file) throw new Kegagalan("INVENTARIS_TIDAK_COCOK");
      const archive = new Paket();
      const members = [];
      const docs = [];
      for (const m of data.anggota) {
        const {url, ...record} = m;
        const path = folder(m);
        const item = {...record, hasil: "GAGAL"};
        try {
          if (m.galat) throw new Kegagalan(m.galat);
          const frame = await retry(() => requestBytes(url, {limit: 1536 * 1024 + 64, framed: true}));
          const raw = frame.bytes;
          const marker = encoder.encode(',\"riwayat_snapshot_pdf\":');
          if (!/^[1-9][0-9]*$/.test(frame.panjang || "")) throw new Kegagalan("RIWAYAT_SNAPSHOT_TIDAK_VALID");
          const batas = Number(frame.panjang);
          if (!Number.isSafeInteger(batas) || batas > 512 * 1024 || batas + marker.length >= raw.length ||
              raw[0] !== 123 || raw[raw.length - 1] !== 125 ||
              !marker.every((byte, i) => raw[batas + i] === byte)) throw new Kegagalan("RIWAYAT_SNAPSHOT_TIDAK_VALID");
          let jawab, riwayat, answer, history;
          try {
            jawab = decoder.decode(raw.subarray(0, batas)) + "}";
            riwayat = decoder.decode(raw.subarray(batas + marker.length, raw.length - 1));
            answer = JSON.parse(jawab);
            history = JSON.parse(riwayat);
          } catch (_) { throw new Kegagalan("RIWAYAT_SNAPSHOT_TIDAK_VALID"); }
          if (!answer || typeof answer !== "object" || !answer.pengajuan || id(answer.pengajuan) !== id(m)) throw new Kegagalan("ANGGOTA_TIDAK_COCOK", false, true);
          if (!history || !["TERSEDIA", "TIDAK_TERSEDIA", "PARSIAL"].includes(history.status) || !Array.isArray(history.versi)) throw new Kegagalan("RIWAYAT_SNAPSHOT_TIDAK_VALID");
          const jawabBytes = encoder.encode(jawab);
          const reportHtml = encoder.encode(html(jawab));
          const snapshotBytes = history.versi.length ? encoder.encode(riwayat) : null;
          if (reportHtml.length + jawabBytes.length + (snapshotBytes?.length || 0) > 5 * MIB) {
            throw new Kegagalan("BATAS_RINGKASAN");
          }
          archive.add(`${path}/Jawaban.json`, jawabBytes);
          archive.add(`${path}/Ringkasan.html`, reportHtml);
          const snap = {status: history.status, jumlah_versi: history.versi.length};
          if (snapshotBytes) {
            snap.path = `${path}/Snapshot-PDF.json`;
            archive.add(snap.path, snapshotBytes);
            snap.sha256 = await hash(snapshotBytes);
          }
          const parsial = history.status === "PARSIAL";
          Object.assign(item, {hasil: parsial ? "PARSIAL" : "OK", sha256_jawaban: await hash(jawabBytes),
            sha256_ringkasan: await hash(reportHtml), snapshot_pdf: snap,
            dibaca_pada: answer.dibaca_pada, status_dibaca: answer.pengajuan.status, berubah: answer.berubah_sejak_inventaris});
          if (parsial) item.galat = "RIWAYAT_SNAPSHOT_PARSIAL";
          else summary.jawaban_gagal--;
        } catch (e) {
          if (fatal(e)) throw e;
          item.galat = e.message;
        }
        members.push(item);
      }
      let kuotaRequestHabis;
      let kuotaDitolak;
      for (const f of data.lampiran) {
        const path = filePath(f);
        const doc = {pengajuan: id(f.anggota), bagian_jawaban: f.bagian_jawaban, id: f.id, jenis: f.jenis, tipe: f.tipe, current: f.current,
          nama_asli: f.nama, byte_sumber: f.byte, sha256_sumber: f.sha256 || null, hasil: "GAGAL"};
        try {
          if (f.galat || !Number.isSafeInteger(f.byte) || f.byte < 1 || f.byte > maxFile) throw new Kegagalan(f.galat || "BATAS_FILE");
          if (kuotaRequestHabis) throw kuotaRequestHabis;
          const raw = await retry(() => requestBytes(f.url, {size: f.byte, type: "application/octet-stream"}));
          const digest = await hash(raw);
          if (f.sha256 && digest !== f.sha256) throw new Kegagalan("HASH_TIDAK_COCOK");
          archive.add(path, raw);
          Object.assign(doc, {path, hasil: "OK", byte: raw.byteLength, sha256: digest,
            verifikasi: f.sha256 ? "COCOK_DENGAN_HASH_SUMBER" : "HASH_EKSPOR_TANPA_HASH_SUMBER"});
          summary.file_gagal--;
        } catch (e) {
          if (fatal(e)) throw e;
          doc.galat = e.message;
          if (quotaCodes.has(e.message)) {
            kuotaDitolak = e;
            if (e.message.startsWith("KUOTA_REQUEST_")) kuotaRequestHabis = e;
            doc.kuota_tersedia_setelah = e.tersediaSetelah;
          }
        }
        docs.push(doc);
        progress(`Bagian ${part.nomor}: ${docs.length}/${data.lampiran.length} lampiran diperiksa.`);
      }
      summary.hasil = summary.jawaban_gagal || summary.file_gagal ? "PARSIAL" : "LENGKAP";
      const recap = encoder.encode(csv(members));
      const manifest = {versi: 1, id_ekspor: job.id, bagian: part.nomor, jumlah_bagian: job.bagian.length,
        wilayah_id: part.wilayah_id, filter: job.filter, waktu_inventaris: job.waktu_inventaris, waktu_ekspor: occurred,
        snapshot_atomik_isi: false, jumlah_pengajuan: part.jumlah, jumlah_file: part.jumlah_file,
        ...summary, sha256_csv: await hash(recap), pengajuan: members, dokumen: docs};
      archive.add("Rekap-Seluruh-Pengajuan.csv", recap);
      archive.add("MANIFEST.json", json(manifest));
      archive.add("BACA-SAYA.txt", "DATA SENSITIF. Teks bebas mungkin mengandung rahasia yang pernah diketik pengguna. Simpan pada perangkat yang disetujui.\n" +
        `Bagian ${part.nomor}/${job.bagian.length}. Status ${summary.hasil}. Periksa MANIFEST.json dan manifest induk.\n` +
        "Rekap menghitung tiap pengajuan sekali. Bagian lanjutan dapat hanya berisi lampiran; bagian jawaban dicatat di manifest.\n" +
        "Isi dibaca bertahap; bukan snapshot atomik. Nama asli dokumen ada di manifest. Jangan menjalankan lampiran yang tidak dipercaya.\n");
      const blob = archive.finish();
      const digestZip = await hash(await blob.arrayBuffer());
      const filename = `${namedPart(part)}${summary.hasil === "PARSIAL" ? "-PARSIAL" : ""}.zip`;
      return {blob, filename, summary, members, docs, occurred, digestZip, kuotaDitolak};
    }

    async function build(part, label, button) {
      if (busy) return;
      setBusy(true);
      clearArchive();
      const prior = result.get(part.nomor);
      const occurred = new Date().toISOString();
      label.textContent = " sedang diproses…";
      message.textContent = `Menyiapkan bagian ${part.nomor}…`;
      try {
        const {blob, filename, summary, members, docs, digestZip, kuotaDitolak} = await assemble(part, text => { message.textContent = text; });
        await report(job, part.nomor, summary);
        result.set(part.nomor, {...summary, nama: filename, byte: blob.size, sha256: digestZip, waktu_ekspor: occurred,
          pengajuan: members.map(m => ({sumber: m.sumber, id: m.id, hasil: m.hasil, galat: m.galat})),
          dokumen: docs.map(d => ({pengajuan: d.pengajuan, jenis: d.jenis, id: d.id, hasil: d.hasil, galat: d.galat, sha256: d.sha256}))});
        activeUrl = URL.createObjectURL(blob);
        save.href = activeUrl;
        save.download = filename;
        save.textContent = `Simpan ZIP bagian ${part.nomor}${filename.endsWith("-PARSIAL.zip") ? " (PARSIAL)" : ""}`;
        save.hidden = false;
        label.textContent = ` ${summary.hasil}: ${summary.jawaban_gagal} jawaban dan ${summary.file_gagal} file gagal.`;
        message.textContent = statusSummary() + (kuotaDitolak ? (kuotaDitolak.message.endsWith("_INVENTARIS")
          ? " Kuota inventaris tercapai. Buat inventaris baru jika kuota akun masih tersedia."
          : ` Kuota akun tercapai; coba lagi setelah ${new Date(kuotaDitolak.tersediaSetelah).toLocaleString("id-ID")}.`) : "");
      } catch (e) {
        const failed = {hasil: "GAGAL", jawaban_gagal: part.jumlah, file_gagal: part.jumlah_file, waktu_ekspor: occurred,
          galat: e instanceof Kegagalan ? e.message : "PEMBUATAN_PAKET_GAGAL"};
        if (!prior) result.set(part.nomor, failed);
        await report(job, part.nomor, failed).catch(() => {});
        label.textContent = ` GAGAL (${failed.galat}).${prior ? " Hasil percobaan sebelumnya masih tercatat di indeks." : ""}`;
        message.textContent = `${label.textContent} ${statusSummary()}`;
      } finally {
        button.textContent = `Buat ulang bagian ${part.nomor}`;
        setBusy(false);
      }
    }

    const region = form.elements.wilayah;
    const branch = form.elements.kantor;
    function filterBranches() {
      const name = region.selectedOptions[0].textContent;
      for (const group of branch.querySelectorAll("optgroup")) {
        group.disabled = !region.value || group.label !== name;
        group.hidden = group.disabled;
      }
      if (branch.selectedOptions[0]?.parentElement.disabled) branch.value = "";
    }
    region.addEventListener("change", filterBranches);
    filterBranches();

    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (busy) return;
      const body = new FormData(form);
      setBusy(true);
      clearArchive();
      if (indexUrl) URL.revokeObjectURL(indexUrl);
      list.replaceChildren();
      index.hidden = true;
      overview.hidden = true;
      job = undefined;
      try {
        job = await requestJson(form.action, {body});
        result = new Map();
        const pra = job.pra_operasional;
        const tanggal = pra.disertakan
          ? `termasuk ${pra.jumlah} pengajuan sebelum 11 November 2026 (data pengujian awal)`
          : `${pra.jumlah} pengajuan sebelum 11 November 2026 (data pengujian awal) dikecualikan`;
        message.textContent = `${job.jumlah} pengajuan (${tanggal}), ${job.jumlah_file} file; perkiraan ${job.estimasi_byte_file.toLocaleString("id-ID")} byte lampiran yang berada dalam batas. ${statusSummary()}`;
        index.hidden = false;
        overview.hidden = false;
        for (const part of job.bagian) {
          const row = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = `Buat ZIP bagian ${part.nomor}`;
          const label = document.createElement("span");
          label.textContent = " belum diproses.";
          row.append(button, ` Kanwil ${part.wilayah_id}: ${part.jumlah} pengajuan, ${part.jumlah_file} file;`, label);
          button.addEventListener("click", () => build(part, label, button));
          list.append(row);
        }
      } catch (e) {
        message.textContent = `Inventaris gagal (${e.message}). Periksa sesi dan filter, lalu coba lagi.`;
      } finally { setBusy(false); }
    });

    const masterColumns = ["sumber", "id", "bagian_jawaban", "wilayah_id", "kantor_id", "kategori", "status", "periode", "nomor"];
    index.addEventListener("click", () => {
      if (!job || busy) return;
      const {bagian, anggota, ...summary} = job;
      const data = {...summary, versi: 1, dicatat_pada: new Date().toISOString(), snapshot_atomik_isi: false,
        pengajuan_inventaris: anggota.map(row => Object.fromEntries(masterColumns.map((k, i) => [k, row[i]]))),
        bagian: bagian.map(({url, ...b}) => ({...b, ...(result.get(b.nomor) || {hasil: "BELUM_DIPROSES"})})),
        lengkap: bagian.every(b => result.get(b.nomor)?.hasil === "LENGKAP")};
      downloadIndex(json(data), "application/json", "indeks.json");
    });
    overview.addEventListener("click", () => {
      if (!job || busy) return;
      const recap = "﻿" + [masterColumns.join(","), ...job.anggota.map(row => row.map(csvCell).join(","))].join("\r\n") + "\r\n";
      downloadIndex(recap, "text/csv;charset=utf-8", "rekap-induk.csv");
    });
    function downloadIndex(data, type, suffix) {
      if (indexUrl) URL.revokeObjectURL(indexUrl);
      indexUrl = URL.createObjectURL(new Blob([data], {type}));
      const link = document.createElement("a");
      link.href = indexUrl;
      link.download = `PLKK-Nasional-${job.waktu_inventaris.slice(0, 10)}-${job.id.slice(0, 8)}-${suffix}`;
      link.click();
    }
    window.addEventListener("pagehide", () => {
      clearArchive();
      if (indexUrl) URL.revokeObjectURL(indexUrl);
    });
  }
})();
