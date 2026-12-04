#!/usr/bin/env bash
# AUDIT VPS BACA-SAJA untuk persiapan memasang aplikasi PLKK.
#
# Skrip ini HANYA MEMBACA kondisi server: tidak memasang, menghapus, mengubah, memulai/menghentikan/me-restart layanan,
# tidak menyentuh firewall, dan tidak menulis berkas apa pun (keluaran ke layar saja). Tidak membaca isi berkas konfigurasi
# (hanya nama layanan, port, dan baris server_name/listen Nginx), tidak mencetak environment, password, kunci, atau argumen
# proses (yang bisa memuat rahasia): daftar proses memakai nama perintah saja.
#
# Jalankan di VPS (tanpa sudo sudah memberi sebagian besar data):
#     bash audit-readonly.sh                 # sebagian pemeriksaan (firewall, nama proses di port) butuh root
#     bash audit-readonly.sh --sudo          # tambahan pemeriksaan read-only lewat `sudo -n` (tidak meminta password)
# Salin keluarannya ke chat SETELAH Anda membacanya dan memastikan tidak ada yang Anda anggap sensitif.
# Jangan pernah menempelkan password atau private key ke chat; skrip ini memang tidak memintanya.
set -u
export LC_ALL=C

PAKAI_SUDO=""
[ "${1:-}" = "--sudo" ] && PAKAI_SUDO="sudo -n"

ada() { command -v "$1" >/dev/null 2>&1; }
judul() { printf '\n===== %s =====\n' "$1"; }
coba() { "$@" 2>&1 || true; }
peringatan=()
tandai() { peringatan+=("$1"); }

echo "AUDIT BACA-SAJA VPS (PLKK)  $(date -u +%Y-%m-%dT%H:%M:%SZ)"

judul "1. Sistem operasi dan virtualisasi"
[ -r /etc/os-release ] && grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release
echo "kernel: $(uname -sr)  arsitektur: $(uname -m)"
echo "uptime: $(uptime -p 2>/dev/null || uptime)"
ada systemd-detect-virt && echo "virtualisasi: $(systemd-detect-virt 2>/dev/null)"
ada timedatectl && timedatectl 2>/dev/null | grep -E 'Time zone|System clock synchronized|NTP service'
[ -e /var/run/reboot-required ] && { echo "PERLU REBOOT (ada pembaruan kernel/pustaka tertunda)"; tandai "Server menunggu reboot."; }

judul "2. CPU dan memori"
echo "vCPU: $(nproc 2>/dev/null)"
ada lscpu && lscpu | grep -E '^(Model name|CPU\(s\)|Thread|Core)'
free -m 2>/dev/null
mem_tersedia_mb="$(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null)"
mem_total_mb="$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null)"
swap_total_mb="$(awk '/SwapTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null)"
echo "MemTotal=${mem_total_mb} MB  MemAvailable=${mem_tersedia_mb} MB  SwapTotal=${swap_total_mb} MB"
ada swapon && swapon --show 2>/dev/null
[ -r /proc/pressure/memory ] && { echo "tekanan memori (PSI):"; cat /proc/pressure/memory; }
echo "beban rata-rata: $(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null)"
echo "15 proses terbesar menurut RSS (hanya nama perintah, tanpa argumen):"
ps -eo pid,user:14,rss,comm --sort=-rss 2>/dev/null | head -16

judul "3. Disk"
df -hT -x tmpfs -x devtmpfs -x squashfs -x overlay -x fuse.snapfuse 2>/dev/null
df -i / 2>/dev/null | tail -1 | awk '{print "inode / terpakai: " $5}'
ada lsblk && lsblk -o NAME,SIZE,TYPE,MOUNTPOINT 2>/dev/null
disk_bebas_gb="$(df -BG --output=avail / 2>/dev/null | tail -1 | tr -dc '0-9')"

judul "4. Layanan yang berjalan dan aktif saat boot"
ada systemctl && {
  systemctl list-units --type=service --state=running --no-pager --plain --no-legend 2>/dev/null | awk '{print $1}'
  echo "--- unit gagal:"; systemctl --failed --no-pager --plain --no-legend 2>/dev/null | awk '{print $1}'
  echo "--- timer terjadwal:"; systemctl list-timers --no-pager --plain --no-legend 2>/dev/null | awk '{print $(NF-1)}'
}

judul "5. Web server, database, container, runtime (ada/tidaknya dan versi)"
for p in nginx apache2 httpd caddy docker podman psql postgres pg_dump mysql mariadb redis-server node python3 python3.12 tesseract; do
  if ada "$p"; then printf '%-14s %s\n' "$p" "$(command -v "$p")"; fi
done
ada nginx && coba nginx -v
ada docker && coba docker --version
ada psql && coba psql --version
ada python3 && coba python3 --version
for s in nginx apache2 httpd caddy docker postgresql mysql mariadb redis-server redis fail2ban ufw unattended-upgrades; do
  ada systemctl && systemctl list-unit-files "$s.service" --no-legend 2>/dev/null | grep -q . && printf '%-22s aktif=%s  saat-boot=%s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null)" "$(systemctl is-enabled "$s" 2>/dev/null)"
done
if ada docker; then echo "--- container (nama, image, port):"; coba docker ps --format '{{.Names}}  {{.Image}}  {{.Ports}}'; fi

judul "6. Port yang mendengarkan"
if [ -n "$PAKAI_SUDO" ]; then $PAKAI_SUDO ss -tulpn 2>&1 | head -60; else ss -tuln 2>/dev/null | head -60; echo "(tanpa --sudo, nama proses pemilik port tidak tampil)"; fi
ss -tuln 2>/dev/null | grep -qE '[:.]8443\s' && { echo "!! 8443 sudah dipakai"; tandai "Port 8443 sudah dipakai: ganti port uji privat di plkk-private.conf."; }
ss -tuln 2>/dev/null | grep -qE '(^|[^0-9])(0\.0\.0\.0|\[::\]|\*):(80|443)\s' && echo "catatan: 80/443 sudah dipakai layanan lain (wajar); konfigurasi PLKK tidak memakai kedua port itu pada tahap privat."

judul "7. Firewall"
ada ufw && { if [ -n "$PAKAI_SUDO" ]; then $PAKAI_SUDO ufw status verbose 2>&1 | head -30; else echo "ufw terpasang (status butuh root; jalankan dengan --sudo)"; fi; }
ada nft && [ -n "$PAKAI_SUDO" ] && { echo "--- nft (ringkas):"; $PAKAI_SUDO nft list ruleset 2>&1 | grep -E 'policy|dport|accept|drop' | head -30; }
ada iptables && [ -n "$PAKAI_SUDO" ] && { echo "--- iptables policy:"; $PAKAI_SUDO iptables -S 2>&1 | grep -E '^-P' ; }
ada fail2ban-client && [ -n "$PAKAI_SUDO" ] && { echo "--- fail2ban:"; $PAKAI_SUDO fail2ban-client status 2>&1 | head -8; }
[ -z "$PAKAI_SUDO" ] && echo "(firewall penyedia VPS di dashboard tidak terlihat dari dalam server; periksa juga di sana)"

judul "8. Nginx/Apache yang sudah ada (hanya server_name, listen, proxy_pass, root; tanpa kunci/sertifikat)"
for d in /etc/nginx/sites-enabled /etc/nginx/conf.d /etc/apache2/sites-enabled; do
  [ -d "$d" ] && { echo "--- $d"; ls -1 "$d" 2>/dev/null; grep -RhsE '^\s*(server_name|listen|proxy_pass|root|ServerName|DocumentRoot)\b' "$d" 2>/dev/null | sed 's/^\s*//' | sort -u | head -40; }
done
ada nginx && { echo "--- user worker Nginx (grup yang perlu dipakai plkk.service):"; grep -hsE '^\s*user\s' /etc/nginx/nginx.conf 2>/dev/null | sed 's/^\s*//'; }
getent group www-data nginx 2>/dev/null | cut -d: -f1,3

judul "9. Pengguna/folder yang mungkin bentrok dengan PLKK"
for u in plkk postgres www-data nginx; do getent passwd "$u" >/dev/null 2>&1 && echo "user '$u' ADA"; done
getent passwd plkk >/dev/null 2>&1 && tandai "User 'plkk' sudah ada: pastikan itu memang untuk PLKK."
for d in /opt/plkk /var/lib/plkk /etc/plkk /var/backups/plkk /run/plkk; do [ -e "$d" ] && { echo "ADA: $d"; ls -ld "$d"; tandai "$d sudah ada: jangan ditimpa; tinjau isinya dulu."; }; done
ls -ld /opt /srv 2>/dev/null
ada psql && { echo "--- PostgreSQL klaster:"; ada pg_lsclusters && coba pg_lsclusters; }

judul "10. Kebijakan backup yang terlihat dari dalam server"
ls -ld /var/backups 2>/dev/null; ls -1 /var/backups 2>/dev/null | head -15
for b in restic borg borgmatic rsnapshot duplicity rclone pg_dump mysqldump; do ada "$b" && echo "alat backup ada: $b"; done
echo "--- cron (nama saja):"; ls -1 /etc/cron.d /etc/cron.daily 2>/dev/null | head -30
echo "crontab pengguna ini: $(crontab -l 2>/dev/null | grep -vcE '^\s*(#|$)') entri (isi sengaja tidak dicetak; bisa memuat rahasia)"
echo "(snapshot/backup dari penyedia VPS tidak terlihat dari dalam server: periksa di dashboard penyedia, dan catat jadwal serta retensinya)"

judul "11. Keamanan dasar (read-only)"
grep -hsE '^\s*(PermitRootLogin|PasswordAuthentication|PubkeyAuthentication|Port)\s' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null | sed 's/^\s*//'
ada apt && echo "paket dapat diperbarui: $(apt list --upgradable 2>/dev/null | grep -c upgradable)"

judul "12. Penilaian kecukupan sumber daya (indikatif)"
echo "Perkiraan kebutuhan PLKK: 2 worker Gunicorn + PostgreSQL + OCR ~ 1,5-2,5 GB RAM puncak; disk: kode+venv ~1 GB, dokumen sesuai hasil dry-run Blob, backup 2-3x ukuran data."
[ -n "${mem_tersedia_mb:-}" ] && [ "$mem_tersedia_mb" -lt 1500 ] && tandai "MemAvailable ${mem_tersedia_mb} MB < 1500 MB: RAM tersisa untuk PLKK + OCR mungkin kurang."
[ -n "${swap_total_mb:-}" ] && [ "$swap_total_mb" -eq 0 ] && tandai "Tidak ada swap: lonjakan memori OCR dapat membuat proses dimatikan OOM."
[ -n "${disk_bebas_gb:-}" ] && [ "$disk_bebas_gb" -lt 30 ] && tandai "Disk bebas di / hanya ${disk_bebas_gb} GB (< 30 GB)."
nproc_n="$(nproc 2>/dev/null || echo 1)"; [ "$nproc_n" -lt 2 ] && tandai "Hanya ${nproc_n} vCPU: OCR dan permintaan lain akan saling menunggu."
if [ "${#peringatan[@]}" -gt 0 ]; then echo; echo "PERHATIAN:"; printf ' - %s\n' "${peringatan[@]}"; else echo "Tidak ada peringatan otomatis."; fi

echo; echo "SELESAI. Tidak ada perubahan yang dilakukan pada server."
