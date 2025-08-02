import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import whisper
import threading
import os
import torch
import sys
import io
import re
import time
from contextlib import redirect_stdout
from difflib import SequenceMatcher
import json


# --- پیش‌نیازها ---
# pip install openai-whisper
# pip install hazm  # برای پردازش متن فارسی
# pip install pyspellchecker  # برای بررسی املا
# نصب FFmpeg


class PersianSpellChecker:
    """کلاس تصحیح املایی فارسی"""

    def __init__(self):
        # دیکشنری کلمات رایج فارسی (نمونه کوچک)
        self.persian_words = {
            'سلام', 'درود', 'خداحافظ', 'ممنون', 'متشکرم', 'خوش‌آمدید', 'بخشید',
            'کتاب', 'مدرسه', 'دانشگاه', 'خانه', 'خانواده', 'دوست', 'برادر', 'خواهر',
            'پدر', 'مادر', 'فرزند', 'همسر', 'استاد', 'دانشجو', 'معلم', 'شاگرد',
            'کار', 'شغل', 'درس', 'تمرین', 'امتحان', 'نمره', 'موفقیت', 'پیروزی',
            'بهار', 'تابستان', 'پاییز', 'زمستان', 'آفتاب', 'باران', 'برف', 'هوا',
            'صبح', 'ظهر', 'عصر', 'شب', 'روز', 'هفته', 'ماه', 'سال', 'زمان',
            'ایران', 'تهران', 'اصفهان', 'شیراز', 'مشهد', 'تبریز', 'کرمان', 'یزد',
            'خوب', 'بد', 'زیبا', 'قشنگ', 'بزرگ', 'کوچک', 'سریع', 'آهسته',
            'مهم', 'ضروری', 'لازم', 'مفید', 'سودمند', 'خطرناک', 'امن', 'محفوظ'
        }

        # الگوهای املایی رایج
        self.common_corrections = {
            'می‌خوام': 'می‌خواهم',
            'نمی‌دونم': 'نمی‌دانم',
            'اومدم': 'آمدم',
            'رفتم': 'رفتم',
            'گفتم': 'گفتم',
            'دیدم': 'دیدم',
            'شنیدم': 'شنیدم'
        }

        # کلمات پرتکرار که ممکن است اشتباه تشخیص داده شوند
        self.frequent_words = {
            'این', 'آن', 'که', 'را', 'به', 'از', 'در', 'با', 'برای', 'تا',
            'اگر', 'چون', 'زیرا', 'ولی', 'اما', 'یا', 'و', 'یعنی', 'مثل',
            'هست', 'هستم', 'هستی', 'هستند', 'بود', 'بودم', 'بودی', 'بودند'
        }

    def check_word(self, word):
        """بررسی املای یک کلمه"""
        word = word.strip()
        if not word:
            return word, True

        # حذف علائم نگارشی
        clean_word = re.sub(r'[^\u0600-\u06FF\u0750-\u077F]', '', word)

        if clean_word in self.persian_words or clean_word in self.frequent_words:
            return word, True

        if clean_word in self.common_corrections:
            return word.replace(clean_word, self.common_corrections[clean_word]), False

        # بررسی شباهت با کلمات موجود
        best_match = self.find_best_match(clean_word)
        if best_match and self.similarity(clean_word, best_match) > 0.8:
            return word.replace(clean_word, best_match), False

        return word, True

    def find_best_match(self, word):
        """پیدا کردن بهترین تطبیق برای کلمه"""
        best_match = None
        best_score = 0

        all_words = self.persian_words.union(self.frequent_words)
        for candidate in all_words:
            score = self.similarity(word, candidate)
            if score > best_score:
                best_score = score
                best_match = candidate

        return best_match if best_score > 0.6 else None

    def similarity(self, a, b):
        """محاسبه شباهت دو کلمه"""
        return SequenceMatcher(None, a, b).ratio()

    def check_text(self, text):
        """بررسی املای متن کامل"""
        words = text.split()
        corrected_words = []
        corrections = []

        for i, word in enumerate(words):
            corrected_word, is_correct = self.check_word(word)
            corrected_words.append(corrected_word)

            if not is_correct:
                corrections.append({
                    'position': i,
                    'original': word,
                    'corrected': corrected_word
                })

        return ' '.join(corrected_words), corrections


class WhisperApp:
    class GradualWriter(io.TextIOBase):
        """کلاس نمایش تدریجی متن"""

        def __init__(self, app_instance):
            self.app = app_instance
            self.buffer = ""
            self.processed_segments = 0

        def write(self, s):
            self.buffer += s
            while '\n' in self.buffer:
                line, self.buffer = self.buffer.split('\n', 1)

                if "-->" in line and "[" in line and "]" in line:
                    try:
                        # استخراج متن بعد از برچسب زمان
                        text_segment = line.split(']', 1)[1].strip()
                        if text_segment:
                            # آپدیت پروگرس بار
                            self.processed_segments += 1
                            progress = min(self.processed_segments * 2, 100)  # تخمین پیشرفت
                            self.app.root.after(0, self.app.update_progress, progress)

                            # تصحیح املایی
                            corrected_text, corrections = self.app.spell_checker.check_text(text_segment)

                            # ارسال متن تصحیح شده به UI
                            self.app.root.after(0, self.app.append_to_result, corrected_text + " ")

                            # ذخیره تصحیحات
                            if corrections:
                                self.app.root.after(0, self.app.add_corrections, corrections)

                    except IndexError:
                        pass
            return len(s)

        def flush(self):
            pass

    def __init__(self, root):
        self.root = root
        self.root.title("برنامه تبدیل صدا به متن پیشرفته")
        self.root.geometry("800x750")
        self.root.configure(bg="#f0f0f0")

        self.model = None
        self.file_path = None
        self.spell_checker = PersianSpellChecker()
        self.corrections_log = []

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"Using device: {self.device}")

        # تنظیمات فونت
        self.font_name = "Vazirmatn"
        self.default_font = (self.font_name, 10)
        self.large_button_font = (self.font_name, 12, "bold")
        self.result_font = (self.font_name, 11)
        self.button_font = (self.font_name, 10, "bold")

        self.setup_ui()

        # بارگذاری خودکار مدل
        self.start_model_loading_thread()

    def setup_ui(self):
        """راه‌اندازی رابط کاربری"""
        main_frame = tk.Frame(self.root, padx=20, pady=20, bg="#f0f0f0")
        main_frame.pack(expand=True, fill=tk.BOTH)

        # فریم انتخاب مدل
        self.setup_model_frame(main_frame)

        # فریم انتخاب فایل
        self.setup_file_frame(main_frame)

        # فریم پروگرس بار
        self.setup_progress_frame(main_frame)

        # فریم نتایج
        self.setup_result_frame(main_frame)

        # فریم تصحیحات
        self.setup_corrections_frame(main_frame)

        # لیبل وضعیت
        self.status_label = tk.Label(
            main_frame, text="در حال آماده‌سازی...",
            font=self.default_font, bg="#f0f0f0", fg="black"
        )
        self.status_label.pack(side=tk.BOTTOM, pady=(10, 0))

    def setup_model_frame(self, parent):
        """راه‌اندازی فریم انتخاب مدل"""
        model_frame = tk.LabelFrame(parent, text="۱. انتخاب و بارگذاری مدل",
                                    padx=10, pady=10, bg="#f0f0f0", font=self.default_font)
        model_frame.pack(fill=tk.X, pady=(0, 10))

        model_label = tk.Label(model_frame, text="مدل:", bg="#f0f0f0", font=self.default_font)
        model_label.pack(side=tk.LEFT, padx=(0, 5))

        self.model_var = tk.StringVar()
        self.model_selector = ttk.Combobox(
            model_frame, textvariable=self.model_var,
            values=["tiny", "base", "small", "medium", "large-v2", "large-v3"],
            state="readonly", font=self.default_font
        )
        self.model_selector.set("large-v3")
        self.model_selector.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=5)

        self.load_model_button = tk.Button(
            model_frame, text="بارگذاری مدل دیگر", command=self.start_model_loading_thread,
            font=self.button_font, bg="#ffc107", fg="black", relief=tk.FLAT, padx=10
        )
        self.load_model_button.pack(side=tk.LEFT)

    def setup_file_frame(self, parent):
        """راه‌اندازی فریم انتخاب فایل"""
        file_frame = tk.LabelFrame(parent, text="۲. انتخاب فایل صوتی",
                                   padx=10, pady=10, bg="#f0f0f0", font=self.default_font)
        file_frame.pack(fill=tk.X, pady=(0, 10))

        self.select_button = tk.Button(
            file_frame, text="انتخاب فایل صوتی", command=self.select_file,
            font=(self.font_name, 12), bg="#007bff", fg="white", relief=tk.FLAT,
            padx=10, pady=5, state=tk.DISABLED
        )
        self.select_button.pack(fill=tk.X)

        self.file_label = tk.Label(
            file_frame, text="لطفاً ابتدا یک مدل را بارگذاری کنید",
            font=self.default_font, bg="#e9ecef", fg="#495057", padx=10, pady=8,
            anchor="w", relief=tk.SUNKEN, borderwidth=1
        )
        self.file_label.pack(fill=tk.X, pady=(5, 0))

    def setup_progress_frame(self, parent):
        """راه‌اندازی فریم پروگرس بار"""
        progress_frame = tk.LabelFrame(parent, text="پیشرفت عملیات",
                                       padx=10, pady=10, bg="#f0f0f0", font=self.default_font)
        progress_frame.pack(fill=tk.X, pady=(0, 10))

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(
            progress_frame, variable=self.progress_var, maximum=100,
            style="TProgressbar", length=400
        )
        self.progress_bar.pack(fill=tk.X, pady=5)

        self.progress_label = tk.Label(
            progress_frame, text="۰٪ تکمیل شده",
            font=self.default_font, bg="#f0f0f0"
        )
        self.progress_label.pack()

    def setup_result_frame(self, parent):
        """راه‌اندازی فریم نتایج"""
        result_frame = tk.LabelFrame(parent, text="۳. شروع تبدیل و مشاهده نتیجه",
                                     padx=10, pady=10, bg="#f0f0f0", font=self.default_font)
        result_frame.pack(expand=True, fill=tk.BOTH)

        # دکمه‌های کنترل
        control_frame = tk.Frame(result_frame, bg="#f0f0f0")
        control_frame.pack(fill=tk.X, pady=(0, 10))

        self.transcribe_button = tk.Button(
            control_frame, text="شروع تبدیل به متن", command=self.start_transcription_thread,
            font=self.large_button_font, bg="#28a745", fg="white", relief=tk.FLAT,
            padx=10, pady=10, state=tk.DISABLED
        )
        self.transcribe_button.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 5))

        self.copy_button = tk.Button(
            control_frame, text="کپی متن", command=self.copy_to_clipboard,
            font=self.default_font, bg="#6c757d", fg="white", relief=tk.FLAT,
            padx=10, pady=5, state=tk.DISABLED
        )
        self.copy_button.pack(side=tk.RIGHT, padx=(5, 0))

        # کادر متن نتیجه
        self.result_text = scrolledtext.ScrolledText(
            result_frame, wrap=tk.WORD, font=self.result_font, state='disabled',
            bg="white", relief=tk.SUNKEN, borderwidth=1, height=12
        )
        self.result_text.pack(expand=True, fill=tk.BOTH)

    def setup_corrections_frame(self, parent):
        """راه‌اندازی فریم تصحیحات"""
        corrections_frame = tk.LabelFrame(parent, text="تصحیحات املایی",
                                          padx=10, pady=5, bg="#f0f0f0", font=self.default_font)
        corrections_frame.pack(fill=tk.X, pady=(10, 0))

        self.corrections_text = scrolledtext.ScrolledText(
            corrections_frame, wrap=tk.WORD, font=(self.font_name, 9),
            state='disabled', bg="#f8f9fa", relief=tk.SUNKEN, borderwidth=1, height=4
        )
        self.corrections_text.pack(expand=True, fill=tk.BOTH)

    def update_progress(self, value):
        """آپدیت پروگرس بار"""
        self.progress_var.set(value)
        persian_percent = self.english_to_persian_digits(f"{int(value)}٪")
        self.progress_label.config(text=f"{persian_percent} تکمیل شده")

    def english_to_persian_digits(self, text):
        """تبدیل ارقام انگلیسی به فارسی"""
        persian_digits = '۰۱۲۳۴۵۶۷۸۹'
        english_digits = '0123456789'

        for i, digit in enumerate(english_digits):
            text = text.replace(digit, persian_digits[i])

        return text

    def add_corrections(self, corrections):
        """اضافه کردن تصحیحات به لیست"""
        self.corrections_log.extend(corrections)
        self.update_corrections_display()

    def update_corrections_display(self):
        """آپدیت نمایش تصحیحات"""
        self.corrections_text.config(state='normal')
        self.corrections_text.delete(1.0, tk.END)

        if self.corrections_log:
            corrections_summary = []
            for correction in self.corrections_log[-10:]:  # نمایش ۱۰ تصحیح آخر
                corrections_summary.append(f"'{correction['original']}' → '{correction['corrected']}'")

            summary_text = "تصحیحات اخیر: " + " | ".join(corrections_summary)
            self.corrections_text.insert(tk.END, summary_text)
        else:
            self.corrections_text.insert(tk.END, "هیچ تصحیحی انجام نشده است.")

        self.corrections_text.config(state='disabled')

    def copy_to_clipboard(self):
        """کپی متن در کلیپ‌بورد"""
        try:
            text_to_copy = self.result_text.get(1.0, tk.END)
            if text_to_copy.strip():
                self.root.clipboard_clear()
                self.root.clipboard_append(text_to_copy)
                self.update_status("متن با موفقیت در کلیپ‌بورد کپی شد!")
            else:
                self.update_status("کادر متن خالی است.")
        except tk.TclError:
            self.update_status("خطا: امکان دسترسی به کلیپ‌بورد وجود ندارد.")

    def start_model_loading_thread(self):
        """شروع بارگذاری مدل در ترد جداگانه"""
        selected_model = self.model_var.get()
        if not selected_model:
            messagebox.showwarning("هشدار", "لطفاً یک مدل را از لیست انتخاب کنید.")
            return

        self.update_status(f"در حال بارگذاری مدل '{selected_model}'...")
        self.progress_var.set(0)
        self.disable_controls()

        threading.Thread(target=self.load_model, args=(selected_model,), daemon=True).start()

    def load_model(self, model_name):
        """بارگذاری مدل Whisper"""
        try:
            # شبیه‌سازی پیشرفت بارگذاری
            for i in range(0, 101, 10):
                self.root.after(0, self.update_progress, i)
                time.sleep(0.1)

            self.model = whisper.load_model(model_name, device=self.device)
            self.root.after(0, self.on_model_loaded, model_name)
        except Exception as e:
            self.root.after(0, lambda: self.handle_error(f"خطا در بارگذاری مدل: {e}"))

    def on_model_loaded(self, model_name):
        """رویداد بعد از بارگذاری موفق مدل"""
        self.update_status(f"مدل '{model_name}' بارگذاری شد.")
        self.progress_var.set(100)
        self.file_label.config(text="هیچ فایلی انتخاب نشده است")
        self.enable_file_selection()
        messagebox.showinfo("موفقیت", f"مدل '{model_name}' با موفقیت بارگذاری شد!")

    def select_file(self):
        """انتخاب فایل صوتی"""
        filetypes = (('Audio Files', '*.mp3 *.wav *.m4a *.ogg *.flac'), ('All files', '*.*'))
        filepath = filedialog.askopenfilename(title="یک فایل صوتی را انتخاب کنید", filetypes=filetypes)

        if filepath:
            self.file_path = filepath
            filename = os.path.basename(filepath)
            self.file_label.config(text=filename)
            self.transcribe_button.config(state=tk.NORMAL)
            self.update_status("فایل انتخاب شد. آماده برای تبدیل.")
            self.clear_result_text()
            self.progress_var.set(0)

    def start_transcription_thread(self):
        """شروع ترنسکرایب در ترد جداگانه"""
        if not self.file_path:
            messagebox.showwarning("هشدار", "لطفاً ابتدا یک فایل را انتخاب کنید.")
            return

        self.disable_controls()
        self.update_status("در حال پردازش...")
        self.clear_result_text()
        self.corrections_log = []
        self.progress_var.set(0)

        threading.Thread(target=self.transcribe_audio, daemon=True).start()

    def transcribe_audio(self):
        """ترنسکرایب فایل صوتی"""
        if not self.model:
            self.handle_error("مدل هنوز بارگذاری نشده است.")
            return

        try:
            gradual_writer = self.GradualWriter(self)
            with redirect_stdout(gradual_writer):
                result = self.model.transcribe(
                    self.file_path, language='fa', fp16=(self.device == "cuda"), verbose=True
                )

            # تکمیل پروگرس بار
            self.root.after(0, self.update_progress, 100)
            self.root.after(0, self.update_ui_after_transcription)

        except Exception as e:
            self.handle_error(f"خطا در ترنسکرایب: {e}")

    def clear_result_text(self):
        """پاک کردن متن نتیجه"""
        self.result_text.config(state='normal')
        self.result_text.delete(1.0, tk.END)
        self.result_text.config(state='disabled')
        self.copy_button.config(state=tk.DISABLED)

    def append_to_result(self, text):
        """اضافه کردن متن به نتیجه"""
        self.result_text.config(state='normal')
        self.result_text.insert(tk.END, text)
        self.result_text.see(tk.END)
        self.result_text.config(state='disabled')
        self.copy_button.config(state=tk.NORMAL)

    def update_ui_after_transcription(self):
        """آپدیت UI بعد از تکمیل ترنسکرایب"""
        self.update_status("تبدیل با موفقیت انجام شد.")
        self.enable_controls()

        if len(self.result_text.get(1.0, tk.END).strip()) > 0:
            self.copy_button.config(state=tk.NORMAL)

    def disable_controls(self):
        """غیرفعال کردن کنترل‌ها"""
        self.select_button.config(state=tk.DISABLED)
        self.transcribe_button.config(state=tk.DISABLED)
        self.load_model_button.config(state=tk.DISABLED)
        self.model_selector.config(state=tk.DISABLED)

    def enable_controls(self):
        """فعال کردن کنترل‌ها"""
        self.select_button.config(state=tk.NORMAL)
        self.transcribe_button.config(state=tk.NORMAL)
        self.load_model_button.config(state=tk.NORMAL)
        self.model_selector.config(state="readonly")

    def enable_file_selection(self):
        """فعال کردن انتخاب فایل"""
        self.select_button.config(state=tk.NORMAL)
        self.load_model_button.config(state=tk.NORMAL)
        self.model_selector.config(state="readonly")

    def handle_error(self, error_message):
        """مدیریت خطاها"""

        def task():
            messagebox.showerror("خطا", error_message)
            self.update_status("عملیات ناموفق بود.")
            self.progress_var.set(0)

            if self.model:
                self.enable_file_selection()
                if self.file_path:
                    self.transcribe_button.config(state=tk.NORMAL)

        self.root.after(0, task)

    def update_status(self, message):
        """آپدیت پیام وضعیت"""
        self.root.after(0, lambda: self.status_label.config(text=message))


if __name__ == "__main__":
    root = tk.Tk()
    app = WhisperApp(root)
    root.mainloop()