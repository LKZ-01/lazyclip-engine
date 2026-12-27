# Memantau kanal YouTube

Buka **LazyClip Monitor.cmd** di Windows atau jalankan perintah berikut dari folder proyek. Panel menjalankan pemantau dan worker selama jendela terbuka. Python dengan Tkinter sudah tersedia di laptop Shaqi.

~~~powershell
python -m lazyclip monitor
~~~

## Hubungkan kanal

1. Tempel URL kanal, lalu klik **Pantau kanal**. Untuk mencoba tanpa API key, gunakan salah satu URL publik yang telah diuji.
   - IShowSpeed — https://www.youtube.com/channel/UCWsDFcIhY2DBi3GB5uykGXA
   - Windah Basudara — https://www.youtube.com/channel/UCoIiiHof6BJ85PLuLkuxuhw
2. Pilih baris kanal untuk melihat judul, ID video, tanggal terbit, status LazyClip dan jumlah percobaan. Daftar pertama menjadi **Riwayat awal**. Gunakan **Antrekan / coba lagi** jika ingin memproses salah satu video lama melalui sumber berizin.
3. Panel memeriksa feed Atom YouTube setiap 5 menit. Video yang baru terlihat masuk antrean SQLite meskipun master belum tersedia. Mengubah judul atau memulai ulang aplikasi mempertahankan status video. Panel menampilkan kesalahan polling dan waktu sinkronisasi terakhir.
4. Untuk kanal publik contoh, biarkan akses pada **Metadata publik**. Klip membutuhkan satu kanal yang kamu miliki atau yang kreatornya memberi izin penggunaan master.

Untuk URL berbentuk `https://www.youtube.com/@handle` atau `@handle`, aktifkan YouTube Data API v3 pada proyek Google milikmu. Berikan API key lewat environment proses `YOUTUBE_API_KEY`, lalu buka panel dari PowerShell yang sama. Key dipakai dalam header permintaan lookup resmi dan tidak ditulis ke SQLite. Kanal yang sudah ditemukan dipantau melalui ID permanennya. Pada mesin tanpa key, gunakan URL `/channel/UC…`. [Panduan API key](https://developers.google.com/youtube/v3/getting-started) · [Lookup handle](https://developers.google.com/youtube/v3/docs/channels/list)

~~~powershell
$env:YOUTUBE_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host "YouTube Data API key" -AsSecureString)).Password
python -m lazyclip monitor
~~~

## Pasok master otomatis sekali konfigurasi

**Hubungkan folder master** pada kanal yang benar. Pilih folder master asli milik kreator, misalnya folder keluaran uploader atau folder bersama kreator yang sudah disinkronkan ke disk lokal. Konfirmasi bahwa kamu berhak membuat klip dari materi tersebut. LazyClip menyimpan pemetaan kanal ke folder dan waktu pemberian izin. **Cabut akses master** menghentikan pengambilan baru. Jika worker sedang mengerjakan master, perubahan binding menampilkan status sibuk dan dapat diulang setelah proses selesai.

Pilih satu dari dua cara pencocokan berikut untuk alur upload kreator.

| Alur kreator | Konfigurasi satu kali |
|---|---|
| Uploader sudah dapat menyimpan master dengan ID YouTube | Atur output uploader ke `<folder master>\<videoId>.mp4`. Ekstensi MOV, MKV, WebM dan M4V juga didukung. Saat menyalin file, gunakan ekstensi `.partial` dulu, lalu rename ke nama final setelah penyalinan selesai. Worker hanya membaca nama final. |
| Uploader menyimpan nama file asli | Pasang perintah `receipt` pada langkah **setelah upload sukses**. Masukkan ID video dari respons YouTube serta path master asli yang baru diunggah. Pemasangan ini dilakukan pada workflow uploader sekali. Setiap upload berikutnya menjalankan hook secara otomatis. |

Contoh argumen hook PowerShell untuk uploader milik kreator yang sudah menyediakan variabel berikut. Jalankan dengan working directory proyek dan executable Python yang sama dengan panel.

~~~powershell
python -m lazyclip monitor receipt -- "$channelId" "$uploadedVideoId" "$originalMasterPath"
if ($LASTEXITCODE -ne 0) { throw "Pendaftaran master LazyClip gagal" }
~~~

Untuk n8n atau uploader terpisah, teruskan hasil upload resmi sebagai argumen proses. Uploader harus memiliki akses ke folder dan database LazyClip yang sama. ID kanal berasal dari konfigurasi kreator, ID video berasal dari respons upload, dan path berasal dari file yang dikirim uploader. Panggil hook setelah master selesai ditulis dan pertahankan isinya sampai job selesai. Receipt dapat masuk sebelum atau sesudah video muncul di feed. Panggilan berulang untuk pasangan yang sama aman. Jika memakai `--state` khusus, berikan lokasi yang sama pada hook. Hook integrasi tersedia, pemasangan pada workflow kreator memerlukan akses ke workflow tersebut.

Worker memeriksa master setiap lima detik ketika diam. File di luar folder berizin ditolak. Pencocokan memakai ID atau receipt eksplisit untuk menghindari tabrakan judul. Folder berisi rekaman bernama bebas memerlukan hook dari uploader agar pencocokan otomatis dapat bekerja. Menghubungkan kanal atau menggunakan OAuth untuk metadata tidak menyediakan master. [Kebijakan layanan API YouTube](https://developers.google.com/youtube/terms/developer-policies)

## Dari antrean ke review

- **Menunggu izin sumber** berarti unggahan baru sudah tercatat dan kanal belum memiliki folder berizin.
- **Menunggu master** berarti folder terhubung dan worker menunggu file atau receipt yang cocok.
- **Memproses** berarti worker memanggil pipeline P0 dengan konfigurasi Whisper, Qwen dan render yang sama dengan CLI lama. Worker menyimpan path master dan waktu pemberian izin pada percobaan tersebut.
- **Menunggu retry** berarti percobaan berikutnya dijadwalkan setelah 60 atau 120 detik. Setelah tiga kegagalan, status menjadi **Gagal**. Periksa pesan pada baris video, perbaiki penyebabnya, lalu klik **Antrekan / coba lagi**. File yang belum datang tidak menghabiskan kuota percobaan.
- **Klip tersedia** membuka **Buka review klip**. Pilih klip, putar MP4, lalu terima atau tolak. Keputusan disimpan oleh modul review P0 di manifest lokal. **Tanpa highlight** menandakan proses selesai dengan nol klip.

Satu ID video memiliki satu baris antrean. Hanya satu worker dapat menjalankan P0 pada database yang sama. Jika proses terhenti, worker selanjutnya mengambil kembali item yang sedang diproses. P0 memeriksa cache dan integritas hasil berdasarkan isi master serta pengaturan. Keputusan review dapat dibuka kembali setelah panel ditutup. Publishing tetap dinonaktifkan.

## Terminal dan lokasi data

~~~powershell
python -m lazyclip monitor add "https://www.youtube.com/channel/UCWsDFcIhY2DBi3GB5uykGXA"
python -m lazyclip monitor list
python -m lazyclip monitor uploads UCWsDFcIhY2DBi3GB5uykGXA
python -m lazyclip monitor once
python -m lazyclip monitor --interval 300 watch
~~~

`once` memeriksa feed sekali dan mengerjakan master yang siap. `watch` berjalan kontinu hingga Ctrl+C. Pilih panel atau `watch` untuk operasi harian. Opsi global seperti `--state`, `--out`, `--language id`, atau `--interval` ditempatkan **sebelum** subperintah monitor. Tidak ada layanan startup Windows yang dipasang. Laptop yang tidur atau aplikasi yang ditutup kembali memeriksa feed saat dijalankan.

Konfigurasi dan antrean berada di `%LOCALAPPDATA%\LazyClipEngine\monitor\channels.sqlite3`. Klip dan log P0 berada di `%LOCALAPPDATA%\LazyClipEngine\jobs` secara default. **Hapus kanal lokal** menghapus langganan, antrean dan receipt kanal tersebut setelah konfirmasi. Master serta hasil review P0 dipertahankan. Judul dan tanggal publikasi yang sudah 29 hari tidak diperbarui dikosongkan saat monitor dijalankan atau polling. ID dipakai untuk melacak pekerjaan lokal.

## Batas deteksi dan verifikasi

Feed hanya memuat jendela unggahan terbaru. Saat pengujian, kedua kanal contoh masing-masing menyediakan 15 entri. Bila semua entri sudah berganti di antara dua polling, panel mencatat kemungkinan unggahan terlewat. Pemantauan ini mencakup unggahan yang terlihat di feed publik, sehingga video privat, unggahan lama di luar jendela, dan perubahan saat laptop offline lama memerlukan alur lain. Push WebSub dengan callback publik dan rekonsiliasi riwayat lengkap adalah pengembangan berikutnya. [Notifikasi resmi YouTube](https://developers.google.com/youtube/v3/guides/push_notifications)

Pada 18 November 2026, pengujian live dari laptop membuka kedua feed publik melalui URL kanal, menampilkan 15 unggahan per kanal di widget panel, melakukan polling ulang tanpa duplikasi, dan menutup kedua thread dengan bersih. Database uji temporer tidak mendaftarkan kanal contoh sebagai langganan pribadi. Lookup handle diuji dengan respons Data API tiruan. Key untuk uji live belum dikonfigurasi.

Tes otomatis menggunakan feed tiruan untuk mendeteksi unggahan baru tanpa perlu menunggu kreator mengunggah. Pengujian mencakup isolasi sumber berizin, file atau receipt datang belakangan, restart, deduplikasi, retry dan hasil kosong. Pemanggilan P0 pada uji antrean menggunakan pengganti terkontrol. Ketiga klip dan hash bukti P0 terdahulu diverifikasi kembali melalui full decode. Uji nyata dari kanal berizin sampai keputusan review masih membutuhkan URL unggahan dan master asli yang cocok. Tidak ada video demo baru yang dibuat.

