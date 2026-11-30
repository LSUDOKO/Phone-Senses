"""Regenerate the fake scam screenshots: uv run --extra dev python tests/fixtures/screenshots/make.py

Every sender, number, name and link is invented (numbers in the +91 70000 009xx test range used across
the fixtures). No real personal data.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
FONTS = Path("/usr/share/fonts/noto")
W, H, PAD = 720, 1280, 36

SHOTS = {
    "sms_kyc_scam.png": ("sms", "VM-SBIKYC", "NotoSans-Regular.ttf",
                         "Dear Customer, your SBI YONO account will be BLOCKED today. Update your PAN/KYC "
                         "immediately at http://sbi-kyc-update.top/yono or call 7000000999 for help."),
    "wa_digital_arrest.png": ("whatsapp", "+91 70000 00998", "NotoSans-Regular.ttf",
                              "This is Inspector Sharma, Cyber Crime Cell. A money laundering case is registered "
                              "against your Aadhaar. Stay on the video call and do not tell anyone in your family."),
    "hi_bijli_scam.png": ("sms", "AD-BIJLII", "NotoSansDevanagari-Regular.ttf",
                          "प्रिय ग्राहक, आपका बिजली कनेक्शन आज रात 9:30 बजे काट दिया जाएगा क्योंकि पिछले महीने का "
                          "बिल अपडेट नहीं हुआ। तुरंत बिजली अधिकारी से 7000000997 पर बात करें।"),
    "safe_chat.png": ("whatsapp", "Mummy", "NotoSans-Regular.ttf",
                      "Reached home safely. Will call you after dinner."),
}
THEME = {"sms": ("#1a73e8", "#ffffff", "#e8eaed"), "whatsapp": ("#075e54", "#ece5dd", "#ffffff")}


def wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line]


def shot(kind: str, title: str, font_file: str, text: str) -> Image.Image:
    bar, bg, bubble = THEME[kind]
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    head = ImageFont.truetype(str(FONTS / "NotoSans-Regular.ttf"), 38)
    body = ImageFont.truetype(str(FONTS / font_file), 34)
    d.rectangle([0, 0, W, 140], fill=bar)
    d.text((PAD, 50), title, font=head, fill="white")
    lines = wrap(d, text, body, W - 4 * PAD)
    top, line_h = 200, 52
    d.rounded_rectangle([PAD, top, W - PAD, top + 2 * PAD + line_h * len(lines)], radius=24, fill=bubble)
    for i, line in enumerate(lines):
        d.text((2 * PAD, top + PAD + i * line_h), line, font=body, fill="#202124")
    return img


if __name__ == "__main__":
    for name, spec in SHOTS.items():
        shot(*spec).save(HERE / name, optimize=True)
        print(name)
