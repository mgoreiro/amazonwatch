# AmazonWatch

Bot de Telegram que vigila precios de Amazon y te avisa cuando cambian. Pensado para correr en una Orange Pi (o cualquier Linux). Usa SQLite, sin servicios externos.

## Uso
- Envía al bot un enlace de Amazon (también `amzn.to`/`a.co`) o `/add <enlace>`.
- **Foto:** envía una foto del producto; una IA (Gemini gratis o Anthropic) lo identifica, se busca en Amazon y eliges el resultado correcto con un botón. Necesita `GEMINI_API_KEY` o `ANTHROPIC_API_KEY` (ver configuración). La foto se envía al proveedor.
- El bot rellena el botón «Menú» de Telegram con sus comandos.
- `/list`, `/history <id>` (sparkline + últimos precios), `/chart <id>` (gráfica histórica de CamelCamelCamel), `/target <id> <precio>`, `/remove <id>`, `/check`, `/id`.
- Cada `CHECK_INTERVAL_MIN` minutos se revisan todos los productos (con pausas aleatorias entre ellos) y se avisa de cada cambio, de que deje de estar disponible o de que baje del precio objetivo.

## Paquete Debian (recomendado)
```bash
python3 packaging/build_deb.py          # genera dist/amazonwatch_1.2.0_all.deb (no necesita dpkg)
scp dist/*.deb orangepi:/tmp/
sudo apt install /tmp/amazonwatch_1.2.0_all.deb    # necesita red: crea un venv e instala las dependencias
sudo nano /etc/amazonwatch/amazonwatch.env         # token y chat id
sudo systemctl restart amazonwatch && journalctl -u amazonwatch -f
```
Instala en `/usr/lib/amazonwatch`, datos en `/var/lib/amazonwatch`, servicio systemd con usuario propio. `apt remove` conserva config y datos; `apt purge` los borra.

## Instalación manual
```bash
sudo mkdir -p /opt/amazonwatch && sudo chown $USER /opt/amazonwatch
cp -r . /opt/amazonwatch && cd /opt/amazonwatch
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # edita: token de @BotFather, tu chat id (/id), intervalo
.venv/bin/python -m amazonwatch      # prueba a mano
sudo cp amazonwatch.service /etc/systemd/system/   # ajusta User=
sudo systemctl enable --now amazonwatch
journalctl -u amazonwatch -f
```

## Logs
Los errores de la IA (timeouts, cuota, modelo retirado, respuestas ilegibles) se guardan en `AI_LOG_FILE`
(en el paquete Debian: `/var/log/amazonwatch/ai.log`, rotativo). Ver: `sudo tail -f /var/log/amazonwatch/ai.log`.
El resto de mensajes del bot van al journal: `journalctl -u amazonwatch`.

## Limitaciones
- El historial empieza cuando añades el producto: Amazon no expone histórico. (Para histórico previo habría que integrar Keepa, que requiere API de pago.)
- Amazon puede mostrar un captcha si se consulta demasiado; por eso el intervalo por defecto es de 60 min. Si falla 6 veces seguidas el bot te avisa.
- El scraping depende del HTML de Amazon; si cambia, ajusta `PRICE_SELECTORS` en `amazonwatch/scraper.py`.

Tests: `pip install pytest && pytest`

## Licencia
GPL-3.0-or-later. Ver [LICENSE](LICENSE).
