# IPO Profit Check — Daily Auto-Updating App (NSE / BSE)

Ek **zero-dependency, mobile-installable (PWA)** Indian IPO profit analyzer jo **roj automatically update** ho sakta hai — bilkul **FREE** GitHub Actions + GitHub Pages par, ya apne local PC / VPS par `server.py` chala kar.

## Project Structure

```
ipo-auto-app/
├── .github/workflows/daily-update.yml   # Roj 8:30 AM & 5:30 PM IST auto-sync (FREE)
├── scripts/update_ipos.py               # Python 3.12 stdlib sync script (0 pip installs!)
├── data/user_overrides.json             # RHP ratios / notes (auto-sync ke baad bhi safe!)
├── public/
│   ├── index.html                       # Auto-updating PWA web app (Hinglish + EN)
│   ├── manifest.json                    # Phone home-screen install support
│   ├── sw.js                            # Network-first caching for daily data
│   ├── icon.svg
│   └── data/ipos.json                   # Daily updated IPO database
├── server.py                            # Live backend + 12h background scheduler
└── .env.example                         # Optional third-party IPO API config
```

## Option 1: 100% Free Hosting + Roj Automatic Update (GitHub Pages + Actions)

1. Live App URL (GitHub Pages): `https://om6682-lang.github.io/ipo-profit-check/`
2. GitHub repo → **Settings → Pages** → Source: **GitHub Actions** (automatic deploy from `public/` via `.github/workflows/pages.yml`).
3. GitHub repo → **Actions → Daily IPO Auto-Update** enable karein.
4. *(Recommended for 100% reliable cloud fetch)*: NSE kabhi-kabhi cloud IPs ko block karta hai. **Settings → Secrets and variables → Actions** me apni koi third-party IPO JSON API add karein:
   - `IPO_API_URL` (e.g. `https://api.ipoalerts.in/...`)
   - `IPO_API_KEY`
   - `IPO_API_HEADER` (`x-api-key` ya `Authorization`)
5. Ab roz **8:30 AM IST** aur **5:30 PM IST** par app automatically naye IPOs, price bands, dates, subscription status update karega aur lifecycle status (`upcoming` → `open` → `closed` → `listed`) badal dega!
6. Phone me site open karke **"Add to Home Screen"** dabayein — native app jaisa chalega.

## Option 2: Apne Computer / VPS Par Chalayein (Live Backend + Scheduler)

```bash
cd ipo-auto-app
python3 server.py
```
- Open: `http://localhost:8080`
- Background thread har **12 ghante** (`AUTO_SYNC_HOURS`) me `scripts/update_ipos.py` chalayega.
- App me **`↻ Refresh Now`** button dabane par turant live sync trigger hota hai.
- **Note:** Residential Indian internet se NSE ka public endpoint seedhe kaam karne ka chance cloud server se kaafi zyada hota hai.

## Manual Sync Test

```bash
python3 scripts/update_ipos.py
```

## Important Disclaimer & SEBI Advisory
- Yeh app education aur analysis ke liye hai — **SEBI-registered investment advice nahi hai**.
- SEBI ke 23 Nov 2026 advisory ke anusaar **Grey Market Premium (GMP)** unofficial hai aur platforms par band ho sakta hai — isliye is app ka scoring engine **bina GMP ke bhi** (QIB/NII/Retail subscription, Financials, P/E Valuation aur Fresh vs OFS par) kaam karta hai.
