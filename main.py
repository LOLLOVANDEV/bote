import telebot
from telebot import types
import json
import psycopg
import requests
import io
from pydub import AudioSegment

# ================== CONFIG ==================
with open("config.json", "r", encoding="utf-8") as f:
    config = json.load(f)

BOT_TOKEN = config["TELEGRAM_TOKEN"]
ELEVEN_API_KEY = config["ELEVEN_API_KEY"]
DB_CONF = {
    "host": config["DB_HOST"],
    "dbname": config["DB_NAME"],
    "user": config["DB_USER"],
    "password": config["DB_PASS"]
}
ADMINS = config["ADMINS"]

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# ================== DATABASE ==================
def db_conn():
    return psycopg.connect(
        host=DB_CONF["host"],
        dbname=DB_CONF["dbname"],
        user=DB_CONF["user"],
        password=DB_CONF["password"],
        autocommit=True
    )

def get_user_data(user_id: int):
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, quota, usage FROM utenti WHERE id = %s;", (user_id,))
        row = cur.fetchone()
        if row:
            return {"id": row[0], "quota": int(row[1] or 0), "usati": int(row[2] or 0)}
        cur.execute(
            "INSERT INTO utenti (id, usage, quota) VALUES (%s, %s, %s) RETURNING id, quota, usage;",
            (user_id, 0, 0)
        )
        new_row = cur.fetchone()
        return {"id": new_row[0], "quota": int(new_row[1] or 0), "usati": int(new_row[2] or 0)}

def get_existing_user(user_id: int):
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, quota, usage FROM utenti WHERE id = %s;", (user_id,))
        row = cur.fetchone()
        if row:
            return {"id": row[0], "quota": int(row[1] or 0), "usati": int(row[2] or 0)}
        return None

def update_usage(user_id: int, chars: int):
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE utenti SET usage = COALESCE(usage,0) + %s WHERE id = %s;", (chars, user_id))

def set_quota(user_id: int, quota: int):
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE utenti SET quota = %s, usage = 0 WHERE id = %s;",
            (quota, user_id)
        )

# ================== BOT BUTTONS ==================
def main_buttons():
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("📝 Guida al bot", url="https://telegra.ph/GUIDA-ALLUSO-DI-EWHORINGAUDIOBOT-09-11"),
        types.InlineKeyboardButton("📨 Contattami", url="https://t.me/stabbato")
    )
    return kb

# ================== ELEVENLABS VOICES ==================
VOICES = {
    "🎙 Francesca": {"id": "BUMv41bukuQg8aLm77pp", "stability": "normal"},
    "🎙 Jessica": {"id": "Kq9pDHHIMmJsG9PEqOtv", "stability": "normal"},
    "🎙 Cristina": {"id": "8ftlfIEYnEkYY6iLanUO", "stability": "normal"},
    "🎙 Sara": {"id": "IOyj8WtBHdke2FjQgGAr", "stability": "normal"},
    "🎙 Bella": {"id": "xctasy8XvGp2cVO9HL9k", "stability": "normal"},
    "🎙 Lily": {"id": "wtpyr4iAv11inNKbNVQg", "stability": "normal"},
    "🎙 Elli": {"id": "rZR7NRayxfYHWmxVR2R5", "stability": "normal"},
    "🎙 Simona": {"id": "qFkfTOxH5FWOo39H0lIH", "stability": "normal"},
    "🎙 Irene": {"id": "loBVMhavpA1MvAK4c6UY", "stability": "normal"}
}

user_texts = {}

# ================== GENERAZIONE AUDIO ==================
def generate_audio(voice_name: str, text: str) -> bytes:
    v = VOICES[voice_name]
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{v['id']}"
    headers = {
        "xi-api-key": ELEVEN_API_KEY,
        "Accept": "audio/mpeg",
        "Content-Type": "application/json"
    }
    payload = {
        "text": text,
        "model_id": "eleven_v3",
        "stability": v.get("stability", "normal")
    }
    try:
        with requests.post(url, headers=headers, json=payload, stream=True, timeout=(10, 300)) as r:
            r.raise_for_status()
            audio_bytes = b"".join(r.iter_content(chunk_size=8192))
            return audio_bytes
    except requests.exceptions.Timeout:
        raise RuntimeError("Timeout nella generazione dell'audio (troppo lento)")
    except Exception as e:
        raise RuntimeError(f"Errore: {e}")

def mp3_to_ogg(mp3_bytes: bytes) -> io.BytesIO:
    audio = AudioSegment.from_file(io.BytesIO(mp3_bytes), format="mp3")
    ogg_io = io.BytesIO()
    audio.export(ogg_io, format="ogg", codec="libopus")
    ogg_io.name = "voice.ogg"
    ogg_io.seek(0)
    return ogg_io

# ================== BOT HANDLERS PER TESTO E VOCI ==================
@bot.message_handler(func=lambda m: not m.text.startswith("/"))
def on_text(message):
    u = get_user_data(message.from_user.id)
    text = message.text.strip()
    chars = len(text)
    remaining = u["quota"] - u["usati"]
    if remaining <= 0 or chars > remaining:
        bot.send_message(message.chat.id, "⚠️ <b>Caratteri insufficienti</b>")
        return

    user_texts[message.from_user.id] = text

    kb = types.InlineKeyboardMarkup()
    voices = list(VOICES.keys())
    for i in range(0, len(voices), 2):
        if i + 1 < len(voices):
            kb.row(
                types.InlineKeyboardButton(voices[i], callback_data=f"voice|{voices[i]}|{message.from_user.id}|{chars}"),
                types.InlineKeyboardButton(voices[i+1], callback_data=f"voice|{voices[i+1]}|{message.from_user.id}|{chars}")
            )
        else:
            kb.row(
                types.InlineKeyboardButton(voices[i], callback_data=f"voice|{voices[i]}|{message.from_user.id}|{chars}")
            )

    bot.send_message(
        message.chat.id,
        f"Questo audio ti costerà <b>{chars}</b> caratteri.\nScegli una voce:",
        reply_markup=kb
    )

@bot.callback_query_handler(func=lambda c: c.data.startswith("voice|"))
def on_voice_choice(call):
    try:
        _, voice_name, user_id_str, chars_str = call.data.split("|")
        user_id = int(user_id_str)
        chars = int(chars_str)
        testo = user_texts.get(user_id)
        if not testo:
            bot.answer_callback_query(call.id, "❌ Testo non trovato")
            return
    except Exception:
        bot.answer_callback_query(call.id, "❌ Parametro non valido")
        return

    u = get_user_data(call.from_user.id)
    remaining = u["quota"] - u["usati"]
    if chars > remaining:
        bot.answer_callback_query(call.id, "⚠️ Caratteri insufficienti")
        return

    loading_msg = bot.send_message(call.message.chat.id, "🔄 Caricamento...")

    try:
        audio_bytes = generate_audio(voice_name, testo)
        voice_file = mp3_to_ogg(audio_bytes)
    except Exception as e:
        bot.delete_message(call.message.chat.id, loading_msg.message_id)
        bot.send_message(call.message.chat.id, f"❌ Errore durante la generazione dell'audio: <code>{e}</code>")
        return

    bot.delete_message(call.message.chat.id, loading_msg.message_id)
    bot.delete_message(call.message.chat.id, call.message.message_id)

    bot.send_voice(call.message.chat.id, voice_file)

    update_usage(call.from_user.id, chars)
    u2 = get_user_data(call.from_user.id)
    bot.send_message(
        call.message.chat.id,
        f"✍️ <b>Testo</b>: <i>{testo}</i>\n"
        f"🔤 <b>Costo</b>: <code>{chars}</code> caratteri\n"
        f"🎙 <b>Voce</b>: {voice_name}\n\n"
        f"✨ Ti rimangono <b>{u2['quota'] - u2['usati']}/{u2['quota']}</b> caratteri"
    )

# ================== BOT HANDLERS START ==================
@bot.message_handler(commands=["start"])
def on_start(message):
    user_id = message.from_user.id
    name = message.from_user.first_name or "Utente"

    u = get_user_data(user_id)
    rimanenti = u["quota"] - u["usati"]
    kb = main_buttons()

    if rimanenti > 0:
        bot.send_message(
            message.chat.id,
            f"👋 Benvenuto in <b>Ewhoring Audio Bot</b> <i>{name}</i> (<code>{user_id}</code>)\n\n"
            f"🔤 Ti rimangono <b>{rimanenti}/{u['quota']}</b> caratteri.\n"
            f"🎙 Per generare l'audio scrivi il testo in un messaggio.",
            reply_markup=kb
        )
    else:
        bot.send_message(
            message.chat.id,
            f"👋 Benvenuto in <b>Ewhoring Audio Bot</b> <i>{name}</i> (<code>{user_id}</code>)\n\n"
            f"⚠️ <b>Non hai accesso</b> a questo bot.\n"
            f"Per acquistare caratteri contattami.",
            reply_markup=kb
        )

# ================== ADMIN COMMANDS ==================
def is_admin(uid: int):
    return uid in ADMINS

@bot.message_handler(commands=["setquota"])
def cmd_setquota(message):
    if not is_admin(message.from_user.id):
        return
    try:
        _, uid_str, quota_str = message.text.split()
        uid, quota = int(uid_str), int(quota_str)
        u_target = get_existing_user(uid)
        if not u_target:
            return
        set_quota(uid, quota)
        bot.send_message(message.chat.id, f"✅ Quota impostata per <code>{uid}</code> a <b>{quota}</b> caratteri")
        bot.send_message(uid, f"✅ Ti sono stati caricati <b>{quota}</b> caratteri")
    except:
        bot.send_message(message.chat.id, "Uso corretto: <code>/setquota &lt;id&gt; &lt;quota&gt;</code>")

@bot.message_handler(commands=["getinfo"])
def cmd_getinfo(message):
    if not is_admin(message.from_user.id):
        return
    try:
        _, uid_str = message.text.split()
        uid = int(uid_str)
        u_target = get_existing_user(uid)
        if not u_target:
            return
        bot.send_message(message.chat.id, f"👤 ID: <code>{u_target['id']}</code>\n📊 Usage: <b>{u_target['usati']}</b>\n🎯 Quota: <b>{u_target['quota']}</b>")
    except:
        bot.send_message(message.chat.id, "Uso corretto: <code>/getinfo &lt;id&gt;</code>")

@bot.message_handler(commands=["tokensADMIN"])
def cmd_tokens(message):
    if not is_admin(message.from_user.id):
        return
    r = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": ELEVEN_API_KEY})
    if r.status_code == 200:
        data = r.json()
        remaining = int(data.get("character_limit", 0)) - int(data.get("character_count", 0))
        bot.send_message(message.chat.id, f"🔑 Caratteri rimanenti: <b>{remaining}</b>")
    else:
        bot.send_message(message.chat.id, "❌ Errore nel recupero dei token")

@bot.message_handler(commands=["users"])
def cmd_users(message):
    if not is_admin(message.from_user.id):
        return
    try:
        with db_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM utenti;")
            count = cur.fetchone()[0]
        bot.send_message(message.chat.id, f"👥 Utenti registrati: <b>{count}</b>")
    except Exception as e:
        bot.send_message(message.chat.id, f"❌ Errore nel conteggio utenti: <code>{e}</code>")

# ================== MAIN ==================
print("✅ Bot avviato…")
bot.infinity_polling(skip_pending=True, timeout=60)
