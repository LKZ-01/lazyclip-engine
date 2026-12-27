# LazyClip Engine · rancangan P0

## Studi referensi, 18 November 2026

Halaman publik menjelaskan urutan koneksi kanal YouTube melalui URL atau Google, deteksi unggahan baru, pemilihan momen oleh AI, lalu pengiriman ke platform video pendek. Halaman How It Works juga mempromosikan Content Rewards. Yang terverifikasi adalah deskripsi produk di situs. Latensi deteksi, kualitas klip, pendapatan, dan algoritme internal belum diuji. [How It Works](https://www.easyslice.ai/how)

Tautan Features menuju beranda. Daftar paket menyebut caption AI, format vertikal, analitik, dan empat tujuan termasuk Facebook. FAQ menyebut publikasi otomatis serta dashboard untuk melihat klip yang telah diposting. Detail antrean, retry, skor, pembuatan hashtag, dan kontrol persetujuan tidak dapat disimpulkan dari halaman publik. Persetujuan manual merupakan kebutuhan Shaqi. [Features dan FAQ](https://www.easyslice.ai/)

## Audit awal

Workspace berisi beberapa proyek lain. Folder baru khusus LazyClip dipilih untuk semua kode. Python 3.10.11 x64, Git 2.54, Ollama dengan qwen3:8b dan qwen3.5:4b, serta GPU RTX 5070 Laptop 8151 MiB terdeteksi. VS Code dan n8n memiliki entri PATH. Build Windows 26300 terdeteksi. Spesifikasi CPU dan RAM berasal dari brief. FFmpeg dan ffprobe tidak ditemukan di PATH, model Whisper tidak ditemukan di lokasi cache yang diperiksa. Tidak ada video yang diberikan. Gunakan fixture orisinal dengan suara sintetis untuk uji integrasi.

## Alur dan batas modul

1. CLI menerima satu berkas lokal dan konfirmasi hak pemakaian. Ingest memeriksa container, durasi, stream, dan hash sumber. Semua waktu dalam manifest memakai detik relatif ke awal pemutaran.
2. FFmpeg menyiapkan PCM mono 16 kHz. whisper.cpp memakai model multilingual lokal di CPU. Pemisahan ini menyisakan VRAM untuk Ollama. [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
3. Selektor membangun pilihan dari batas ucapan. Qwen menilai kandidat dalam kelompok terbatas dan dapat mengembalikan daftar kosong. Model memilih ID. Aplikasi menghitung sendiri timestamp, memeriksa metadata, lalu membuang tumpang tindih. Jalur cadangan deterministik diberi label ketika respons model gagal. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
4. Renderer membuat MP4 H.264/AAC dan caption dengan waktu relatif ke klip. Review menyimpan keputusan lokal. Manifest hasil review menjadi masukan untuk modul publikasi di fase mendatang.
5. Satu direktori per job, hasil sementara di staging, commit lewat rename dalam volume yang sama. Identitas job mencakup isi sumber, versi pipeline, dan konfigurasi. Log kegagalan disimpan terpisah. CLI sinkron sudah cukup untuk satu operator.

## Kriteria penerimaan sebelum implementasi

| Pemeriksaan | Target |
|---|---|
| Ingest | Tolak sumber tanpa konfirmasi hak, format tidak didukung, stream audio/video hilang, atau durasi tidak valid. |
| Pilihan | 0–3 klip, seluruh interval dalam durasi sumber, panjang sesuai konfigurasi, tanpa irisan. Input hening atau respons AI kosong boleh menghasilkan 0. |
| Media | Setiap MP4 dapat didekode penuh, H.264 + AAC, rasio 9:16, default 1080×1920. Durasi terhadap interval sumber dalam toleransi 0,25 detik. |
| Subtitle | Cue berada di rentang klip. Periksa gambar keluaran pada ucapan fixture dan bandingkan timestamp dengan batas ucapan. |
| Pelacakan | Manifest berisi hash sumber, timestamp, skor, alasan, asal seleksi, metadata, nama media, dan status review. |
| Keandalan | Pengulangan job sukses memakai hasil yang sama. Kegagalan tidak mengganti hasil terdahulu. Uji otomatis meliputi keluaran AI rusak, hasil kosong, overlap, serta review. |
| Publikasi | Tidak ada adapter publikasi, OAuth, ataupun kredensial pada P0. Inferensi hanya lokal. |

## Risiko dan roadmap

Ucapan bercampur musik, transkripsi multibahasa, framing narasumber dan batas kalimat perlu dievaluasi pada rekaman nyata. Skor mengurutkan kandidat untuk review. Kapasitas disk, durasi proses CPU, dan panjang konteks LLM membatasi skala. Paket portable dan model dipasang terpisah dari kode.

- P1. Amati folder master lokal. Tambah antrean SQLite dengan status, retry, pembatalan, dan riwayat. Hubungkan notifikasi kanal resmi ke master berizin. Webhook YouTube memerlukan callback yang bisa dijangkau dan juga mengirim pembaruan judul/deskripsi. Deduplikasi dengan ID video. Akses metadata kanal sendiri belum menyediakan berkas master. [YouTube push notifications](https://developers.google.com/youtube/v3/guides/push_notifications)
- P2. Dashboard lokal untuk kanal, progres, pemutar, edit caption, review dan audit. Ukur tingkat penerimaan, koreksi subtitle, dan potongan kalimat pada rekaman EN/ID/TR sebelum mengubah model atau framing.
- P3. Tambah satu adapter resmi per platform dengan persetujuan tujuan, penyimpanan token di credential store, pembatasan kuota, tracking ID unggah dan rekonsiliasi sebelum retry. YouTube menyediakan scope upload. TikTok memerlukan persetujuan aplikasi dan pengguna untuk Direct Post. Instagram membatasi alur ini ke akun profesional dan akses yang sesuai. Periksa syarat platform lagi saat implementasi. [YouTube](https://developers.google.com/youtube/v3/docs/videos/insert) · [TikTok](https://developers.tiktok.com/doc/content-posting-api-get-started) · [Instagram](https://developers.facebook.com/docs/instagram-platform/content-publishing/)
