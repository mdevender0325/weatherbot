# India Rainfall Telegram Bot

A rainfall-only Telegram bot for Indian villages, towns, and cities. It reports:

- rainfall right now
- today's rain probability and expected millimetres
- next 12-hour rainfall forecast
- three-day rainfall forecast
- simple rain-level classification
- rain-based farming advice
- Telegram location-pin support

## Environment variables

Create a local `.env` file (never upload it to GitHub):

```env
TELEGRAM_BOT_TOKEN=your_telegram_token
WEATHER_API_KEY=your_weatherapi_key
```

## Run locally

```bash
pip install -r requirements.txt
python bot.py
```

Stop the local bot before starting Render. Telegram permits only one polling copy per token.

## Render deployment

Create a **Web Service** from the GitHub repository and set:

- Build Command: `pip install -r requirements.txt`
- Start Command: `python bot.py`
- Health Check Path: `/`

Add `TELEGRAM_BOT_TOKEN` and `WEATHER_API_KEY` under Render Environment. Do not add a `PORT` value; Render provides it automatically.

The bot uses a small built-in HTTP health server, so Flask, Waitress, Gunicorn, and OpenAI are not required.
