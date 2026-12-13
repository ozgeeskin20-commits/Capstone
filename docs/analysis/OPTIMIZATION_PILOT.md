# Şarj piyasası optimizasyonu: pilot veri ve model taslağı

Hazırlık tarihi: 12 Aralık 2026. Aşama: veri envanteri ve problem tanımı. Henüz yatırım sıralaması, optimum dağılım veya kâr tahmini üretilmedi. Bu taslak, Siemens tarafından onaylanmış yeni bir teslim kapsamı olarak sunulmaz.

## 1. Karar problemi

Şarj altyapısını büyütmek isteyen bir şirketin sınırlı kaynağını hangi illere ayıracağını incelemek. İlk model il bazında ek DC soket dağılımıyla sınırlandırılabilir; AC/DC teknoloji seçimi daha sonra eklenebilir. Bu bir adres/arsa seçimi veya şebeke bağlantı uygunluğu modeli değildir.

İstanbul, Ankara, İzmir, Bursa ve Kayseri ilk inceleme grubudur. Ülkeyi istatistiksel olarak temsil ettiği veya yatırım için en uygun beş il olduğu iddia edilmez. Bu iller için hem mevcut arşiv hem resmî aylık tüketim grafiği bulunduğu doğrulandı. Sonuçlar pilot sınırları içinde yorumlanmalıdır.

## 2. Doğrulanan pilot veri

Altyapı: `develop` sürümü `79aa5812038ddb4a9900e04d6493e726a143add0`, `20261212_015427_ebb77d` gözlemi, 12.12.2026 04:54:27 TSİ. Güncel soket gözlemi, istasyon boyut tablosuyla station_id üzerinden birleştirildi. Yalnızca kaynakta halka açık işaretli istasyonlar alındı; özel istasyonlar dahil edilmedi.

Tüketim: EPDK Şarj Hizmeti Piyasası Aylık İstatistikleri, **Ekim 2026**, PDF sayfa 16, ilk on il grafiği. Değerler metin ve görsel üzerinden kontrol edildi. Türkiye toplamı 84.548 MWh ile grafikteki yüzdeler mutabık.

| İl | Halka açık istasyon | Halka açık soket | DC soket | Ekim 2026 gerçekleşen şarj tüketimi, MWh |
| --- | ---: | ---: | ---: | ---: |
| Ankara | 1.329 | 4.197 | 2.178 | 12.833 |
| Bursa | 594 | 1.671 | 1.026 | 4.239 |
| İstanbul | 2.809 | 9.605 | 4.566 | 24.654 |
| İzmir | 597 | 1.625 | 948 | 4.838 |
| Kayseri | 358 | 1.217 | 620 | 1.336 |

Altyapı tarihi **Aralık**, tüketim dönemi **Ekim**: sütunlar aynı döneme ait değildir. EPDK raporu ticari faaliyetteki soketleri, arşiv filtresi halka açık olarak işaretlenmiş istasyonları kullanır. Kapsamların birebir eşdeğer olduğu henüz doğrulanmadı. Bu tablo üzerinden fiilî kapasite kullanım oranı veya karşılanmamış talep hesaplanamaz. Rapordaki tüketim AC/DC toplamıdır; DC talebi diye etiketlenemez. İstanbul'daki bir çelişkili soket toplam sokete dahildir, AC/DC adetlerine zorlanmamıştır.

## 3. Veri envanteri

| Girdi | Durum | Modelde kullanım / yapılacak kontrol |
| --- | --- | --- |
| İl, operatör, halka açık soket ve AC/DC sayıları | Mevcut ve doğrulandı | Altyapı ve rekabet tabanı; lisans kimliğiyle gruplama |
| İl bazında gerçekleşen enerji tüketimi | Beş pilot il için Ekim 2026 grafiğinde doğrulandı | Gözlenen faaliyet göstergesi; gizli talep veya yatırım getirisi değildir |
| Daha uzun aylık geçmiş | Resmî rapor listesi mevcut; seri henüz çıkarılmadı | Aynı tanım ve dönemlerle son birkaç ayı derlemek; ilk on listesine girmeyen il sıfır değildir |
| İl bazında elektrikli araç sayısı | Bu çalışmada doğrulanmadı | Bulunursa yerleşik araç sayısı bir talep göstergesi; ulusal değeri nüfusa bölerek gerçek il verisi üretmeyiz |
| Kurulum, bağlantı, kira, işletme maliyeti | Doğrulanmış veri yok | Şirket/tedarikçi teklifi veya açıkça varsayımsal maliyet aralıkları |
| Elektrik şebekesi bağlantı kapasitesi | Mevcut değil | Soket anma gücünden türetilemez; fiziksel uygulanabilirlik sonucu verilmeyecek |
| Müşteri sadakati, kampanya dönüşümü, ARPA | Mevcut değil | EPDK altyapı payı bu göstergelerin yerine kullanılmaz |

TÜİK il bazında tüm araç sayısı tablosu ile il bazında elektrikli araç tablosu aynı şey değildir. İstenen kırılım ayrıca kontrol edilmeden veri var sayılmaz.

## 4. İlk matematiksel model: bütçeli hedef karşılama

Gerçek maliyet ve yatırım-sonuç ilişkisi bulunmadan kâr maksimizasyonu iddiası kurmayız. İlk sürüm, **tanımlanmış bölgesel yatırım hedeflerini bütçeyle karşılama senaryosu** olabilir.

- Karar: `x_i`, i iline eklenecek DC soket adedi; negatif olmayan tam sayı.
- Girdi: `c_i > 0`, kapsamı açık bir ek soket maliyeti; `B >= 0`, toplam bütçe; `T_i`, şirketin o il için belirlediği pozitif tam sayı ek soket hedefi; `w_i >= 0`, karar vericinin gerekçelendirdiği ve toplamı 1 olan öncelik ağırlıkları. Sıfır hedefli iller bu amaç fonksiyonundan çıkarılır.
- Yardımcı değişken: `0 <= z_i <= 1`, yatırım hedefinin karşılanan oranı.
- Amaç: `sum(w_i * z_i)` en büyük olsun.
- Kısıtlar: `sum(c_i * x_i) <= B`, `T_i * z_i <= x_i`, `0 <= x_i <= T_i`, `x_i` tam sayı. Sabit saha açılış maliyeti gerekiyorsa ayrıca yer seçimi ikili değişkeni ve maliyeti eklenir.

`T_i` kanıtlanmış kapasite açığı değildir; senaryo/politika girdisidir. `z_i` gerçek müşteri veya coğrafi kapsama oranı değildir. Tüketimden ağırlık önerilecekse sadece pilot içi gerçekleşen faaliyet ağırlığı olduğu ve tercihler üzerindeki etkisi açıklanır. Rekabet indeksi tek başına fırsat veya kârlılık kanıtı sayılmaz. Henüz ağırlık, maliyet, bütçe veya hedef değeri atanmadı.

Endüstri mühendisliği katkısı: aynı bütçede eşit dağıtım ve basit öncelik sıralamasıyla karşılaştırma; bütçe, maliyet, hedef ve ağırlık duyarlılığı; minimum bütçe / hedef karşılama ödünleşimi. İleride talep ve kapasite ilişkisi ölçülebilirse model gerçek talep karşılama veya getiri hedefiyle genişletilebilir.

## 5. Uygulama öncesi sıradaki işler

1. İlk on il enerji grafiğinin son birkaç ayını aynı tanımla derle; dönem ve kapsam farklarını veri sözlüğünde koru.
2. Şirketten istenebilecek anonim maliyet/kapasite girdilerini tek listede topla. Veri gelmezse düşük/orta/yüksek senaryoları gerçek veri gibi sunmadan tanımla.
3. Karar verici perspektifini, bütçeyi ve bölgesel hedefleri netleştir; modeli bu girdilerle çöz ve başlangıç yöntemleriyle karşılaştır.
4. Sonucu mevcut dashboard'a ayrı karar destek görünümü olarak ekle; mevcut 9 sayfanın tasarımını ve çalışan toplayıcıyı koru.

## Kaynaklar ve izlenebilirlik

- [Mevcut proje kapsamı](https://github.com/ozgeeskin20-commits/Capstone/blob/79aa5812038ddb4a9900e04d6493e726a143add0/docs/PROJECT_SCOPE.md).
- [Güncel gözlem manifesti](https://github.com/ozgeeskin20-commits/Capstone/blob/79aa5812038ddb4a9900e04d6493e726a143add0/data/current/manifest.json), türetilmiş CSV SHA-256: `1fdeaef6caad2b26337634e503104b3c2843457cd44449d20eddbc011ce739e8`.
- [EPDK resmî aylık rapor listesi](https://epdk.gov.tr/Detay/Icerik/3-0-222/sarj-hizmeti-piyasasi-istatistikler).
- [Ekim 2026 resmî PDF](https://epdk.gov.tr/Detay/DownloadDocument?id=NlO0s9IUgwE=), sayfa 16; SHA-256: `8e23a3b462cc1b952b052b7672b3e49b77170c4e29607917a17958af378fe5ca`.
- Yerel analiz çıktıları: `_local_data/research/Pilot_Veri_Tablo_2026-12-12.csv` ve `PILOT_PROVENANCE.json`. Bu çalışma arşiv, dashboard ve kaynak API'yi değiştirmedi; commit/push yapılmadı.
