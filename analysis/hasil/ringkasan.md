# Ringkasan hasil OracleGuard

## RQ1: ketepatan scan memprediksi test lemah

Test dianalisis: **36** dari 44. Dikeluarkan:

- mutant < 5: 3
- tidak ada mutant pada kode yang dieksekusi: 3
- baseline: test asli tidak lulus: 2

### Prediksi scan dibandingkan dengan ground truth (verify)

| Ambang | Lemah (GT) | Kuat (GT) | TP | FP | FN | TN | Precision | Recall | F1 | AUC label scan | AUC jumlah assertion |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.5 | 27 | 9 | 0 | 1 | 27 | 8 | 0.000 | 0.000 | 0.000 | 0.444 | 0.461 |
| 0.3 | 23 | 13 | 0 | 1 | 23 | 12 | 0.000 | 0.000 | 0.000 | 0.462 | 0.512 |
| 0.7 | 34 | 2 | 1 | 0 | 33 | 2 | 1.000 | 0.029 | 0.057 | 0.515 | 0.529 |

AUC 0,5 berarti setara tebakan acak. Untuk AUC, skor kekuatan dan jumlah assertion dibalik (nilai kecil = diprediksi lemah).

- Spearman(kekuatan label scan, mutation score) = -0.189
- Spearman(jumlah assertion, mutation score) = 0.027

### Peran prefix (implicit oracle)

- Dari 787 bunuhan mutant oleh test lengkap, 444 (56.4%) sudah terjadi pada versi prefix saja.
- 9 test tampak kuat menurut mutation score biasa (raw ≥ 0,5), tetapi lemah setelah bunuhan oleh prefix dikeluarkan (mutation score < 0,5).

## Pemeriksaan manual (dua penilai)

Test dinilai: 20 (sampel acak seed 42 dari test yang dianalisis); lemah menurut verify: 14.

- Kesepakatan antarpenilai: 90%, Cohen's kappa = 0.762 (kuat (substantial), Landis & Koch 1977).

| Pembanding vs verify (mutation score < 0,5) | Sepakat | Kappa | Lemah tertangkap | Salah tandai lemah |
|---|---|---|---|---|
| Ikhsan | 50% | 0.138 | 5/14 | 1 |
| Regy | 50% | 0.138 | 5/14 | 1 |
| scan | 25% | -0.103 | 0/14 | 1 |

- AUC jumlah suara 'Lemah' (0–2) memprediksi lemah menurut verify = 0.619; Spearman(suara, mutation score) = -0.462.
- Penilai belum berpengalaman menilai test: kesepakatan antarpenilai menunjukkan rubrik bisa dipakai konsisten, tetapi tidak menggantikan penilaian developer berpengalaman.

## RQ2: penguatan assertion dengan Claude

Test yang diperkuat: **27** (mutation score < 0,5 menurut verify, mutant ≥ 5).

- Konsistensi skor sebelum (single vs loop): semua sama.
- Putaran yang gagal karena error `claude -p` (jaringan/kuota): 0.

| Mode | Median sebelum | Median akhir | Membaik | Mencapai ≥ 0,5 | Tanpa kandidat valid | Wilcoxon p (akhir vs sebelum) | Cliff's δ |
|---|---|---|---|---|---|---|---|
| single | 0.067 | 0.150 | 7/27 (26%) | 2/27 (7%) | 7 | 0.0156 (n≠0 = 7) | 0.147 (dapat diabaikan) |
| loop | 0.067 | 0.269 | 17/27 (63%) | 10/27 (37%) | 0 | 1.5e-05 (n≠0 = 17) | 0.465 (sedang) |

**Loop vs single (skor akhir):** loop lebih tinggi pada 13 test, lebih rendah pada 0, sama pada 14. Wilcoxon p = 2.4e-04, Cliff's δ = 0.359 (sedang).

Catatan: test dari repo yang sama tidak sepenuhnya independen (12 dari 27 test berasal dari f1_sensor), jadi p-value perlu dibaca bersama tabel per PR di bawah.

### Biaya per test

| Mode | Panggilan Claude (rata-rata) | Token output (median) | Token input non-cache (median) | Token input cache (median) | Biaya setara API (total, US$) |
|---|---|---|---|---|---|
| single | 1.00 | 565 | 2 | 5345 | 1.69 |
| loop | 2.63 | 2111 | 6 | 16975 | 4.35 |

Biaya setara API hanya untuk perbandingan. Eksperimen ini memakai langganan Claude (claude -p), bukan API berbayar per token.

### Per PR

| PR | Test | Median sebelum | Median akhir single | Median akhir loop | ≥ 0,5 (loop) |
|---|---|---|---|---|---|
| Nicxe__f1_sensor__80 | 12 | 0.175 | 0.297 | 0.788 | 10/12 |
| OliverZhaohaibin__iPhotron-LocalPhotoAlbumManager__435 | 4 | 0.021 | 0.021 | 0.021 | 0/4 |
| microsoft__msticpy__870 | 1 | 0.088 | 0.088 | 0.088 | 0/1 |
| nhadaututtheky__neural-memory__108 | 10 | 0.066 | 0.134 | 0.205 | 0/10 |
