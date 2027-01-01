import os
import math
import requests
from typing import Any
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="TRADING GPT BOT", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

API_URL = "https://otcharts.com/v1/candles"


def ema(values: list[float], period: int) -> list[float]:
    alpha = 2 / (period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def calculate_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(x, 0.0) for x in changes]
    losses = [max(-x, 0.0) for x in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(changes)):
        avg_gain = ((period - 1) * avg_gain + gains[i]) / period
        avg_loss = ((period - 1) * avg_loss + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def calculate_adx(highs, lows, closes, period=14):
    if len(closes) < 2 * period + 1:
        return None, None, None
    trs, plus_dm, minus_dm = [], [], []
    for i in range(1, len(closes)):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        trs.append(max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        ))
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)

    atr = sum(trs[:period])
    plus = sum(plus_dm[:period])
    minus = sum(minus_dm[:period])
    dx_values = []
    for i in range(period, len(trs)):
        if i > period:
            atr = atr - atr / period + trs[i]
            plus = plus - plus / period + plus_dm[i]
            minus = minus - minus / period + minus_dm[i]
        pdi = 0.0 if atr == 0 else 100 * plus / atr
        mdi = 0.0 if atr == 0 else 100 * minus / atr
        denom = pdi + mdi
        dx_values.append(0.0 if denom == 0 else 100 * abs(pdi - mdi) / denom)

    if len(dx_values) < period:
        return None, None, None
    adx = sum(dx_values[:period]) / period
    for value in dx_values[period:]:
        adx = ((period - 1) * adx + value) / period
    pdi = 0.0 if atr == 0 else 100 * plus / atr
    mdi = 0.0 if atr == 0 else 100 * minus / atr
    return adx, pdi, mdi


@app.get("/")
def home() -> dict[str, str]:
    return {"status": "online", "bot": "TRADING GPT BOT"}


@app.get("/api/analyze")
def analyze(symbol: str = Query(default="EURUSD_otc", min_length=3, max_length=40)) -> dict[str, Any]:
    key = os.getenv("OTCHARTS_API_KEY")
    if not key:
        raise HTTPException(503, "OTCHARTS_API_KEY is not configured in Render Environment.")

    try:
        response = requests.get(
            API_URL,
            params={"venue": "otc", "symbol": symbol, "tf": 60, "limit": 120},
            headers={
                "Authorization": f"Bearer {key}",
                "User-Agent": "TradingGPTBot/1.0",
            },
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", 502)
        body = getattr(getattr(exc, "response", None), "text", "") or str(exc)
        raise HTTPException(
            status if 400 <= status < 600 else 502,
            f"OTCharts request failed: {body[:500]}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(502, "OTCharts returned invalid JSON.") from exc

    candles = data.get("candles", []) if isinstance(data, dict) else []
    if not isinstance(candles, list) or len(candles) < 60:
        raise HTTPException(503, "Not enough candle data received from OTCharts.")

    try:
        closes = [float(c["close"]) for c in candles]
        highs = [float(c["high"]) for c in candles]
        lows = [float(c["low"]) for c in candles]
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, "Candle data is missing valid OHLC values.") from exc

    if not all(math.isfinite(x) for series in (closes, highs, lows) for x in series):
        raise HTTPException(502, "Candle data contains invalid prices.")

    macd_line = [
        fast - slow for fast, slow in zip(ema(closes, 12), ema(closes, 26))
    ]
    signal_line = ema(macd_line, 9)
    histogram = macd_line[-1] - signal_line[-1]
    rsi = calculate_rsi(closes, 14)
    adx, plus_di, minus_di = calculate_adx(highs, lows, closes, 14)

    votes = 0
    reasons = []
    if histogram > 0:
        votes += 1
        reasons.append("MACD إيجابي")
    elif histogram < 0:
        votes -= 1
        reasons.append("MACD سلبي")
    else:
        reasons.append("MACD محايد")

    if rsi is not None:
        if 50 < rsi < 70:
            votes += 1
            reasons.append("RSI يميل للصعود")
        elif 30 < rsi < 50:
            votes -= 1
            reasons.append("RSI يميل للهبوط")
        elif rsi >= 70:
            reasons.append("RSI في منطقة تشبع شرائي")
        else:
            reasons.append("RSI في منطقة تشبع بيعي")

    if adx is not None:
        if adx >= 20 and plus_di > minus_di:
            votes += 1
            reasons.append("ADX يؤكد قوة الاتجاه الصاعد")
        elif adx >= 20 and minus_di > plus_di:
            votes -= 1
            reasons.append("ADX يؤكد قوة الاتجاه الهابط")
        else:
            reasons.append("ADX لا يؤكد اتجاهاً قوياً")

    direction = "UP" if votes >= 2 else "DOWN" if votes <= -2 else "WAIT"
    return {
        "symbol": symbol,
        "timeframe": "1 minute",
        "direction": direction,
        "confidence_score": round(abs(votes) / 3 * 100),
        "price": closes[-1],
        "MACD_histogram": round(histogram, 8),
        "RSI": round(rsi, 2) if rsi is not None else None,
        "ADX": round(adx, 2) if adx is not None else None,
        "plus_DI": round(plus_di, 2) if plus_di is not None else None,
        "minus_DI": round(minus_di, 2) if minus_di is not None else None,
        "reasons": reasons,
        "candles_used": len(candles),
        "real_data": True,
        "warning": "Confidence score is indicator agreement, not a proven win probability.",
    }
