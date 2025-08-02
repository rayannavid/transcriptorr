from flask import Flask, request, jsonify, render_template
import whisper
import torch
import os
import tempfile
import traceback
import ollama  # کتابخانه برای اتصال به Ollama

# --- توضیحات اولیه ---
# این نسخه برای اصلاح متن به سرور محلی Ollama شما متصل می‌شود.

# --- تنظیمات برنامه ---
app = Flask(__name__, template_folder='.')
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

# --- تنظیمات اتصال به Ollama ---
OLLAMA_HOST = "http://localhost:11434"
print(f"INFO: در حال تلاش برای اتصال به سرور Ollama در آدرس: {OLLAMA_HOST}")
try:
    ollama_client = ollama.Client(host=OLLAMA_HOST)
    # یک درخواست کوچک برای تست اتصال
    ollama_client.list()
    print("INFO: اتصال به Ollama با موفقیت برقرار شد.")
except Exception as e:
    print(f"WARNING: امکان اتصال به Ollama وجود ندارد. خطا: {e}")
    print("WARNING: قابلیت اصلاح متن با Gemma غیرفعال خواهد بود.")
    ollama_client = None

# --- بارگذاری مدل Whisper ---
print("=" * 50)
print("INFO: در حال بارگذاری مدل Whisper... این فرآیند ممکن است زمان‌بر باشد.")
device = "cuda" if torch.cuda.is_available() else "cpu"
# بازگشت به مدل بزرگ برای دقت بالا
model_size = "turbo"
model = None
try:
    model = whisper.load_model(model_size, device=device)
    print(f"INFO: مدل Whisper '{model_size}' با موفقیت در دستگاه '{device}' بارگذاری شد.")
    print("=" * 50)
except Exception as e:
    print(f"CRITICAL ERROR: امکان بارگذاری مدل Whisper وجود نداشت. خطا: {e}")
    print("=" * 50)


# --- تعریف مسیرهای برنامه ---

@app.route('/')
def index():
    """صفحه اصلی برنامه را نمایش می‌دهد."""
    return render_template('index.html')


@app.route('/transcribe', methods=['POST'])
def transcribe_audio_route():
    """فایل صوتی را دریافت، پردازش و متن خام را بازمی‌گرداند."""
    print("\n--- INFO: درخواست جدید برای ترنسکرایب دریافت شد. ---")
    if model is None:
        return jsonify({"error": "مدل Whisper در سرور بارگذاری نشده است."}), 500

    if 'audio_file' not in request.files:
        return jsonify({"error": "هیچ فایل صوتی ارسال نشده است."}), 400

    file = request.files['audio_file']
    if file.filename == '':
        return jsonify({"error": "فایل صوتی انتخاب نشده است."}), 400

    temp_audio_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(file.filename)[1]) as temp_audio:
            file.save(temp_audio.name)
            temp_audio_path = temp_audio.name

        print(f"INFO: شروع فرآیند ترنسکرایب برای فایل: {file.filename}")
        result = model.transcribe(temp_audio_path, language='fa', fp16=(device == "cuda"))
        final_text = result.get("text", "").strip()
        print(f"INFO: ترنسکرایب با موفقیت انجام شد. طول متن: {len(final_text)}")
        return jsonify({"transcription": final_text})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"یک خطای داخلی در سرور رخ داد: {e}"}), 500
    finally:
        if temp_audio_path and os.path.exists(temp_audio_path):
            os.remove(temp_audio_path)
        print("--- INFO: پردازش ترنسکرایب به پایان رسید. ---")


@app.route('/correct', methods=['POST'])
def correct_text_route():
    """متن دریافت شده را با استفاده از Gemma اصلاح می‌کند."""
    print("\n--- INFO: درخواست جدید برای اصلاح متن با Gemma دریافت شد. ---")
    if not ollama_client:
        return jsonify({"error": "سرویس Ollama در دسترس نیست. لطفاً سرور را بررسی کنید."}), 503

    data = request.get_json()
    if not data or 'text' not in data:
        return jsonify({"error": "متنی برای اصلاح ارسال نشده است."}), 400

    current_text = data['text']

    try:
        prompt = f"متن فارسی زیر که از تبدیل صوت به متن به دست آمده است را از لحاظ املایی، نگارشی و دستوری اصلاح کن تا خوانا و رسمی شود. برای مثال، کلمه «اراعه» را به «ارائه» تبدیل کن. فقط متن اصلاح‌شده و کامل را بدون هیچ توضیح اضافه‌ای برگردان:\n\n{current_text}"

        print("INFO: در حال ارسال پرامپت به Gemma...")
        response = ollama_client.chat(
            model='gemma3:27b',  # نام مدل شما در Ollama
            messages=[{'role': 'user', 'content': prompt}]
        )
        corrected_text = response['message']['content']
        print("INFO: پاسخ از Gemma دریافت شد.")
        return jsonify({"corrected_text": corrected_text})

    except Exception as e:
        traceback.print_exc()
        error_message = f"خطا در ارتباط با Ollama: {e}\n\n- آیا سرویس Ollama در حال اجراست؟\n- آیا مدل gemma دانلود شده است (`ollama run gemma`)؟"
        return jsonify({"error": error_message}), 500
    finally:
        print("--- INFO: پردازش اصلاح متن به پایان رسید. ---")


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)
