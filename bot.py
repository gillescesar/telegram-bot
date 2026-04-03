import os
import threading
from flask import Flask
import telebot
import requests
import json
import time
import random
import string
import threading
import whisper
import tempfile
import os
from pydub import AudioSegment
from telebot.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

# ===== НАСТРОЙКА ПРОКСИ (раскомментируй если нужно) =====
# telebot.apihelper.proxy = {'https': 'socks5://127.0.0.1:1080'}

# ===== ТОКЕНЫ =====
TELEGRAM_TOKEN = "8662102224:AAEgRUWtcHjeZkYSKNz45XTcF8XLOpWpkIw"    
DEEPSEEK_API_KEY = "sk-448fa2131ef341eb86d7155552f9026b"      

# ===== НАСТРОЙКИ =====
ADMIN_ID = 530265252  
WEATHER_API_KEY = "74a8a4e7d246aff4d0d3d661f086830f"  

# ===== НАСТРОЙКА WHISPER =====
whisper_model = None

def init_whisper():
    global whisper_model
    if whisper_model is None:
        print("🎤 Загрузка модели Whisper...")
        whisper_model = whisper.load_model("small", device="cpu")
        print("✅ Модель Whisper загружена!")
    return whisper_model

DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"

bot = telebot.TeleBot(TELEGRAM_TOKEN)

# Хранилища данных
user_histories = {}
banned_users = set()
user_stats = {}
user_settings = {}

# ===== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ =====

def get_weather(city):
    if not WEATHER_API_KEY:
        return "🌤️ Для погоды нужен API ключ. Получи бесплатно на openweathermap.org"
    try:
        url = f"http://api.openweathermap.org/data/2.5/weather?q={city}&appid={WEATHER_API_KEY}&units=metric&lang=ru"
        response = requests.get(url, timeout=10)
        data = response.json()
        if data.get("cod") != 200:
            return f"❌ Город '{city}' не найден"
        weather = data["weather"][0]["description"]
        temp = data["main"]["temp"]
        feels_like = data["main"]["feels_like"]
        humidity = data["main"]["humidity"]
        wind = data["wind"]["speed"]
        return f"""🌍 *{city.title()}*
🌡️ Температура: {temp}°C (ощущается как {feels_like}°C)
💧 Влажность: {humidity}%
💨 Ветер: {wind} м/с
☁️ {weather.capitalize()}"""
    except Exception as e:
        return f"❌ Ошибка погоды: {str(e)}"

def get_exchange_rate():
    try:
        url = "https://www.cbr-xml-daily.ru/daily_json.js"
        response = requests.get(url, timeout=10)
        data = response.json()
        usd = data["Valute"]["USD"]["Value"]
        eur = data["Valute"]["EUR"]["Value"]
        return f"💵 *Курс валют (ЦБ РФ)*\n🇺🇸 USD: {usd:.2f} ₽\n🇪🇺 EUR: {eur:.2f} ₽"
    except Exception as e:
        return f"❌ Ошибка курса: {str(e)}"

def shorten_url(long_url):
    try:
        url = f"https://is.gd/create.php?format=simple&url={long_url}"
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            return response.text.strip()
        return "❌ Не удалось сократить ссылку"
    except Exception as e:
        return f"❌ Ошибка: {str(e)}"

def generate_password(length=12):
    chars = string.ascii_letters + string.digits + "!@#$%^&*"
    return ''.join(random.choice(chars) for _ in range(length))

def transcribe_voice(file_path, user_language="ru"):
    """Распознаёт голосовое сообщение"""
    try:
        model = init_whisper()
        lang_map = {"ru": "russian", "en": "english", "de": "german", "fr": "french", "es": "spanish"}
        language = lang_map.get(user_language, "russian")
        result = model.transcribe(file_path, language=language, task="transcribe", fp16=False)
        return result["text"].strip()
    except Exception as e:
        print(f"Ошибка распознавания: {e}")
        return None

def convert_voice_to_wav(voice_file_path):
    """Конвертирует OGG в WAV"""
    try:
        audio = AudioSegment.from_ogg(voice_file_path)
        temp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temp_wav.close()
        audio = audio.set_frame_rate(16000).set_channels(1).set_sample_width(2)
        audio.export(temp_wav.name, format="wav")
        return temp_wav.name
    except Exception as e:
        print(f"Ошибка конвертации: {e}")
        return None

def get_deepseek_response(prompt, user_id=None):
    settings = user_settings.get(user_id, {"style": "normal", "length": "medium"})
    style_prompt = ""
    if settings["style"] == "formal":
        style_prompt = "Отвечай в формальном, деловом стиле."
    elif settings["style"] == "friendly":
        style_prompt = "Отвечай в дружеском, тёплом стиле, используй иногда смайлики."
    length_prompt = ""
    if settings["length"] == "short":
        length_prompt = "Отвечай максимально кратко, по существу."
    elif settings["length"] == "long":
        length_prompt = "Отвечай подробно, развёрнуто, с примерами если уместно."
    
    messages = [{"role": "system", "content": f"Ты полезный и дружелюбный помощник. {style_prompt} {length_prompt}"}]
    
    if user_id and user_id in user_histories:
        messages.extend(user_histories[user_id][-10:])
    messages.append({"role": "user", "content": prompt})
    
    headers = {"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"}
    max_tokens = 2000 if settings["length"] == "long" else (500 if settings["length"] == "short" else 1000)
    payload = {"model": "deepseek-chat", "messages": messages, "temperature": 0.7, "max_tokens": max_tokens}
    
    try:
        response = requests.post(DEEPSEEK_API_URL, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        result = response.json()
        assistant_response = result["choices"][0]["message"]["content"]
        
        if user_id:
            if user_id not in user_histories:
                user_histories[user_id] = []
            user_histories[user_id].append({"role": "user", "content": prompt})
            user_histories[user_id].append({"role": "assistant", "content": assistant_response})
            if len(user_histories[user_id]) > 20:
                user_histories[user_id] = user_histories[user_id][-20:]
        return assistant_response
    except requests.exceptions.Timeout:
        return "⚠️ Превышено время ожидания. Попробуй ещё раз."
    except requests.exceptions.RequestException as e:
        if "402" in str(e):
            return "❌ Не хватает баланса на DeepSeek. Пополни счёт на platform.deepseek.com"
        return "❌ Ошибка API. Попробуй позже."
    except Exception as e:
        return f"❌ Ошибка: {str(e)[:100]}"

# ===== КОМАНДЫ БОТА =====

@bot.message_handler(commands=['start'])
def send_welcome(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    
    welcome_text = """
🤖 *Привет! Я универсальный AI-бот*

🌟 *Доступные возможности:*

📌 *Основные команды:*
/start — показать это сообщение
/help — полный список команд
/clear — очистить историю диалога

🌐 *Интернет и данные:*
/weather [город] — погода
/currency — курс валют
/shorten [ссылка] — сократить ссылку
/password — сгенерировать пароль

🎤 *Голосовые сообщения:*
• Отправь голосовое сообщение — я распознаю и отвечу

⚙️ *Настройки:*
/settings — персональные настройки
/profile — моя статистика
/role [роль] — сменить роль AI
/reset_role — сбросить роль

👑 *Админ-команды:*
/stats — статистика бота
/ban [ID] — заблокировать
/unban [ID] — разблокировать
/broadcast [сообщение] — массовая рассылка

💬 *Просто напиши вопрос — AI ответит!*
"""
    bot.reply_to(message, welcome_text, parse_mode=None)
    
    if user_id not in user_stats:
        user_stats[user_id] = 0
    if user_id not in user_settings:
        user_settings[user_id] = {"style": "normal", "length": "medium"}

@bot.message_handler(commands=['help'])
def send_help(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    
    help_text = """
📚 *Полная справка*

🌐 *Интернет и данные:*
• `/weather Москва` — погода в городе
• `/currency` — курс USD/EUR
• `/shorten https://example.com` — сократить ссылку
• `/password 16` — сгенерировать пароль

🎤 *Голосовые сообщения:*
• Отправь голосовое сообщение — я распознаю речь и отвечу текстом

👤 *Личные команды:*
• `/clear` — очистить историю диалога
• `/settings` — изменить стиль ответов
• `/profile` — твоя статистика
• `/role юрист` — сменить роль AI
• `/reset_role` — сбросить роль

🤖 *Просто напиши вопрос — я отвечу!*
"""
    bot.reply_to(message, help_text, parse_mode='Markdown')

@bot.message_handler(commands=['id'])
def get_user_id(message):
    bot.reply_to(message, f"🆔 Твой ID: `{message.from_user.id}`", parse_mode='Markdown')

@bot.message_handler(commands=['weather'])
def weather_command(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        bot.reply_to(message, "❌ Укажи город: `/weather Москва`", parse_mode='Markdown')
        return
    bot.send_chat_action(message.chat.id, 'typing')
    weather = get_weather(parts[1])
    bot.reply_to(message, weather, parse_mode='Markdown')

@bot.message_handler(commands=['currency'])
def currency_command(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    bot.send_chat_action(message.chat.id, 'typing')
    rate = get_exchange_rate()
    bot.reply_to(message, rate, parse_mode='Markdown')

@bot.message_handler(commands=['shorten'])
def shorten_command(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        bot.reply_to(message, "❌ Укажи ссылку: `/shorten https://example.com`", parse_mode='Markdown')
        return
    bot.send_chat_action(message.chat.id, 'typing')
    short = shorten_url(parts[1])
    bot.reply_to(message, f"🔗 Сокращённая ссылка:\n{short}")

@bot.message_handler(commands=['password'])
def password_command(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    parts = message.text.split()
    length = 12
    if len(parts) > 1:
        try:
            length = int(parts[1])
            length = max(4, min(32, length))
        except:
            pass
    password = generate_password(length)
    bot.reply_to(message, f"🔐 *Сгенерированный пароль:*\n`{password}`\n\n⚠️ Сохрани его в надёжном месте!", parse_mode='Markdown')

@bot.message_handler(commands=['profile'])
def show_profile(message):
    user_id = message.from_user.id
    messages_count = user_stats.get(user_id, 0)
    profile_text = f"""
👤 *Ваш профиль*
🆔 ID: `{user_id}`
💬 Сообщений боту: {messages_count}
🎨 Стиль ответа: {user_settings.get(user_id, {}).get('style', 'normal')}
📏 Длина ответа: {user_settings.get(user_id, {}).get('length', 'medium')}
🚫 Статус: {'🚫 Забанен' if user_id in banned_users else '✅ Активен'}
"""
    bot.reply_to(message, profile_text, parse_mode='Markdown')

@bot.message_handler(commands=['settings'])
def settings_menu(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    markup = InlineKeyboardMarkup()
    markup.row(
        InlineKeyboardButton("🎨 Нормальный", callback_data="style_normal"),
        InlineKeyboardButton("📏 Средний", callback_data="length_medium")
    )
    markup.row(
        InlineKeyboardButton("🎭 Формальный", callback_data="style_formal"),
        InlineKeyboardButton("📏 Короткий", callback_data="length_short")
    )
    markup.row(
        InlineKeyboardButton("😄 Дружеский", callback_data="style_friendly"),
        InlineKeyboardButton("📏 Подробный", callback_data="length_long")
    )
    bot.reply_to(message, "⚙️ *Настройки бота*\n\nВыбери стиль и длину ответов AI:", parse_mode='Markdown', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith(('style_', 'length_')))
def handle_settings(call):
    user_id = call.from_user.id
    setting = call.data
    
    if setting.startswith('style_'):
        style = setting.replace('style_', '')
        user_settings[user_id]['style'] = style
        style_names = {"normal": "нормальный", "formal": "формальный", "friendly": "дружеский"}
        bot.answer_callback_query(call.id, f"Стиль изменён на {style_names.get(style, style)}")
    elif setting.startswith('length_'):
        length = setting.replace('length_', '')
        user_settings[user_id]['length'] = length
        length_names = {"short": "короткий", "medium": "средний", "long": "подробный"}
        bot.answer_callback_query(call.id, f"Длина изменена на {length_names.get(length, length)}")
    
    bot.edit_message_text("⚙️ *Настройки обновлены*", call.message.chat.id, call.message.message_id, parse_mode='Markdown')

@bot.message_handler(commands=['role'])
def change_role(message):
    user_id = message.from_user.id
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены.")
        return
    role = message.text.replace("/role", "").strip()
    if not role:
        bot.reply_to(message, "❌ Укажи роль: `/role Ты профессиональный юрист`", parse_mode='Markdown')
        return
    if user_id not in user_histories:
        user_histories[user_id] = []
    user_histories[user_id].insert(0, {"role": "system", "content": f"Твоя роль: {role}. Отвечай в соответствии с этой ролью."})
    bot.reply_to(message, f"✅ Роль изменена: *{role}*", parse_mode='Markdown')

@bot.message_handler(commands=['reset_role'])
def reset_role(message):
    user_id = message.from_user.id
    if user_id in user_histories:
        user_histories[user_id] = [msg for msg in user_histories[user_id] if msg.get("role") != "system"]
    bot.reply_to(message, "✅ Роль сброшена.")

@bot.message_handler(commands=['clear'])
def clear_history(message):
    user_id = message.from_user.id
    if user_id in user_histories:
        user_histories[user_id] = []
        bot.reply_to(message, "🧹 История диалога очищена!")
    else:
        bot.reply_to(message, "📭 История и так пуста.")

# ===== АДМИН-КОМАНДЫ =====

@bot.message_handler(commands=['stats'])
def show_stats(message):
    if message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "❌ Нет доступа")
        return
    total_users = len(user_stats)
    total_messages = sum(user_stats.values())
    active_users = sum(1 for count in user_stats.values() if count > 10)
    stats_text = f"""
📊 *Статистика бота*
👥 Всего пользователей: {total_users}
💬 Всего сообщений: {total_messages}
🔥 Активных пользователей: {active_users}
🚫 Забаненных: {len(banned_users)}
"""
    bot.reply_to(message, stats_text, parse_mode='Markdown')

@bot.message_handler(commands=['ban'])
def ban_user(message):
    if message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "❌ Нет доступа")
        return
    parts = message.text.split()
    if len(parts) < 2:
        bot.reply_to(message, "❌ Укажи ID: `/ban 123456789`", parse_mode='Markdown')
        return
    try:
        user_id = int(parts[1])
        banned_users.add(user_id)
        bot.reply_to(message, f"✅ Пользователь {user_id} забанен")
    except:
        bot.reply_to(message, "❌ Неверный ID")

@bot.message_handler(commands=['unban'])
def unban_user(message):
    if message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "❌ Нет доступа")
        return
    parts = message.text.split()
    if len(parts) < 2:
        bot.reply_to(message, "❌ Укажи ID: `/unban 123456789`", parse_mode='Markdown')
        return
    try:
        user_id = int(parts[1])
        banned_users.discard(user_id)
        bot.reply_to(message, f"✅ Пользователь {user_id} разбанен")
    except:
        bot.reply_to(message, "❌ Неверный ID")

@bot.message_handler(commands=['broadcast'])
def broadcast(message):
    if message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "❌ Нет доступа")
        return
    text = message.text.replace("/broadcast", "").strip()
    if not text:
        bot.reply_to(message, "❌ Введи сообщение для рассылки")
        return
    sent = 0
    for user_id in user_stats.keys():
        try:
            bot.send_message(user_id, f"📢 *Анонс:*\n{text}", parse_mode='Markdown')
            sent += 1
            time.sleep(0.05)
        except:
            pass
    bot.reply_to(message, f"✅ Рассылка отправлена {sent} пользователям")

# ===== ОБРАБОТЧИК ГОЛОСОВЫХ СООБЩЕНИЙ =====

@bot.message_handler(content_types=['voice'])
def handle_voice(message):
    user_id = message.from_user.id
    
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены в этом боте.")
        return
    
    if user_id not in user_stats:
        user_stats[user_id] = 0
    user_stats[user_id] += 1
    
    bot.send_chat_action(message.chat.id, 'typing')
    processing_msg = bot.reply_to(message, "🎤 Распознаю голосовое сообщение...")
    
    try:
        file_info = bot.get_file(message.voice.file_id)
        downloaded_file = bot.download_file(file_info.file_path)
        
        temp_ogg = tempfile.NamedTemporaryFile(suffix=".ogg", delete=False)
        temp_ogg.write(downloaded_file)
        temp_ogg.close()
        
        wav_path = convert_voice_to_wav(temp_ogg.name)
        
        if wav_path is None:
            bot.edit_message_text("❌ Не удалось обработать аудио.", message.chat.id, processing_msg.message_id)
            os.unlink(temp_ogg.name)
            return
        
        transcribed_text = transcribe_voice(wav_path, "ru")
        
        os.unlink(temp_ogg.name)
        os.unlink(wav_path)
        
        if not transcribed_text:
            bot.edit_message_text("❌ Не удалось распознать речь. Попробуй говорить чётче.", message.chat.id, processing_msg.message_id)
            return
        
        bot.edit_message_text(f"🎤 *Распознанный текст:*\n\"{transcribed_text}\"\n\n🤔 *Генерирую ответ...*", message.chat.id, processing_msg.message_id, parse_mode='Markdown')
        
        response = get_deepseek_response(transcribed_text, user_id)
        
        bot.edit_message_text(f"🎤 *Вы сказали:*\n\"{transcribed_text}\"\n\n🤖 *Ответ:*\n{response}", message.chat.id, processing_msg.message_id, parse_mode='Markdown')
        
    except Exception as e:
        print(f"Ошибка обработки голоса: {e}")
        bot.edit_message_text("❌ Произошла ошибка при обработке голосового сообщения.", message.chat.id, processing_msg.message_id)

# ===== ОБРАБОТЧИК ТЕКСТОВЫХ СООБЩЕНИЙ =====

@bot.message_handler(func=lambda message: True)
def handle_message(message):
    user_id = message.from_user.id
    
    if user_id in banned_users:
        bot.reply_to(message, "❌ Вы забанены в этом боте.")
        return
    
    if user_id not in user_stats:
        user_stats[user_id] = 0
    user_stats[user_id] += 1
    
    if message.text.startswith('/'):
        return
    
    bot.send_chat_action(message.chat.id, 'typing')
    response = get_deepseek_response(message.text, user_id)
    
    if len(response) > 4096:
        for i in range(0, len(response), 4096):
            bot.reply_to(message, response[i:i+4096])
    else:
        bot.reply_to(message, response)

# ===== ЗАПУСК =====
# ===== ВЕБ-СЕРВЕР ДЛЯ RENDER (ЧТОБЫ НЕ ЗАСЫПАЛ) =====
from flask import Flask
import threading

web_app = Flask(__name__)

@web_app.route('/')
def home():
    return "🤖 Бот работает 24/7!"

@web_app.route('/health')
def health():
    return "OK", 200

def run_web():
    web_app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 8080)))

# Запускаем веб-сервер в отдельном потоке
threading.Thread(target=run_web, daemon=True).start()
if __name__ == "__main__":
    print("=" * 50)
    print("🤖 БОТ ЗАПУЩЕН")
    print("=" * 50)
    print(f"👑 Админ ID: {ADMIN_ID}")
    print(f"🎤 Голосовые сообщения: Whisper (поддерживается)")
    print("=" * 50)
    
    # Инициализируем Whisper при запуске
    init_whisper()
    
    bot.infinity_polling(timeout=120, long_polling_timeout=120)