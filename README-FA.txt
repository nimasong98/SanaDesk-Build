SanaDesk - GitHub Actions Cloud Build (Windows x64)
===================================================

هدف
----
ساخت کلاینت Windows x64 در GitHub Actions؛ سورس RustDesk و وابستگي‌ها فقط روي Runner ابري دانلود مي‌شوند و فضاي ديسک کامپيوتر شما مصرف نمي‌کنند.

تنظيمات تعبيه‌شده
-----------------
ID / Rendezvous : 37.255.254.139:9950
Relay           : 37.255.254.139:9951
WebSocket ID    : 9952
WebSocket Relay : 9953
NAT test        : 9949
Public key      : O6BC7iQktLTrYsCQlYx4l5AcDtYfl3gHrzFByjRDzC4=
Product name    : SanaDesk

روش استفاده
-----------
1) در GitHub يک Repository جديد بسازيد، ترجيحاً Private با نام SanaDesk-Build.
2) محتويات اين بسته را در ريشه همان Repository قرار دهيد؛ ساختار .github و scripts بايد حفظ شود.
3) از تب Actions، گردش کار "SanaDesk Windows x64 Build" را باز کنيد.
4) گزينه Run workflow را اجرا کنيد.
5) پس از پايان موفق، در صفحه همان اجرا بخش Artifacts را باز کنيد و SanaDesk-Windows-x64 را دريافت کنيد.

خروجي‌ها
--------
SanaDesk-1.5.5-x64.exe           بسته خوداستخراج‌شونده (Self-extracting)
SanaDesk-1.5.5-x64-Portable.zip  پوشه قابل حمل کلاینت و فايل‌هاي runtime/driver
SHA256.txt                      هش فايل‌ها براي کنترل سلامت دانلود

نکات مهم
--------
- اين گردش کار فقط x64 را مي‌سازد. در سورس upstream فعلي، job رسمي Windows x86 غيرفعال است؛ x86 را نمي‌توان با اين گردش کار ادعا کرد.
- اين بسته خودش فايل نصب‌شده يا build آزمايش‌شده نيست؛ اولين اجراي GitHub Actions مرحله ساخت واقعي است.
- کلید خصوصی id_ed25519 در اين مخزن يا در کلاینت قرار نمي‌گيرد؛ فقط public key تعبيه شده است.
- آدرس سرور: 37.255.254.139؛ دسترسی کلاینت‌ها از طریق اینترنت نیازمند باز بودن پورت‌های سرویس در فایروال و NAT است.
- پورت‌ها بايد روي سرور و فايروال هماهنگ باشند: TCP 9949, TCP/UDP 9950, TCP 9951, TCP 9952, TCP 9953. (9949 براي NAT test؛ 9952 و 9953 براي WebSocket)
- سرور ID بايد با hbbs -p 9950 -r 37.255.254.139:9951 و Relay با hbbr -p 9951 اجرا شود.
- اين بسته منبع کامل RustDesk را حمل نمي‌کند؛ Workflow سورس رسمي را در commit ثابت 36e587bdfff4bb1ece3cacb19e60fd0bca86a69c و submodule ثابت hbb_common را در commit 4aa4ed26519b15ede45ca3fa5b955c687b4cd3ae از GitHub مي‌گيرد و patch اختصاصي را اعمال مي‌کند.
- RustDesk متن‌باز تحت AGPL-3.0 منتشر شده است. هنگام توزيع کلاینت مشتق‌شده، تعهدات مجوز از جمله فراهم کردن Corresponding Source و تغييرات اختصاصي را رعايت کنيد. سورس رسمي و patch/Workflow اين مخزن اجزاي لازم براي بازتوليد build هستند.

اگر Build شکست خورد
-------------------
از تب Actions اجراي ناموفق را باز کنيد و لاگ job ناموفق را ذخيره کنيد. لازم نيست سورس يا Flutter را در کامپيوتر خود دانلود کنيد.
