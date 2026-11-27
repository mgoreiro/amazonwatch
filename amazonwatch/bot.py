from __future__ import annotations

import asyncio
import html
import logging
import random

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from . import config
from .db import DB
from .scraper import Scraper, ScrapeError, extract_url

log = logging.getLogger("amazonwatch")
db: DB
scraper = Scraper()
SPARK = "▁▂▃▄▅▆▇█"
FAILS_BEFORE_ALERT = 6

HELP = (
    "<b>AmazonWatch</b>\n"
    "Envíame un enlace de Amazon y vigilaré su precio.\n\n"
    "/add &lt;enlace&gt; – vigilar un producto\n"
    "/list – productos vigilados\n"
    "/history &lt;id&gt; – evolución del precio\n"
    "/chart &lt;id&gt; – gráfica histórica (CamelCamelCamel)\n"
    "/target &lt;id&gt; &lt;precio&gt; – avisar solo al bajar de ese precio (0 = quitar)\n"
    "/remove &lt;id&gt; – dejar de vigilar\n"
    "/check – comprobar ahora todos los precios\n"
    "/id – tu chat id"
)


def fmt(price, cur="") -> str:
    if price is None:
        return "no disponible"
    s = f"{price:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} {cur}".strip()


def esc(s) -> str:
    return html.escape(str(s))


def allowed(update: Update) -> bool:
    if not config.ALLOWED_CHAT_IDS:
        return True
    return update.effective_chat.id in config.ALLOWED_CHAT_IDS


def guarded(fn):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not allowed(update):
            await update.effective_message.reply_text("No autorizado.")
            return
        await fn(update, ctx)

    return wrapper


def link(p) -> str:
    return f"https://www.{p['domain']}/dp/{p['asin']}"


async def start(update: Update, ctx):
    await update.message.reply_text(HELP, parse_mode=ParseMode.HTML)


async def my_id(update: Update, ctx):
    await update.message.reply_text(f"Tu chat id: {update.effective_chat.id}")


async def add_url(update: Update, url: str):
    msg = await update.message.reply_text("Consultando Amazon…")
    chat_id = update.effective_chat.id
    try:
        asin, domain = await asyncio.to_thread(scraper.resolve, url)
        prod = await asyncio.to_thread(scraper.fetch, asin, domain)
    except ScrapeError as e:
        await msg.edit_text(f"❌ {e}")
        return
    pid = db.add_product(chat_id, asin, domain, prod.title, prod.currency, prod.price)
    if pid is None:
        await msg.edit_text("Ya estás vigilando ese producto (/list).")
        return
    await msg.edit_text(
        f"✅ Añadido #{pid}\n<b>{esc(prod.title)}</b>\nPrecio actual: <b>{esc(fmt(prod.price, prod.currency))}</b>\n"
        f"Revisaré el precio cada {config.CHECK_INTERVAL_MIN} min.",
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


@guarded
async def add(update: Update, ctx):
    url = extract_url(" ".join(ctx.args)) if ctx.args else None
    if not url:
        await update.message.reply_text("Uso: /add <enlace de Amazon>")
        return
    await add_url(update, url)


@guarded
async def on_text(update: Update, ctx):
    url = extract_url(update.message.text or "")
    if url:
        await add_url(update, url)
    else:
        await update.message.reply_text("Envíame un enlace de Amazon o usa /help.")


@guarded
async def list_(update: Update, ctx):
    rows = db.list_products(update.effective_chat.id)
    if not rows:
        await update.message.reply_text("No vigilas ningún producto. Envíame un enlace.")
        return
    out = []
    for p in rows:
        t = f" · objetivo {fmt(p['target_price'], p['currency'])}" if p["target_price"] else ""
        out.append(
            f"#{p['id']} <a href=\"{link(p)}\">{esc(p['title'][:60])}</a>\n"
            f"   {esc(fmt(p['last_price'], p['currency']))}{esc(t)}"
        )
    await update.message.reply_text("\n".join(out), parse_mode=ParseMode.HTML, disable_web_page_preview=True)


def _pid(ctx) -> int | None:
    try:
        return int(ctx.args[0].lstrip("#"))
    except (IndexError, ValueError):
        return None


@guarded
async def history(update: Update, ctx):
    pid = _pid(ctx)
    p = db.get_product(update.effective_chat.id, pid) if pid else None
    if not p:
        await update.message.reply_text("Uso: /history <id> (ver ids en /list)")
        return
    rows = db.history(p["id"])
    vals = [r["price"] for r in rows if r["price"] is not None]
    lines = [f"<b>{esc(p['title'][:80])}</b>"]
    if vals:
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1
        lines.append("<code>" + "".join(SPARK[int((v - lo) / span * 7)] for v in vals) + "</code>")
        lines.append(f"Mín {fmt(lo, p['currency'])} · Máx {fmt(hi, p['currency'])}")
    lines.append("")
    for r in rows[-15:]:
        lines.append(f"{r['checked_at'][:16]}  {esc(fmt(r['price'], p['currency']))}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


CCC = {"amazon.es": "es", "amazon.com": "www", "amazon.co.uk": "uk", "amazon.de": "de",
       "amazon.fr": "fr", "amazon.it": "it", "amazon.ca": "ca", "amazon.com.au": "au"}


@guarded
async def chart(update: Update, ctx):
    """Gráfica histórica de CamelCamelCamel (no hay API oficial: se usa su imagen pública)."""
    pid = _pid(ctx)
    p = db.get_product(update.effective_chat.id, pid) if pid else None
    if not p:
        await update.message.reply_text("Uso: /chart <id> (ver ids en /list)")
        return
    sub = CCC.get(p["domain"])
    if not sub:
        await update.message.reply_text("CamelCamelCamel no cubre esta tienda.")
        return
    page = f"https://{sub}.camelcamelcamel.com/product/{p['asin']}"
    img = (f"https://charts.camelcamelcamel.com/{'us' if sub == 'www' else sub}/{p['asin']}/amazon.png"
           "?force=1&zero=0&w=855&h=513&desired=false&legend=1&ilt=1&tp=all&fo=0&lang=es")
    try:
        r = await asyncio.to_thread(scraper.client.get, img, headers=scraper._headers())
        if r.status_code != 200 or "image" not in r.headers.get("content-type", ""):
            raise ValueError(r.status_code)
        await update.message.reply_photo(r.content, caption=f"{p['title'][:150]}\n{page}")
    except Exception as e:
        log.warning("chart #%s: %s", p["id"], e)
        await update.message.reply_text(f"No pude obtener la gráfica. Mírala aquí: {page}")


@guarded
async def target(update: Update, ctx):
    pid = _pid(ctx)
    try:
        val = float(ctx.args[1].replace(",", "."))
    except (IndexError, ValueError):
        val = None
    if not pid or val is None:
        await update.message.reply_text("Uso: /target <id> <precio>  (0 para quitarlo)")
        return
    ok = db.set_target(update.effective_chat.id, pid, val or None)
    await update.message.reply_text("Hecho." if ok else "Id no encontrado.")


@guarded
async def remove(update: Update, ctx):
    pid = _pid(ctx)
    ok = bool(pid) and db.remove_product(update.effective_chat.id, pid)
    await update.message.reply_text("Eliminado." if ok else "Uso: /remove <id>")


async def check_product(app: Application, p) -> None:
    try:
        prod = await asyncio.to_thread(scraper.fetch, p["asin"], p["domain"])
    except ScrapeError as e:
        n = db.record_failure(p["id"])
        log.warning("#%s fallo (%s): %s", p["id"], n, e)
        if n == FAILS_BEFORE_ALERT:
            await app.bot.send_message(
                p["chat_id"], f"⚠️ No consigo leer el precio de #{p['id']} ({e}). Sigo intentándolo."
            )
        return
    old, new = p["last_price"], prod.price
    changed = old != new
    db.record_check(p["id"], new, changed)
    if not changed:
        return
    title = f"<a href=\"{link(p)}\">{esc(p['title'][:80])}</a>"
    if new is None:
        text = f"⛔ <b>No disponible</b>\n{title}"
    elif old is None:
        text = f"🔔 <b>Vuelve a estar disponible</b> a {esc(fmt(new, prod.currency))}\n{title}"
    else:
        diff = new - old
        pct = diff / old * 100
        icon = "📉" if diff < 0 else "📈"
        text = f"{icon} <b>{esc(fmt(old, prod.currency))} → {esc(fmt(new, prod.currency))}</b> ({pct:+.1f}%)\n{title}"
        tgt = p["target_price"]
        if tgt and new > tgt:
            return  # con objetivo definido, solo se avisa al estar por debajo
        if tgt:
            text += f"\n🎯 ¡Por debajo de tu objetivo ({esc(fmt(tgt, prod.currency))})!"
    await app.bot.send_message(p["chat_id"], text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


async def check_all(app: Application, chat_id: int | None = None) -> None:
    rows = db.list_products(chat_id)
    for i, p in enumerate(rows):
        if i:
            await asyncio.sleep(random.uniform(4, 12))  # no ir a ráfagas contra Amazon
        try:
            await check_product(app, p)
        except Exception:
            log.exception("Error revisando #%s", p["id"])


async def job(ctx: ContextTypes.DEFAULT_TYPE):
    await check_all(ctx.application)


@guarded
async def check_now(update: Update, ctx):
    await update.message.reply_text("Revisando… te aviso si hay cambios.")
    await check_all(ctx.application, update.effective_chat.id)
    await update.message.reply_text("Revisión terminada. (/list para ver precios)")


def main() -> None:
    global db
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not config.TOKEN:
        raise SystemExit("Falta TELEGRAM_BOT_TOKEN (ver .env.example)")
    if not config.ALLOWED_CHAT_IDS:
        log.warning("ALLOWED_CHAT_IDS vacío: cualquiera que encuentre el bot puede usarlo")
    db = DB(config.DB_PATH)
    app = Application.builder().token(config.TOKEN).build()
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("id", my_id))
    app.add_handler(CommandHandler("add", add))
    app.add_handler(CommandHandler("list", list_))
    app.add_handler(CommandHandler("history", history))
    app.add_handler(CommandHandler("chart", chart))
    app.add_handler(CommandHandler("target", target))
    app.add_handler(CommandHandler("remove", remove))
    app.add_handler(CommandHandler("check", check_now))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.job_queue.run_repeating(job, interval=config.CHECK_INTERVAL_MIN * 60, first=60)
    app.run_polling()
