# Portfolio & Order Telegram Bot

Telegram bot: portfolio ko'rsatish, xizmatlar haqida ma'lumot berish, buyurtma qabul qilish va admin orqali buyurtmalarni boshqarish uchun.

## Imkoniyatlar

- Portfolio, loyiha namunalari, CV va tashqi portfolio havolalari.
- Xizmatlar, aloqa va FAQ bo'limlari.
- O'zbekcha va ruscha menyu.
- Buyurtma formasi: xizmat turi, ism, telefon, vazifa, budjet, muddat va rasm/video/hujjat ilovasi.
- Buyurtmalarni SQLite bazasiga saqlash, buyurtma raqami berish.
- Foydalanuvchi o'z buyurtmalarini ko'rishi va hali ko'rib chiqilmagan buyurtmani bekor qilishi.
- Admin panel: yangi buyurtmalar, holatini o'zgartirish, statistika va CSV eksport.
- Fikr-mulohaza yig'ish; admin tasdiqlagandan keyin ommaviy ko'rsatish.
- Adminning barcha foydalanuvchilarga xabar tarqatishi.
- Mahalliy kompyuterda polling, Render'da webhook rejimi.

## 1. BotFather orqali bot ochish

1. Telegram'da `@BotFather` ni oching.
2. `/newbot` yuboring va bot nomi hamda username belgilang.
3. BotFather bergan tokenni nusxalang.
4. Admin Telegram ID raqamingizni `@userinfobot` orqali aniqlang.

## 2. Kompyuterda ishga tushirish (Windows)

1. ZIP faylni oching.
2. Python 3.11 yoki undan yangirog'ini o'rnating.
3. Loyiha papkasida CMD/Terminal oching.
4. Oson usul: `start.bat` faylini ikki marta bosing. Birinchi ishga tushirishda u kerakli kutubxonalarni o'rnatadi va `.env` faylini yaratadi; token hamda admin ID'ni kiritgach, `start.bat` ni qayta ishga tushiring. Yoki quyidagi buyruqlarni qo'lda bajaring:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

5. `.env.example` faylidan nusxa olib, nusxasini `.env` deb nomlang.
6. `.env` ichida `BOT_TOKEN`, `ADMIN_ID`, ism, xizmat va kontakt ma'lumotlarini o'zingizga moslang. Haqiqiy tokenni hech kimga yubormang va GitHub'ga yuklamang.
7. Ishga tushiring:

```bash
python bot.py
```

Bot polling rejimida ishlaydi. To'xtatish uchun CMD oynasida `Ctrl+C` bosing.

## 3. GitHub'ga brauzer orqali yuklash

1. `https://github.com` saytiga kiring va hisobingizga kiring.
2. `New repository` tugmasini bosing.
3. Repository nomini, masalan `portfolio-order-bot`, kiriting va `Create repository` bosing.
4. `Add file` → `Upload files` ni tanlang.
5. ZIP'ni avval kompyuterda oching. Ichidagi fayllarni (`bot.py`, `requirements.txt`, `render.yaml`, `README.md`, `.gitignore`) GitHub oynasiga sudrab tashlang.
6. `.env` faylini yuklamang. `.env.example` ni yuklash mumkin.
7. `Commit changes` tugmasini bosing.

## 4. Render'ga joylash

1. `https://render.com` saytiga kiring va GitHub orqali ro'yxatdan o'ting.
2. `New` → `Blueprint` ni tanlang.
3. GitHub repository'ingizni ulang. Render `render.yaml` faylini aniqlaydi.
4. Environment qiymatlarini kiriting:
   - `BOT_TOKEN` — BotFather tokeni.
   - `ADMIN_ID` — sizning Telegram raqamli ID'ingiz.
   - `OWNER_NAME`, `OWNER_TITLE`, `OWNER_BIO` — portfolio ma'lumotlari.
   - `OWNER_PHONE`, `OWNER_TELEGRAM`, `OWNER_EMAIL` — aloqa ma'lumotlari.
   - `PORTFOLIO_URL`, `PORTFOLIO_FILE_URL`, `CV_URL` — portfolio sayti, portfolio PDF fayli va CV havolalari (bo'lmasa bo'sh qoldiring).
   - `PROJECTS_JSON` — loyihalaringiz ro'yxati; qiymat `.env.example` dagi kabi bitta qatorda to'g'ri JSON bo'lishi kerak.
   - `WEBHOOK_SECRET` — Render avtomatik yaratadi.
5. `Apply` / `Deploy` ni bosing. `BOT_MODE=webhook` bo'lgani uchun Render'da webhook rejimi ishlaydi.
6. Deploy tugagach, botga Telegram orqali `/start` yuboring.

### Render'da `NameError: name 'os' is not defined` chiqsa

Ushbu ZIP ichidagi `bot.py` faylida `import os` standart kutubxonalar qatorida mavjud. Shunday xato Render logida chiqayotgan bo'lsa, odatda Render GitHub'dagi eski yoki boshqa `bot.py` faylini ishga tushiryapti. Tuzatish:

1. ZIP'ni oching va ichidagi `portfolio_order_bot` papkasiga kiring.
2. Shu papkadagi **barcha loyiha fayllarini** GitHub repository'ning asosiy (root) papkasiga yuklang, eski `bot.py` ustidan yozing.
3. GitHub'da `bot.py` faylini ochib, yuqori qismida `import os` borligini tekshiring.
4. Render → Events/Deploys bo'limida eng so'nggi Git commit deploy qilinganini tekshiring. Zarur bo'lsa `Manual Deploy` → `Deploy latest commit` ni bosing.
5. Start Command `python bot.py`, Build Command `pip install -r requirements.txt` ekanini tekshiring.

Yangi versiya ishga tushganda Render logida `Bot kodi yuklandi: .../bot.py` qatori ko'rinadi. Bu log qaysi fayl ishlayotganini aniqlashga yordam beradi.

Agar Blueprint ishlatmasdan qo'lda Web Service ochsangiz:
- Build Command: `pip install -r requirements.txt`
- Start Command: `python bot.py`
- Health Check Path: `/healthz`
- Environment: `BOT_MODE=webhook`, `BOT_TOKEN`, `ADMIN_ID`, `WEBHOOK_SECRET` va portfolio ma'lumotlari.

## 5. Admin buyruqlari

- `/admin` — admin panel.
- `/orders` — oxirgi buyurtmalar.
- `/stats` — foydalanuvchi va buyurtma statistikasi.
- `/export` — buyurtmalarni CSV fayl qilib olish.
- `/broadcast` — barcha foydalanuvchilarga xabar yuborish (avval matnni ko'rsatadi, keyin tasdiq so'raydi).

Admin ID to'g'ri kiritilmasa, bot ishga tushmaydi. Admin ham botni birinchi marta ochib, `/start` yuborishi kerak — Telegram maxfiylik qoidalari bo'yicha bot foydalanuvchi bilan avval u boshlamagan shaxsiy chatni ocholmaydi.

## 6. Portfolio ma'lumotlarini o'zgartirish

Eng qulay usul — Render'dagi `Environment` bo'limida tegishli qiymatlarni yangilash. Mahalliy ishlatishda `.env` faylini tahrirlang. `PROJECTS_JSON` misoli:

```json
[
  {
    "title": "Online do'kon",
    "category": "Web-sayt",
    "description": "Mahsulotlar katalogi va buyurtma formasi",
    "url": "https://example.com"
  },
  {
    "title": "Buyurtma boti",
    "category": "Telegram bot",
    "description": "Mijozlar uchun avtomatik buyurtma qabul qilish",
    "url": "https://t.me/example_bot"
  }
]
```

## Muhim: buyurtmalar bazasini saqlash

Bot buyurtmalarni hozircha SQLite fayliga yozadi. Render'ning odatiy fayl tizimi vaqtinchalik: qayta deploy/restart bo'lsa, diskdagi ma'lumotlar yo'qolishi mumkin. Jiddiy foydalanishdan oldin doimiy saqlashni sozlang:

- Render'da pullik Persistent Disk ulab, mount path'ni `/var/data` qiling va `DATABASE_PATH=/var/data/portfolio_bot.db` deb belgilang; yoki
- PostgreSQL'ga o'tkazishni tanlasangiz, ilovaga alohida PostgreSQL adapter/migratsiya qo'shish kerak — bu ZIP ichidagi hozirgi versiya SQLite bilan ishlaydi.

Shu sababli oddiy bepul Render deploy'ini dastlab sinov uchun ishlating; muhim buyurtmalarni saqlash uchun doimiy disk kerak. Render hujjatlarida Persistent Disk pullik web service uchun ko'rsatilgan.

## Xavfsizlik

- `.env` faylini, bot tokenini va webhook secret'ni GitHub'ga yuklamang.
- `ADMIN_ID` faqat ishonchli adminning raqamli Telegram ID'si bo'lsin.
- Admin broadcast xabarni yuborishdan oldin tasdiqlaydi.
- Botda to'lov integratsiyasi yoki avtomatik narx hisoblash yo'q; narx buyurtma tafsilotlari asosida kelishiladi.
