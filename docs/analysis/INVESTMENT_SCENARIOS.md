# Yatırım Senaryoları demosu

Menüdeki onuncu sayfa, mevcut dokuz görünümden bağımsız bir DC soket dağıtım senaryosudur. `feature/investment-optimizer` dalında hazırlanmıştır; toplama, arşiv şeması ve gözlem dosyaları değişmez. Sayfa ağ isteği veya veri yazma işlemi yapmaz. Diğer sayfalardaki operatör/akım/güç filtreleri pilot senaryoyu değiştirmez.

## Girdiler ve kaynak

- Pilot: İstanbul, Ankara, İzmir, Bursa, Kayseri. Ülkeyi temsil eden örneklem veya en iyi yatırım illeri sıralaması değildir.
- Gözlenen faaliyet: EPDK Ekim 2026 raporu, sayfa 16, gerçekleşen AC/DC toplam şarj tüketimi. Beş il toplamı 47.900 MWh. Kaynak URL, PDF özeti ve dönem `data/reference/investment_pilot_source.json` içinde; aktarılmış değerler yanındaki CSV'de bulunur. Kaynak PDF uygulama çalışırken indirilmez.
- Ağırlık: ilin tüketimi / beş ilin toplamı. Karşılanmamış DC talebi, gelir veya Türkiye geneli pazar payı değildir.
- Varsayımlar: başlangıç bütçesi 10 milyon TL, soket başına 1 milyon TL, her ilde 4 ek soket hedefi. Bunlar doğrulanmış maliyet veya kapasite açığı verileri değildir. Kullanıcı her ilde maliyet ve hedefi değiştirebilir; isteğe bağlı her ile en az bir soket koşulu ekleyebilir.
- Güncel halka açık DC soket sayıları bağlam için gösterilir. Farklı dönem/kapsamdaki Ekim tüketimiyle kullanım oranı hesaplanmaz; gözlem olmayan il boş kalır. Bu adetler amaç fonksiyonunu veya hedefleri belirlemez.

## Karar modeli

`max Σ(w_i × x_i/T_i)`, `Σ(c_i × x_i) ≤ B`, `m ≤ x_i ≤ T_i`, x tam sayı. Hedefler 1–20 soket, asgari m 0 veya 1. Para tam sayı TL; bütçe/maliyet 100.000 TL katlarıdır, sessiz yuvarlama yapılmaz. Sayfa bütçesi en çok 50 milyon TL'dir.

Çözüm: sınırlı sırt çantası modeli, tam dinamik programlama. Hedeflerin EKOK'u ile amaç katsayıları tam sayıya çevrilir; çözüm seçimi kayan nokta karşılaştırmasına dayanmaz. Aynı amaç değerinde düşük harcama tercih edilir; diğer eşitliklerde giriş sırası kararlı sonuç verir. Bütçe/il/hedef sınırları durum uzayını küçük tutar.

Karşılaştırma: aynı bütçe ve asgari koşul altında, hedefinin en azını karşılamış ve bir sokete bütçesi yeten ile sırayla soket ekleyen dengeli yöntem. Skor farkı aynı varsayımsal amaç üzerindedir; gerçek ekonomik üstünlük kanıtlamaz. Başlangıç model sonucu `(4,4,2,0,0)`, 10 soket, 10 milyon TL, %83,31 hedef skoru; dengeli yöntem `(2,2,2,2,2)`, %50.

Saha sabit maliyeti, bağlantı fizibilitesi, yeni yatırımın tüketim etkisi ve müşteri davranışı modellenmemiştir. İl hedefleri için pozitif alt sınır seçilmediğinde bazı iller sıfır yatırım alabilir; bu, seçilen doğrusal amaç ve ağırlıkların sonucudur. Demo sonucu gerçek yatırım tavsiyesi veya Siemens onaylı ek kapsam olarak sunulmaz.

## Deneme

Proje kökünde `python -m streamlit run app.py`, ardından menüden **Yatırım Senaryoları**. Bütçe, maliyet, hedef ve asgari koşul değişiklikleri öneriyi anında yeniden hesaplar. Yeni paket bağımlılığı yoktur.

Model doğrulaması: bağımsız tam sayım karşılaştırmaları, bütçe/hedef/asgari koşul, eşit skorda düşük harcama, sıfır ağırlık, hatalı girdiler. AppTest yeni sayfa etkileşimlerini, diğer sayfalara dönüşü ve canlı API istemcisi kurulmadığını kontrol eder. AppTest piksel düzeyinde tarayıcı görsel onayı değildir.

## 12 Aralık 2026 — Anlaşılabilirlik ve bütçe duyarlılığı

Kullanıcı ilk sürümde talep tahmini uyarısını ve sembolleri anlaşılmaz, görünümü kullanışsız buldu. Matematiksel amaç, gerçek/veri ayrımı, ağırlıklar ve varsayımsal başlangıç değerleri korundu. Hiçbir talep veya kâr tahmin modeli eklenmedi.

Senaryo kontrolleri sol, sonuçlar sağ kolona alındı; uzun il girdileri açılır bölümde tutulur. Seçili bütçe okunabilir TL biçiminde gösterilir. Tüm hedeflerin toplam maliyeti ve eksik bütçe görünür; bütün hedefler karşılandığında neden iki yöntemin aynı sonucu verdiği açıklanır. İl adları için grafik kenar boşluğu artırıldı. Dağıtımın gerekçesi ve sıfır alan illerin gerçek ihtiyacı olmadığı sonucunun çıkarılamayacağı ayrıca açıklanır.

Yeni bütçe duyarlılığı, aynı maliyet/hedef/alt sınırlarla seçili bütçe noktalarını yeniden çözer; bütçenin yetersiz olduğu noktalar sıfır skor yerine boş kalır. Çizgi yalnızca görsel bağlantıdır; çözülen noktalar arasındaki her bütçe için kesin sonuç veya geleceğe dair tahmin ifade etmez. Seçili bütçe, asgari politika maliyeti ve arayüzün 50 milyon TL sınırını aşmayan tam hedef maliyeti örneklemede korunur.

Yöntem bölümü tüm sembolleri tabloyla açıklar; amaç, bütçe, alt/üst il sınırı ve tam sayı koşulu ayrı örneklerle sunulur. İstanbul'un 2/4 hedefi yaklaşık %51,5 ağırlıkla yaklaşık 25,7 puan katkı verir; bu değer müşteri talebi veya ekonomik getiri değildir.
