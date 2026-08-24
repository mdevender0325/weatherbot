import asyncio
import json
import os
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import requests
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)


load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "").strip()
WEATHER_API_URL = "https://api.weatherapi.com/v1"


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "ok", "service": "rainfall-bot"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def run_health_server():
    port = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    print(f"Health server listening on port {port}")
    server.serve_forever()


def start_health_server():
    Thread(target=run_health_server, daemon=True).start()


def api_get(endpoint, **params):
    try:
        response = requests.get(
            f"{WEATHER_API_URL}/{endpoint}",
            params={"key": WEATHER_API_KEY, **params},
            timeout=20,
        )
        data = response.json()
    except requests.Timeout:
        return {"ok": False, "code": "TIMEOUT"}
    except requests.RequestException:
        return {"ok": False, "code": "CONNECTION"}
    except ValueError:
        return {"ok": False, "code": "INVALID_RESPONSE"}

    if response.status_code != 200:
        error = data.get("error", {})
        return {
            "ok": False,
            "code": error.get("code", "API_ERROR"),
            "message": error.get("message", "Weather service error"),
        }
    return {"ok": True, "data": data}


def find_indian_location(place):
    # Adding India first improves village matching and avoids foreign cities.
    for query in (f"{place}, India", place):
        result = api_get("search.json", q=query)
        if not result["ok"]:
            return result
        for item in result["data"]:
            if item.get("country", "").casefold() == "india":
                return {
                    "ok": True,
                    "query": f"{item['lat']},{item['lon']}",
                }
    return {"ok": False, "code": 1006}


def fetch_rain_data(place, coordinates=False):
    query = place
    if not coordinates:
        location = find_indian_location(place)
        if not location["ok"]:
            return location
        query = location["query"]

    result = api_get(
        "forecast.json",
        q=query,
        days=3,
        aqi="no",
        alerts="no",
    )
    if not result["ok"]:
        return result

    country = result["data"].get("location", {}).get("country", "")
    if country.casefold() != "india":
        return {"ok": False, "code": "NOT_INDIA"}
    return result


async def get_rain_data(place, coordinates=False):
    return await asyncio.to_thread(fetch_rain_data, place, coordinates)


def error_text(result):
    code = result.get("code")
    if code == 1002:
        return "❌ WEATHER_API_KEY is missing in Render."
    if code == 2006:
        return "❌ WEATHER_API_KEY is invalid. Create a valid key at WeatherAPI.com."
    if code == 2007:
        return "❌ WeatherAPI request limit has been reached. Try again later."
    if code == 1006:
        return (
            "❌ Village or city not found.\n\n"
            "Enter: Village, District, State\n"
            "Example: Marripally Gudem, Hanamkonda, Telangana"
        )
    if code == "NOT_INDIA":
        return "🇮🇳 Please enter an Indian village, town, or city."
    if code == "TIMEOUT":
        return "❌ Rain service timed out. Please try again."
    if code == "CONNECTION":
        return "❌ Could not connect to the rain service. Please try again."
    return f"❌ {result.get('message', 'Rain information is unavailable.')}"


def rain_level(mm, chance):
    if mm >= 64.5:
        return "🔴 Very heavy rain"
    if mm >= 15.6:
        return "🟠 Heavy rain"
    if mm >= 7.6:
        return "🟡 Moderate rain"
    if mm >= 2.5:
        return "🌦️ Light rain"
    if chance >= 70:
        return "🌧️ High chance of rain"
    if chance >= 40:
        return "🌦️ Medium chance of rain"
    return "☀️ Low chance of rain"


def farmer_rain_advice(mm, chance):
    advice = []
    if mm >= 25:
        advice.append("🌊 Clear field drains and protect seeds and fertilizer from water.")
    if mm >= 5 or chance >= 70:
        advice.append("🚿 Avoid irrigation until you check actual soil moisture.")
    else:
        advice.append("🚿 Check soil moisture before irrigation; useful rain is not strongly expected.")
    if mm >= 2.5 or chance >= 50:
        advice.append("🧪 Avoid pesticide or fertilizer spraying because rain may wash it away.")
    else:
        advice.append("🧪 Rain risk is lower, but check the sky before spraying.")
    if mm >= 64.5:
        advice.append("🚨 Very heavy rain risk: avoid low-lying fields and follow local warnings.")
    return "\n".join(advice)


def current_and_today_report(data):
    location = data["location"]
    current = data["current"]
    today = data["forecast"]["forecastday"][0]["day"]
    chance = int(today.get("daily_chance_of_rain", 0))
    total = float(today.get("totalprecip_mm", 0))
    current_mm = float(current.get("precip_mm", 0))
    last_updated = current.get("last_updated", "Not available")

    return (
        "🌧️ RAINFALL REPORT\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📍 {location.get('name')}, {location.get('region')}\n"
        f"🕒 Local time: {location.get('localtime')}\n"
        f"🔄 Last updated: {last_updated}\n\n"
        "🌦️ CURRENT RAIN\n"
        f"Rain now: {current_mm:.1f} mm\n"
        f"Condition: {current.get('condition', {}).get('text', 'Unknown')}\n\n"
        "📅 TODAY'S RAIN\n"
        f"Rain chance: {chance}%\n"
        f"Expected total: {total:.1f} mm\n"
        f"Rain level: {rain_level(total, chance)}\n\n"
        "🚜 RAIN-BASED FARMER ADVICE\n"
        f"{farmer_rain_advice(total, chance)}"
    )


def hourly_report(data):
    now_epoch = data["location"].get("localtime_epoch", 0)
    hours = []
    for day in data["forecast"]["forecastday"]:
        for hour in day.get("hour", []):
            if hour.get("time_epoch", 0) >= now_epoch:
                hours.append(hour)
            if len(hours) == 12:
                break
        if len(hours) == 12:
            break

    lines = ["⏰ NEXT 12 HOURS", "━━━━━━━━━━━━━━━━━━━━"]
    for hour in hours:
        time_text = hour.get("time", "")
        display = time_text[-5:] if len(time_text) >= 5 else time_text
        chance = int(hour.get("chance_of_rain", 0))
        mm = float(hour.get("precip_mm", 0))
        lines.append(f"{display}  |  chance {chance:>3}%  |  rain {mm:.1f} mm")
    return "\n".join(lines)


def three_day_report(data):
    lines = ["📆 THREE-DAY RAIN FORECAST", "━━━━━━━━━━━━━━━━━━━━"]
    for item in data["forecast"]["forecastday"]:
        day = item["day"]
        try:
            date = datetime.strptime(item["date"], "%Y-%m-%d").strftime("%a, %d %b")
        except ValueError:
            date = item["date"]
        chance = int(day.get("daily_chance_of_rain", 0))
        mm = float(day.get("totalprecip_mm", 0))
        lines.extend([
            "",
            f"📅 {date}",
            f"Chance: {chance}%",
            f"Expected rain: {mm:.1f} mm",
            f"Level: {rain_level(mm, chance)}",
        ])
    return "\n".join(lines)


async def send_report(update, place, coordinates=False):
    status = await update.effective_message.reply_text("🔎 Checking rainfall information...")
    result = await get_rain_data(place, coordinates)
    if not result["ok"]:
        await status.edit_text(error_text(result))
        return

    try:
        await status.delete()
    except Exception:
        pass

    data = result["data"]
    for text in (current_and_today_report(data), hourly_report(data), three_day_report(data)):
        await update.effective_message.reply_text(text)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "🌧️ INDIA RAINFALL BOT\n\n"
        "Send an Indian village, town, or city name.\n\n"
        "Example:\n"
        "Marripally Gudem, Hanamkonda, Telangana\n\n"
        "You can also use:\n"
        "/rain Hyderabad\n\n"
        "For the most accurate result, share your Telegram location pin."
    )


async def rain_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    place = " ".join(context.args).strip()
    if not place:
        await update.effective_message.reply_text("Enter a place. Example: /rain Warangal")
        return
    await send_report(update, place)


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    place = update.effective_message.text.strip()
    if len(place) < 2 or not any(character.isalpha() for character in place):
        await update.effective_message.reply_text("❌ Enter a valid village, town, or city name.")
        return
    await send_report(update, place)


async def location_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    location = update.effective_message.location
    await send_report(update, f"{location.latitude},{location.longitude}", coordinates=True)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    if "Conflict" in str(context.error):
        print("Telegram conflict: stop every other copy of this bot.")
    else:
        print(f"Telegram error: {context.error}")


def main():
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")
    if not WEATHER_API_KEY:
        raise RuntimeError("WEATHER_API_KEY is missing")

    start_health_server()
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", start_command))
    application.add_handler(CommandHandler("rain", rain_command))
    application.add_handler(MessageHandler(filters.LOCATION, location_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    application.add_error_handler(error_handler)
    print("Rainfall Telegram bot is running")
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
