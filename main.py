import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import whisper
import threading
import os
import torch
import sys
import io
from contextlib import redirect_stdout


# --- توضیحات اولیه ---
# این نسخه از برنامه، متن ترنسکرایب شده را به صورت تدریجی (real-time) نمایش می‌دهد.
#
# 1. نصب کتابخانه‌های مورد نیاز:
#    pip install openai-whisper
#
# 2. نصب FFmpeg:
#    Whisper برای پردازش فایل‌های صوتی به FFmpeg نیاز دارد.
#
# 3. نحوه کار:
#    - برنامه به صورت خودکار شروع به بارگذاری مدل 'large-v3' می‌کند.
#    - پس از اتمام بارگذاری، فایل صوتی را انتخاب کنید.
#    - روی دکمه "شروع تبدیل" کلیک کنید.
#    - در هر لحظه می‌توانید با دکمه "کپی متن" خروجی را در کلیپ‌بورد ذخیره کنید.

class WhisperApp:
    class GradualWriter(io.TextIOBase):
        """
        یک کلاس سفارشی برای هدایت خروجی stdout به رابط کاربری.
        این کلاس خروجی verbose مدل Whisper را دریافت کرده و بخش‌های متنی آن را
        به صورت تدریجی در ویجت متن نمایش می‌دهد.
        """

        def __init__(self, app_instance):
            self.app = app_instance
            self.buffer = ""

        def write(self, s):
            self.buffer += s
            while '\n' in self.buffer:
                line, self.buffer = self.buffer.split('\n', 1)
                # فرمت خروجی verbose ویسپر: [00:00.000 --> 00:05.120]  سلام دنیا.
                if "-->" in line and "[" in line and "]" in line:
                    try:
                        # استخراج متن بعد از برچسب زمان
                        text_segment = line.split(']', 1)[1].strip()
                        if text_segment:
                            # ارسال متن به ترد اصلی برای آپدیت UI
                            self.app.root.after(0, self.app.append_to_result, text_segment + " ")
                    except IndexError:
                        # نادیده گرفتن خطوطی که فرمت مورد انتظار را ندارند
                        pass
            return len(s)

        def flush(self):
            pass  # برای سازگاری با file-like object interface

    def __init__(self, root):
        self.root = root
        self.root.title("برنامه تبدیل صدا به متن (با نمایش تدریجی)")
        self.root.geometry("700x650")  # کمی ارتفاع را بیشتر کردم
        self.root.configure(bg="#f0f0f0")

        self.model = None
        self.file_path = None

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"Using device: {self.device}")

        # --- تعریف فونت برنامه ---
        self.font_name = "Vazirmatn"
        self.default_font = (self.font_name, 10)
        self.large_button_font = (self.font_name, 12, "bold")
        self.result_font = (self.font_name, 11)
        self.button_font = (self.font_name, 10, "bold")

        # --- ساخت ویجت‌ها ---
        main_frame = tk.Frame(root, padx=20, pady=20, bg="#f0f0f0")
        main_frame.pack(expand=True, fill=tk.BOTH)

        # --- مرحله ۱: انتخاب مدل ---
        model_frame = tk.LabelFrame(main_frame, text="۱. انتخاب و بارگذاری مدل", padx=10, pady=10, bg="#f0f0f0",
                                    font=self.default_font)
        model_frame.pack(fill=tk.X, pady=(0, 10))

        model_label = tk.Label(model_frame, text="مدل:", bg="#f0f0f0", font=self.default_font)
        model_label.pack(side=tk.LEFT, padx=(0, 5))

        self.model_var = tk.StringVar()
        self.model_selector = ttk.Combobox(
            model_frame, textvariable=self.model_var,
            values=["tiny", "base", "small", "medium", "large-v2", "large-v3"],
            state="readonly", font=self.default_font
        )
        self.model_selector.set("large-v3")  # انتخاب مدل large-v3 به عنوان پیش‌فرض
        self.model_selector.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=5)

        self.load_model_button = tk.Button(
            model_frame, text="بارگذاری مدل دیگر", command=self.start_model_loading_thread,
            font=self.button_font, bg="#ffc107", fg="black", relief=tk.FLAT, padx=10
        )
        self.load_model_button.pack(side=tk.LEFT)

        # --- مرحله ۲: انتخاب فایل صوتی ---
        file_frame = tk.LabelFrame(main_frame, text="۲. انتخاب فایل صوتی", padx=10, pady=10, bg="#f0f0f0",
                                   font=self.default_font)
        file_frame.pack(fill=tk.X, pady=(0, 10))

        self.select_button = tk.Button(
            file_frame, text="انتخاب فایل صوتی", command=self.select_file,
            font=(self.font_name, 12), bg="#007bff", fg="white", relief=tk.FLAT, padx=10, pady=5, state=tk.DISABLED
        )
        self.select_button.pack(fill=tk.X)

        self.file_label = tk.Label(
            file_frame, text="لطفاً ابتدا یک مدل را بارگذاری کنید", font=self.default_font, bg="#e9ecef",
            fg="#495057", padx=10, pady=8, anchor="w", relief=tk.SUNKEN, borderwidth=1
        )
        self.file_label.pack(fill=tk.X, pady=(5, 0))

        # --- مرحله ۳: شروع تبدیل و نمایش نتیجه ---
        result_frame = tk.LabelFrame(main_frame, text="۳. شروع تبدیل و مشاهده نتیجه", padx=10, pady=10, bg="#f0f0f0",
                                     font=self.default_font)
        result_frame.pack(expand=True, fill=tk.BOTH)

        self.transcribe_button = tk.Button(
            result_frame, text="شروع تبدیل به متن", command=self.start_transcription_thread,
            font=self.large_button_font, bg="#28a745", fg="white", relief=tk.FLAT,
            padx=10, pady=10, state=tk.DISABLED
        )
        self.transcribe_button.pack(fill=tk.X, pady=(0, 10))

        # --- اصلاح چیدمان برای نمایش دکمه کپی ---
        self.copy_button = tk.Button(
            result_frame, text="کپی متن", command=self.copy_to_clipboard,
            font=self.default_font, bg="#6c757d", fg="white", relief=tk.FLAT,
            padx=10, pady=5, state=tk.DISABLED
        )
        # دکمه کپی را به پایین فریم می‌چسبانیم
        self.copy_button.pack(fill=tk.X, pady=(5, 0), side=tk.BOTTOM)

        self.result_text = scrolledtext.ScrolledText(
            result_frame, wrap=tk.WORD, font=self.result_font, state='disabled',
            bg="white", relief=tk.SUNKEN, borderwidth=1
        )
        # کادر متن فضای باقی‌مانده را پر می‌کند
        self.result_text.pack(expand=True, fill=tk.BOTH, side=tk.BOTTOM)

        # --- لیبل وضعیت ---
        self.status_label = tk.Label(
            main_frame, text="در حال آماده‌سازی...",
            font=self.default_font, bg="#f0f0f0", fg="black"
        )
        self.status_label.pack(side=tk.BOTTOM, pady=(10, 0))

        # --- بارگذاری خودکار مدل پیش‌فرض در شروع برنامه ---
        self.start_model_loading_thread()

    def copy_to_clipboard(self):
        """متن موجود در کادر نتیجه را در کلیپ‌بورد کپی می‌کند."""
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
        selected_model = self.model_var.get()
        if not selected_model:
            messagebox.showwarning("هشدار", "لطفاً یک مدل را از لیست انتخاب کنید.")
            return
        self.update_status(f"در حال بارگذاری مدل '{selected_model}'... این کار ممکن است کمی طول بکشد.")
        self.load_model_button.config(state=tk.DISABLED)
        self.model_selector.config(state=tk.DISABLED)
        self.select_button.config(state=tk.DISABLED)
        self.transcribe_button.config(state=tk.DISABLED)
        threading.Thread(target=self.load_model, args=(selected_model,), daemon=True).start()

    def load_model(self, model_name):
        try:
            self.model = whisper.load_model(model_name, device=self.device)
            self.root.after(0, self.on_model_loaded, model_name)
        except Exception as e:
            self.root.after(0, lambda: self.handle_error(f"خطا در بارگذاری مدل: {e}"))

    def on_model_loaded(self, model_name):
        self.update_status(f"مدل '{model_name}' با موفقیت بارگذاری شد. لطفاً فایل صوتی را انتخاب کنید.")
        self.file_label.config(text="هیچ فایلی انتخاب نشده است")
        self.select_button.config(state=tk.NORMAL)
        self.load_model_button.config(state=tk.NORMAL)
        self.model_selector.config(state="readonly")
        messagebox.showinfo("موفقیت", f"مدل '{model_name}' با موفقیت بارگذاری شد!")

    def select_file(self):
        filetypes = (('Audio Files', '*.mp3 *.wav *.m4a *.ogg *.flac'), ('All files', '*.*'))
        filepath = filedialog.askopenfilename(title="یک فایل صوتی را انتخاب کنید", filetypes=filetypes)
        if filepath:
            self.file_path = filepath
            filename = os.path.basename(filepath)
            self.file_label.config(text=filename)
            self.transcribe_button.config(state=tk.NORMAL)
            self.update_status("فایل انتخاب شد. برای شروع روی دکمه سبز کلیک کنید.")
            self.clear_result_text()

    def start_transcription_thread(self):
        if not self.file_path:
            messagebox.showwarning("هشدار", "لطفاً ابتدا یک فایل را انتخاب کنید.")
            return
        self.select_button.config(state=tk.DISABLED)
        self.transcribe_button.config(state=tk.DISABLED)
        self.load_model_button.config(state=tk.DISABLED)
        self.model_selector.config(state=tk.DISABLED)
        self.update_status("در حال پردازش... لطفاً منتظر بمانید.")
        self.clear_result_text()
        threading.Thread(target=self.transcribe_audio, daemon=True).start()

    def transcribe_audio(self):
        if not self.model:
            self.handle_error("مدل هنوز بارگذاری نشده است.")
            return
        try:
            gradual_writer = self.GradualWriter(self)
            with redirect_stdout(gradual_writer):
                self.model.transcribe(
                    self.file_path, language='fa', fp16=(self.device == "cuda"), verbose=True
                )
            self.root.after(0, self.update_ui_after_transcription)
        except Exception as e:
            self.handle_error(f"یک خطای غیرمنتظره در هنگام تبدیل رخ داد: {e}")

    def clear_result_text(self):
        self.result_text.config(state='normal')
        self.result_text.delete(1.0, tk.END)
        self.result_text.config(state='disabled')
        self.copy_button.config(state=tk.DISABLED)

    def append_to_result(self, text):
        self.result_text.config(state='normal')
        self.result_text.insert(tk.END, text)
        self.result_text.see(tk.END)
        self.result_text.config(state='disabled')
        self.copy_button.config(state=tk.NORMAL)

    def update_ui_after_transcription(self):
        self.update_status("تبدیل با موفقیت انجام شد.")
        self.select_button.config(state=tk.NORMAL)
        self.transcribe_button.config(state=tk.NORMAL)
        self.load_model_button.config(state=tk.NORMAL)
        self.model_selector.config(state="readonly")
        # فعال کردن دکمه کپی اگر متنی وجود داشته باشد
        if len(self.result_text.get(1.0, tk.END).strip()) > 0:
            self.copy_button.config(state=tk.NORMAL)

    def handle_error(self, error_message):
        def task():
            messagebox.showerror("خطا", error_message)
            self.update_status("عملیات ناموفق بود.")
            self.select_button.config(state=tk.NORMAL if self.model else tk.DISABLED)
            self.transcribe_button.config(state=tk.NORMAL if self.file_path else tk.DISABLED)
            self.load_model_button.config(state=tk.NORMAL)
            self.model_selector.config(state="readonly")

        self.root.after(0, task)

    def update_status(self, message):
        self.root.after(0, lambda: self.status_label.config(text=message))


if __name__ == "__main__":
    root = tk.Tk()
    app = WhisperApp(root)
    root.mainloop()