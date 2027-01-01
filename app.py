
import os
import requests
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="TRADING GPT BOT")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

API_URL = "https://otcharts.com/v1/candles"


def ema(values, period):
    result = []
    alpha = 2 / (period + 1)
    current = values[0]
    for value in values:
        current = alpha * value + (1 - alpha) * current
        result.append(current)
    return result


def calculate_rsi(values, period=14):
    if len(values) <= period:
        return None
    changes = [values[i] - values[i-1]
               for i in range(1, len(values))]
    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period-1) + gains[i]) / period
        avg_loss = (avg_loss * (period-1) + losses[i]) / period

    if avg_loss == 0:
        return 100
    return 100 - (100 / (1 + avg_gain / avg_loss))


@app.get("/")
def home():
    return {"status": "online", "bot": "TRADING GPT BOT"}


@app.get("/api/analyze")
def analyze(symbol: str = "EURUSD_otc"):
    key = os.getenv("OTCHARTS_API_KEY")
    if not key:
        raise HTTPException(503, "API key not configured")

    try:
        response = requests.get(
            API_URL,
            params={
                "venue": "otc",
                "symbol": symbol,
                "tf": 60,
                "limit": 120
            },
            headers={
                "Authorization": f"Bearer {key}",
                "User-Agent": "TradingGPTBot/1.0"
            },
            timeout=20
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException:
        raise HTTPException(502, "Market data unavailable")

    candles = data.get("candles", [])
    if len(candles) < 60:
        raise HTTPException(503, "Not enough real candles")

    if data.get("gaps", {}).get("missingBars", 0) > 0:
        raise HTTPException(503, "Market data has missing candles")

    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]

    macd_line = ema(closes, 12)
    slow_line = ema(closes, 26)
    macd = [a-b for a, b in zip(macd_line, slow_line)]
    signal = ema(macd, 9)
    histogram = macd[-1] - signal[-1]

    rsi = calculate_rsi(closes, 14)

    upper = max(highs[-20:])
    lower = min(lows[-20:])
    middle = (upper + lower) / 2
    price = closes[-1]

    votes = 0
    reasons = []

    if histogram > 0:
        votes += 1
        reasons.append("MACD إيجابي")
    elif histogram < 0:
        votes -= 1
        reasons.append("MACD سلبي")

    if rsi is not None:
        if 50 < rsi < 70:
            votes += 1
            reasons.append("RSI يدعم الصعود")
        elif 30 < rsi < 50:
            votes -= 1
            reasons.append("RSI يدعم الهبوط")
        else:
            reasons.append("RSI في منطقة متطرفة")

    if price > middle:
        votes += 1
        reasons.append("السعر فوق منتصف Donchian")
    elif price < middle:
        votes -= 1
        reasons.append("السعر تحت منتصف Donchian")

    direction = "WAIT"
    if votes == 3:
        direction = "UP"
    elif votes == -3:
        direction = "DOWN"

    confidence = round(abs(votes) / 3 * 100)

    return {
        "symbol": symbol,
        "timeframe": "1 minute",
        "direction": direction,
        "confidence_score": confidence,
        "price": price,
        "MACD_histogram": histogram,
        "RSI": round(rsi, 2) if rsi is not None else None,
        "Donchian_upper": upper,
        "Donchian_lower": lower,
        "reasons": reasons,
        "candles_used": len(candles),
        "real_data": True,
        "warning": "Score is not a proven win probability."
    }
