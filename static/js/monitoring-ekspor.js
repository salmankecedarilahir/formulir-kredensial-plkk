/* global fflate */
/* All payloads are held in memory for the selected bounded part only. No client-side persistence. */
(() => {
  "use strict";
  const form = document.querySelector("#ekspor-form");
  const message = document.querySelector("#ekspor-pesan");
  const list = document.querySelector("#ekspor-bagian");
  const save = document.querySelector("#ekspor-simpan");
  const index = document.querySelector("#ekspor-indeks");
  const overview = document.querySelector("#ekspor-rekap");
  const salinan = form.dataset.salinan === "true";
  const root = "DOWNLOAD-SEMUA-FORMULIR-PLKK";
  const maxZip = Number(form.dataset.maxZip);
  const maxFile = Number(form.dataset.maxFile);
  const encoder = new TextEncoder();
  const decoder = new TextDecoder("utf-8", {fatal: true});
  let busy = false;
  let job;
  let result;
  let activeUrl;
  let indexUrl;
  let directory;
  let pendingPart;
  let advanceTimer;
  const submit = form.querySelector("button[type=submit]");
  if (!window.crypto?.subtle || !window.fflate || !window.AbortSignal?.timeout) return;
  submit.disabled = false;
  message.textContent = salinan ? "Siap menyiapkan unduhan." : "Pilih cakupan dan siapkan inventaris.";

  const csrf = () => form.elements.csrfmiddlewaretoken.value;
  const id = (m) => `${m.sumber}:${m.id}`;
  const safe = (value, length = 26) => String(value ?? "").normalize("NFKD")
    .replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^[-_]+|[-_]+$/g, "").slice(0, length) || "tanpa-nama";
  const kanwilFolder = (id, nama) => `${root}/KANWIL-${safe(nama, 22)}-${id}`;
  const folder = (m) => salinan
    ? `${kanwilFolder(m.wilayah_id, m.kanwil)}/${m.kantor_id == null
      ? "PENGECUALIAN-CABANG" : `KC-${safe(m.cabang, 22)}-${m.kantor_id}`}/${safe(m.kategori, 12)}-${safe(m.nama, 18)}-ID-${safe(m.id, 36)}`
    : `KANWIL-${safe(m.kanwil)}-${m.wilayah_id}/CABANG-${safe(m.cabang)}-${m.kantor_id ?? 0}/` +
    `F-${safe(m.nama)}-${safe(m.sumber)}-${safe(m.id, 36)}`;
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
    if (/^[\t\r\n]/.test(s) || /^[=+\-@]/.test(s.normalize("NFKC").replace(/^[\s\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2060-\u206f]+/, ""))) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  }
  const csv = (rows) => "\uFEFF" + [columns.join(","), ...rows.map(m => columns.map(col => csvCell(m[col])).join(","))].join("\r\n") + "\r\n";
  const json = (value) => JSON.stringify(value, null, 2);
  const pause = (ms) => new Promise(resolve => setTimeout(resolve, ms));
  const hash = async (data) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
    byte => byte.toString(16).padStart(2, "0")).join("");

  class Kegagalan extends Error {
    constructor(code, retry = false, stop = false) { super(code); this.retry = retry; this.stop = stop; }
  }
  const quotaCodes = new Set(["KUOTA_REQUEST_AKUN", "KUOTA_BYTE_AKUN", "KUOTA_REQUEST_INVENTARIS", "KUOTA_BYTE_INVENTARIS"]);
  async function requestBytes(path, {size, limit, body, type = "application/json", timeout = 50000, framed = false, pdf = false}) {
    const url = new URL(path, location.href);
    if (url.origin !== location.origin) throw new Kegagalan("URL_TIDAK_SAH", false, true);
    let response;
    try {
      response = await fetch(url, {method: body ? "POST" : "GET", body, credentials: "same-origin", mode: "same-origin",
        redirect: "manual", cache: "no-store", signal: AbortSignal.timeout(timeout),
        headers: body ? {"X-CSRFToken": csrf()} : undefined});
    } catch (e) {
      throw new Kegagalan(e.name === "TimeoutError" ? "TIMEOUT" : "JARINGAN", true);
    }
    if (response.type === "opaqueredirect" || [401, 403].includes(response.status)) {
      await response.body?.cancel();
      throw new Kegagalan("SESI_ATAU_IZIN", false, true);
    }
    if (!response.ok) {
      if (response.status === 429 && response.headers.has("Retry-After")) {
        const info = await response.json().catch(() => ({}));
        if (quotaCodes.has(info.galat)) {
          const error = new Kegagalan(info.galat);
          error.tersediaSetelah = info.tersedia_setelah;
          throw error;
        }
      }
      await response.body?.cancel();
      throw new Kegagalan(`HTTP_${response.status}`, response.status >= 500 || response.status === 429);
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
        status: response.headers.get("X-Ekspor-Status")};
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
    try { return await action(); }
    catch (e) {
      if (!e.retry) throw e;
      await pause(600);
      return action();
    }
  }

  class Paket {
    constructor() {
      this.chunks = [];
      this.paths = new Set();
      this.size = 0;
      this.zip = new fflate.Zip((error, bytes) => {
        if (error) throw error;
        this.size += bytes.byteLength;
        if (this.size > maxZip) throw new Kegagalan("BATAS_ZIP");
        this.chunks.push(bytes);
      });
    }
    add(path, bytes, {directory = false} = {}) {
      const normalized = path.toLowerCase();
      if (this.paths.has(normalized) || !path.split("/").every(s => /^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9]+)?$/.test(s))) {
        throw new Kegagalan("PATH_ZIP_TIDAK_VALID");
      }
      this.paths.add(normalized);
      const entry = new fflate.ZipPassThrough(directory ? path + "/" : path);
      this.zip.add(entry);
      entry.push(typeof bytes === "string" ? encoder.encode(bytes) : bytes, true);
    }
    finish() {
      this.zip.end();
      const blob = new Blob(this.chunks, {type: "application/zip"});
      this.chunks.length = 0;
      return blob;
    }
  }

  function clearArchive() {
    clearTimeout(advanceTimer);
    pendingPart = undefined;
    if (activeUrl) URL.revokeObjectURL(activeUrl);
    activeUrl = undefined;
    save.removeAttribute("href");
    save.hidden = true;
  }
  function setBusy(value) {
    busy = value;
    submit.disabled = value;
    list.querySelectorAll("button").forEach(node => { node.disabled = value; });
    if (index) index.disabled = value;
    if (overview) overview.disabled = value;
  }
  function namedPart(part) {
    if (salinan) {
      const base = `${root}-${job.waktu_inventaris.slice(0, 10)}-${job.id.slice(0, 8)}`;
      return job.bagian.length === 1 ? base : `${base}-bagian-${String(part.nomor).padStart(3, "0")}`;
    }
    return `PLKK-Nasional-${job.waktu_inventaris.slice(0, 10)}-${job.id.slice(0, 8)}-K${part.wilayah_id}-bagian-${String(part.nomor).padStart(3, "0")}`;
  }
  function statusSummary() {
    const summaries = job.bagian.map(b => result.get(b.nomor));
    const complete = summaries.filter(b => b?.hasil === "LENGKAP").length;
    const partial = summaries.filter(b => ["PARSIAL", "GAGAL"].includes(b?.hasil)).length;
    if (salinan) {
      return `${complete + partial}/${job.bagian.length} bagian diproses. ${complete} lengkap, ${partial} parsial atau gagal.`;
    }
    return `${complete}/${job.bagian.length} bagian lengkap; ${partial} parsial/gagal. Lengkap berarti ZIP dapat disimpan, bukan konfirmasi tersimpan.`;
  }
  async function report(part, summary) {
    const body = new URLSearchParams({job: job.id, bagian: part.nomor, hasil: summary.hasil,
      jawaban_gagal: summary.jawaban_gagal + 1, file_gagal: summary.file_gagal + 1});
    await requestJson(form.dataset.lapor, {body, timeout: 15000});
  }

  async function addPdf(archive, path, member) {
    const pdf = await retry(() => requestBytes(member.url, {
      limit: 4 * 1024 * 1024, type: "application/pdf", pdf: true,
    }));
    const statuses = {DRAFT: "DRAFT", IN_PROGRESS: "SEDANG-DIISI", READY_FOR_EXPORT: "SIAP-EKSPOR-PDF",
      WAITING_SIGNED_DOCUMENT: "MENUNGGU-TANDA-TANGAN", COMPLETED: "SELESAI"};
    const status = Object.hasOwn(statuses, pdf.status) ? statuses[pdf.status] : undefined;
    const digest = await hash(pdf.bytes);
    if (!status || !pdf.bytes.length || digest !== pdf.digest) throw new Kegagalan("PDF_TIDAK_VALID");
    const filename = `${path}/FORMULIR-ISIAN-${status}.pdf`;
    archive.add(filename, pdf.bytes);
    return {path: filename, sha256: digest, status_dibaca: pdf.status, hasil: "OK"};
  }

  function filePath(f) {
    const prefix = f.jenis === "formulir" ? "Formulir" : f.jenis === "ttd" ? "Bertanda-Tangan" : "Dokumen";
    const stem = f.nama.replace(/\.[^.]*$/, "");
    if (salinan) {
      const extension = f.ext || "bin";
      const location = f.jenis === "dokumen" ? "LAMPIRAN/" : "";
      return `${folder(f.anggota)}/${location}${prefix}-${f.id}-${safe(stem, 20)}.${extension}`;
    }
    const ext = ["pdf", "jpg", "png", "xlsx"].includes(f.ext) ? f.ext : "bin";
    return `${folder(f.anggota)}/Lampiran/${prefix}-${f.id}-${safe(stem, 28)}.${ext}`;
  }

  async function savePart(blob, filename, part) {
    if (directory) {
      try {
        const file = await directory.getFileHandle(filename, {create: true});
        const writer = await file.createWritable();
        try {
          await writer.write(blob);
          await writer.close();
        } catch (error) {
          await writer.abort().catch(() => {});
          throw error;
        }
        return;
      } catch (_) {
        directory = undefined;
      }
    }
    activeUrl = URL.createObjectURL(blob);
    save.href = activeUrl;
    save.download = filename;
    const terakhir = part.nomor === job.bagian.length;
    save.textContent = salinan
      ? `Simpan ZIP${job.bagian.length > 1 ? ` bagian ${part.nomor}${terakhir ? "" : " dan lanjutkan"}` : ""}${filename.endsWith("-PARSIAL.zip") ? " (PARSIAL)" : ""}`
      : `Simpan ZIP bagian ${part.nomor}${filename.endsWith("-PARSIAL.zip") ? " (PARSIAL)" : ""}`;
    save.hidden = false;
    if (salinan && !terakhir) pendingPart = part.nomor;
    if (salinan && job.bagian.length === 1) save.click();
  }

  async function build(part, label, button) {
    if (busy) return;
    setBusy(true);
    clearArchive();
    const prior = result.get(part.nomor);
    const summary = {hasil: "GAGAL", jawaban_gagal: part.jumlah, file_gagal: part.jumlah_file};
    const occurred = new Date().toISOString();
    label.textContent = " sedang diproses…";
    message.textContent = salinan ? `Menyiapkan formulir · bagian ${part.nomor}/${job.bagian.length}` : `Menyiapkan bagian ${part.nomor}…`;
    try {
      const data = await retry(() => requestJson(part.url));
      if (data.anggota.length !== part.jumlah || data.lampiran.length !== part.jumlah_file) throw new Kegagalan("INVENTARIS_TIDAK_COCOK");
      const archive = new Paket();
      if (salinan && part.nomor === 1) {
        for (const w of job.cakupan.kanwil) archive.add(kanwilFolder(w.id, w.nama), "", {directory: true});
      }
      const members = [];
      const docs = [];
      for (const m of data.anggota) {
        const {url, ...record} = m;
        const path = folder(m);
        const item = {...record, hasil: "GAGAL"};
        try {
          if (m.galat) throw new Kegagalan(m.galat);
          if (salinan) {
            message.textContent = `Membuat PDF ${members.length + 1}/${part.jumlah} · bagian ${part.nomor}/${job.bagian.length}`;
            Object.assign(item, await addPdf(archive, path, m));
            summary.jawaban_gagal--;
            members.push(item);
            continue;
          }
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
          if (reportHtml.length + jawabBytes.length + (snapshotBytes?.length || 0) > 5 * 1024 * 1024) {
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
          if (e.stop || !(e instanceof Kegagalan) || ["BATAS_ZIP", "PATH_ZIP_TIDAK_VALID"].includes(e.message)) throw e;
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
          if (e.stop || !(e instanceof Kegagalan) || ["BATAS_ZIP", "PATH_ZIP_TIDAK_VALID"].includes(e.message)) throw e;
          doc.galat = e.message;
          if (quotaCodes.has(e.message)) {
            kuotaDitolak = e;
            if (e.message.startsWith("KUOTA_REQUEST_")) kuotaRequestHabis = e;
            doc.kuota_tersedia_setelah = e.tersediaSetelah;
          }
        }
        docs.push(doc);
        message.textContent = salinan
          ? `Mengumpulkan lampiran ${docs.length}/${part.jumlah_file} · bagian ${part.nomor}/${job.bagian.length}`
          : `Bagian ${part.nomor}: ${docs.length}/${data.lampiran.length} lampiran diperiksa.`;
      }
      if (salinan) message.textContent = `Menyusun ZIP · bagian ${part.nomor}/${job.bagian.length}`;
      summary.hasil = summary.jawaban_gagal || summary.file_gagal ? "PARSIAL" : "LENGKAP";
      const recap = encoder.encode(csv(members));
      const manifest = {versi: 1, id_ekspor: job.id, bagian: part.nomor, jumlah_bagian: job.bagian.length,
        wilayah_id: part.wilayah_id, filter: job.filter, waktu_inventaris: job.waktu_inventaris, waktu_ekspor: occurred,
        snapshot_atomik_isi: false, jumlah_pengajuan: part.jumlah, jumlah_file: part.jumlah_file,
        ...summary, sha256_csv: await hash(recap), pengajuan: members, dokumen: docs};
      const reportPath = salinan ? `${root}/RINGKASAN-BAGIAN-${String(part.nomor).padStart(3, "0")}/` : "";
      if (salinan) {
        const gagal = [
          ...members.filter(m => m.hasil !== "OK").map(m => `PDF belum tersedia: ${m.nama} (ID ${m.id}).`),
          ...docs.filter(d => d.hasil !== "OK").map(d => `Lampiran belum tersedia: ${d.nama_asli || `dokumen ${d.id}`} (${d.pengajuan}).`),
        ];
        archive.add(`${reportPath}RINGKASAN.txt`, [
          `Bagian ${part.nomor}/${job.bagian.length} · ${summary.hasil}`,
          document.querySelector("#ekspor-periode").textContent.trim(),
          "PDF salinan berisi isian yang tersimpan saat masing-masing pengajuan dibaca.",
          `${job.cakupan.dihapus} draft yang dihapus dikecualikan.`,
          `${job.cakupan.belum_terpetakan} pengajuan tanpa cabang valid berada di folder pengecualian Kanwil terkait.`,
          `PDF salinan: ${part.jumlah - summary.jawaban_gagal}/${part.jumlah}. File tersimpan: ${part.jumlah_file - summary.file_gagal}/${part.jumlah_file}.`,
          "Sebagian lampiran dapat berada dalam ZIP lanjutan di folder pengajuan yang sama.",
          ...gagal,
        ].join("\n"));
      }
      archive.add(`${reportPath}Rekap-Seluruh-Pengajuan.csv`, recap);
      archive.add(`${reportPath}MANIFEST.json`, json(manifest));
      if (!salinan) archive.add("BACA-SAYA.txt", "DATA SENSITIF. Teks bebas mungkin mengandung rahasia yang pernah diketik pengguna. Simpan pada perangkat yang disetujui.\n" +
        `Bagian ${part.nomor}/${job.bagian.length}. Status ${summary.hasil}. Periksa MANIFEST.json dan manifest induk.\n` +
        "Rekap menghitung tiap pengajuan sekali. Bagian lanjutan dapat hanya berisi lampiran; bagian jawaban dicatat di manifest.\n" +
        "Isi dibaca bertahap; bukan snapshot atomik. Nama asli dokumen ada di manifest. Jangan menjalankan lampiran yang tidak dipercaya.\n");
      const blob = archive.finish();
      const digestZip = await hash(await blob.arrayBuffer());
      await report(part, summary);
      const filename = `${namedPart(part)}${summary.hasil === "PARSIAL" ? "-PARSIAL" : ""}.zip`;
      result.set(part.nomor, {...summary, nama: filename, byte: blob.size, sha256: digestZip, waktu_ekspor: occurred,
        pengajuan: members.map(m => ({sumber: m.sumber, id: m.id, hasil: m.hasil, galat: m.galat})),
        dokumen: docs.map(d => ({pengajuan: d.pengajuan, jenis: d.jenis, id: d.id, hasil: d.hasil, galat: d.galat, sha256: d.sha256}))});
      await savePart(blob, filename, part);
      label.textContent = salinan
        ? ` ${summary.hasil} · ${part.jumlah - summary.jawaban_gagal}/${part.jumlah} PDF · ${part.jumlah_file - summary.file_gagal}/${part.jumlah_file} file`
        : ` ${summary.hasil}: ${summary.jawaban_gagal} jawaban dan ${summary.file_gagal} file gagal.`;
      if (salinan) {
        message.textContent = `${part.nomor === job.bagian.length ? "Selesai menyiapkan unduhan. " : ""}${statusSummary()}${kuotaDitolak ? " Batas unduhan tercapai." : ""}`;
        button.hidden = true;
        return true;
      }
      message.textContent = statusSummary() + (kuotaDitolak ? (kuotaDitolak.message.endsWith("_INVENTARIS")
        ? " Kuota inventaris tercapai. Buat inventaris baru jika kuota akun masih tersedia."
        : ` Kuota akun tercapai; coba lagi setelah ${new Date(kuotaDitolak.tersediaSetelah).toLocaleString("id-ID")}.`) : "");
    } catch (e) {
      const failed = {hasil: "GAGAL", jawaban_gagal: part.jumlah, file_gagal: part.jumlah_file, waktu_ekspor: occurred,
        galat: e instanceof Kegagalan ? e.message : "PEMBUATAN_PAKET_GAGAL"};
      if (!prior) result.set(part.nomor, failed);
      await report(part, failed).catch(() => {});
      if (salinan) {
        label.textContent = " Bagian gagal disiapkan.";
        message.textContent = e.stop ? "Sesi atau izin berubah. Masuk kembali untuk mengunduh."
          : `Bagian ${part.nomor} gagal disiapkan. ${statusSummary()}`;
        button.hidden = !!e.stop;
        return false;
      }
      label.textContent = ` GAGAL (${failed.galat}).${prior ? " Hasil percobaan sebelumnya masih tercatat di indeks." : ""}`;
      message.textContent = `${label.textContent} ${statusSummary()}`;
    } finally {
      button.textContent = salinan ? `Coba lagi bagian ${part.nomor}` : `Buat ulang bagian ${part.nomor}`;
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
  if (!salinan) {
    region.addEventListener("change", filterBranches);
    filterBranches();
  }

  const rows = [];
  async function lanjut(start) {
    for (let i = start; i < rows.length; i++) {
      const {part, label, button} = rows[i];
      if (!await build(part, label, button) || !directory) break;
    }
  }
  save.addEventListener("click", () => {
    if (!salinan || pendingPart == null || busy) return;
    const next = pendingPart;
    pendingPart = undefined;
    // Defer revoking the Blob URL until the browser has queued the user-activated download.
    advanceTimer = setTimeout(() => lanjut(next), 800);
  });

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    const body = new FormData(form);
    setBusy(true);
    clearArchive();
    if (indexUrl) URL.revokeObjectURL(indexUrl);
    list.replaceChildren();
    rows.length = 0;
    if (index) index.hidden = true;
    if (overview) overview.hidden = true;
    job = undefined;
    directory = undefined;
    try {
      if (salinan) {
        message.textContent = "Menyiapkan formulir…";
        // When several ZIPs are expected, a single folder selection avoids blocked automatic downloads.
        if (form.dataset.multi === "true" && typeof window.showDirectoryPicker === "function") {
          directory = await window.showDirectoryPicker({mode: "readwrite"}).catch(() => undefined);
        }
      }
      job = await requestJson(form.action, {body});
      result = new Map();
      if (salinan) {
        for (const part of job.bagian) {
          const row = document.createElement("li");
          const label = document.createElement("span");
          const button = document.createElement("button");
          button.type = "button";
          button.hidden = true;
          button.addEventListener("click", () => lanjut(part.nomor - 1));
          row.append(`Bagian ${part.nomor}`, label, " ", button);
          list.append(row);
          rows.push({part, label, button});
        }
        setBusy(false);
        await lanjut(0);
        return;
      }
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
      message.textContent = salinan ? "Unduhan belum bisa disiapkan. Periksa sesi Anda, lalu coba lagi."
        : `Inventaris gagal (${e.message}). Periksa sesi dan filter, lalu coba lagi.`;
    } finally { setBusy(false); }
  });

  index?.addEventListener("click", () => {
    if (!job || busy) return;
    const {bagian, anggota, ...summary} = job;
    const data = {...summary, versi: 1, dicatat_pada: new Date().toISOString(), snapshot_atomik_isi: false,
      pengajuan_inventaris: anggota.map(row => Object.fromEntries(masterColumns.map((k, i) => [k, row[i]]))),
      bagian: bagian.map(({url, ...b}) => ({...b, ...(result.get(b.nomor) || {hasil: "BELUM_DIPROSES"})})),
      lengkap: bagian.every(b => result.get(b.nomor)?.hasil === "LENGKAP")};
    downloadIndex(json(data), "application/json", "indeks.json");
  });

  const masterColumns = ["sumber", "id", "bagian_jawaban", "wilayah_id", "kantor_id", "kategori", "status", "periode", "nomor"];
  overview?.addEventListener("click", () => {
    if (!job || busy) return;
    const recap = "\uFEFF" + [masterColumns.join(","), ...job.anggota.map(row => row.map(csvCell).join(","))].join("\r\n") + "\r\n";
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
})();
