# KSMTrade Lens (Android app via installable web app)

Files (keep all 7 together in ONE folder, no subfolders): main.py, requirements.txt, index.html, manifest.json, sw.js, README.md

## Deploy from your phone (free)
1. Create a free account on github.com (phone browser is fine). Tap + > New repository, name it marketlens.
2. In the repo tap Add file > Upload files, pick the files above, then Commit.
3. Create a free account on render.com > New > Web Service > connect your GitHub repo.
   - Runtime: Python
   - Build command: pip install -r requirements.txt
   - Start command: uvicorn main:app --host 0.0.0.0 --port $PORT
   - Plan: Free
4. When deploy finishes you get a link like https://marketlens-xxxx.onrender.com

## Install on Android
Open the link in Chrome > menu (three dots) > Install app (or Add to Home screen). It opens full screen like a normal app.
Free Render servers sleep after inactivity, so the first open can take about 30 seconds.

## Make a real .apk later
Go to pwabuilder.com on your phone, paste your link, and choose Android package.

## Data sources and limits
- Prices and charts: Yahoo Finance for NSE (.NS) and BSE (.BO), delayed. Not tick-by-tick live.
- News: Google News RSS (aggregates Times of India, India Today, Economic Times, Reuters etc.) and r/IndianStockMarket when reachable.
- Outlook score: trend, RSI, 20-day momentum and headline sentiment. Not a guaranteed forecast.
- For true live prices and your own orders, add a broker API (Angel One SmartAPI, Zerodha Kite) in a later phase.
