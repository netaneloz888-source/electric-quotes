import datetime
import json
import math
import os
import re
import time
from io import BytesIO

import streamlit as st
from bidi.algorithm import get_display
from fpdf import FPDF
from google import genai
from google.genai import types
from PIL import Image

# --- הגדרות דף ---
st.set_page_config(
    page_title="נתנאל עוז הררי פתרונות חשמל | מחולל הצעות מחיר",
    page_icon="⚡",
    layout="wide",
)

# --- עיצוב RTL בעברית ---
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;700;800&display=swap');
    html, body, .stApp { direction: rtl; text-align: right; }
    .stApp, .stApp p, .stApp label, .stApp input, .stApp textarea, .stApp button p,
    .stApp h1, .stApp h2, .stApp h3 { font-family: 'Heebo', 'Segoe UI', sans-serif; }
    .stApp { background: #f1f5f9; color: #0f172a; }
    header[data-testid="stHeader"] { background: transparent; }
    .block-container { max-width: 1150px; padding-top: 3.5rem; }
    .stTextInput input, .stTextArea textarea, .stNumberInput input { direction: rtl; text-align: right; }
    .hero {
        direction: rtl; text-align: right; width: 100%;
        background: linear-gradient(135deg, #0f172a 0%, #1e3a5f 100%);
        border-bottom: 5px solid #fbbf24; border-radius: 18px;
        padding: 30px 34px; margin-bottom: 24px;
        box-shadow: 0 10px 30px rgba(15, 23, 42, .18);
    }
    [data-testid="stElementContainer"]:has(.hero), [data-testid="stElementContainer"]:has(.hero) div[data-testid^="stMarkdown"] { width: 100% !important; }
    .hero .title { color: #fff; font-size: clamp(1.5rem, 4vw, 2.4rem); font-weight: 800; line-height: 1.25; }
    .hero .sub { color: #cbd5e1; margin-top: 6px; }
    .hero a { color: #fbbf24; font-weight: 700; text-decoration: none; }
    [data-testid="stSidebar"] { background: #fff; border-left: 1px solid #e2e8f0; }
    .stTextInput div[data-baseweb="input"], .stTextArea div[data-baseweb="textarea"],
    [data-testid="stFileUploaderDropzone"] { background: #fff; border-radius: 12px; }
    [data-testid="stFileUploaderDropzone"] { border: 2px dashed #94a3b8; }
    .stButton button, .stDownloadButton button {
        background: #fbbf24; color: #0f172a; border: 0; border-radius: 12px;
        min-height: 3.2rem; box-shadow: 0 4px 14px rgba(251, 191, 36, .35);
    }
    .stButton button p, .stDownloadButton button p { font-weight: 700; font-size: 1.05rem; }
    .stButton button:hover, .stDownloadButton button:hover { background: #f59e0b; color: #0f172a; }
    [data-testid="stMetric"] {
        background: #0f172a; border-radius: 14px; padding: 16px 22px;
    }
    [data-testid="stMetric"] * { color: #fff; }
    [data-testid="stMetricValue"] * { color: #fbbf24; font-weight: 800; }
    .quote-box {
        background: #fff; border: 1px solid #e2e8f0; border-right: 6px solid #fbbf24;
        padding: 18px 22px; border-radius: 12px; margin-bottom: 16px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- קבועים עסקיים ומחירון עוגן ---
BUSINESS_NAME = "נתנאל עוז הררי פתרונות חשמל"
BUSINESS_PHONE = "0545520445"
FOOTER_RIGHTS = f"כל הזכויות שייכות לנתנאל עוז הררי {BUSINESS_PHONE}"
VAT_RATE = 0.18
MIN_CALLOUT_PRICE = 350
OUT_OF_AREA_FUEL = 70
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.1-flash-lite"]

# מחירון: קוד -> (שם, יחידה, מחיר כולל מע"מ). אפשר לשנות כאן או בסרגל הצד.
CATALOG = {
    "point": ("נקודת מאור / שקע רגיל", "יח'", 450),
    "power": ("נקודת כוח (מזגן, דוד, תנור)", "יח'", 600),
    "data": ("נקודת תקשורת / טלוויזיה", "יח'", 450),
    "shutter": ("נקודת תריס חשמלי", "יח'", 600),
    "main_panel": ("לוח ראשי תלת פאזי כולל ציוד", "קומפלט", 3000),
    "sub_panel": ("לוח משני לקומה", "יח'", 1500),
    "earthing": ("הארקת יסוד", "קומפלט", 5000),
    "feed_line": ("קו הזנה ללוח", "מטר", 250),
    "chasing": ("חציבה", "מטר", 250),
    "intercom": ("אינטרקום", "יח'", 500),
    "solar_ev": ("הכנה לסולארי / עמדת טעינה", "קומפלט", 3500),
    "outdoor": ("נקודת תאורת חוץ / גינה", "יח'", 250),
    "inspector": ("בדיקת חשמלאי בודק", "קומפלט", 1500),
    "induction": ("קו תלת פאזי לאינדוקציה כולל חציבה בסיסית", "קומפלט", 1500),
    "three_phase_acc": ("אביזרים, חיווט והגנה לקו תלת פאזי", "קומפלט", 450),
    "breaker": ('החלפת מאמ"ת / מפסק פחת', "יח'", 450),
}
RISK_LEVELS = {"ללא": 0, "נמוך (10%)": 10, "בינוני (15%)": 15, "גבוה (25%)": 25}
LOCAL_CITIES = ("ראשון", "ראשל", "נס ציונה")

PRICING_RULES_PROMPT = """
אתה מהנדס חשמל ותמחירן של העסק "נתנאל עוז הררי פתרונות חשמל" מראשון לציון.
נתח את תיאור העבודה והתוכניות והחזר כמויות. את המחירים מחשבת המערכת, אל תחשב אותם.

קודי הסעיפים:
%CATALOG%
other = עבודה שאין לה קוד (רק אז מלא suggested_price ליחידה, כולל מע"מ).

כללים:
- בתוכניות: ספור קומה אחר קומה וחדר אחר חדר, לפי המקרא. שורה נפרדת לכל קוד בכל קומה. שקע כפול או מרובע: ציין בתיאור.
- אל תמציא כמויות. מה שלא קריא או לא ברור, וכן סעיף שכנראה נדרש אך לא מופיע בתוכנית (לוח, הארקה, הזנה, תקשורת, בודק), כתוב ב-to_check. אם המשתמש ביקש אותו במפורש, הוסף אותו כסעיף.
- מחירי הנקודות כוללים חומר וחציבה רגילה. חציבה שצוינה במטרים, או חציבה ארוכה וחריגה, תתווסף כסעיף chasing לפי מטרים.
- אינדוקציה עם אורך חציבה מפורש: chasing לפי המטרים ועוד three_phase_acc, בלי induction.
- הזזת קו תלת פאזי קיים: other, בין 550 ל-850.
- אל תוסיף סעיף נסיעה או דלק, ואל תזכיר נסיעה או דלק בכותרת, בתיאורים או בהערות.
- הערך את מקדם הסיכון (risk_level): "ללא" לעבודה ברורה ופשוטה; "נמוך" לאי ודאות קטנה; "בינוני" לשיפוץ בבית ישן, תיאור חלקי או תוואי לא ידוע; "גבוה" לקירות בטון, איתור תקלות, תוכנית לא ברורה או פרויקט גדול עם הרבה נעלמים. נמק ב-risk_reasons.

החזר אך ורק JSON:
{"city": "ראשון לציון", "work_title": "כותרת",
 "items": [{"code": "point", "floor": "קרקע או ריק", "description": "תיאור", "qty": 1, "suggested_price": 0}],
 "risk_level": "ללא", "risk_reasons": ["..."], "to_check": ["..."],
 "notes": ["הערה מקצועית ללקוח"]}
"""


def price_quote(raw: dict, prices: dict) -> dict:
    """הופך את הכמויות שה-AI החזיר לשורות מתומחרות לפי המחירון."""
    items = []
    for row in raw.get("items", []):
        code = row.get("code")
        qty = float(row.get("qty") or 0)
        if qty <= 0:
            continue
        name, unit, _ = CATALOG.get(code, ("עבודה נוספת", "קומפלט", 0))
        price = prices[code] if code in CATALOG else float(row.get("suggested_price") or 0)
        desc = row.get("description") or name
        if row.get("floor"):
            desc = f"{row['floor']}: {desc}"
        if code not in CATALOG:
            raw.setdefault("to_check", []).append(f"מחיר שהוצע ע\"י ה-AI ולא מהמחירון: {desc} ({price:,.0f} ש\"ח)")
        items.append({"description": desc, "qty": qty, "unit": unit, "unit_price": price, "total": qty * price})
    return {**raw, "items": items}


def apply_risk_and_travel(quote: dict, percent: int) -> list:
    """מקדם הסיכון מגולם במחירי היחידה. תוספת מחוץ לאזור בלי מקדם."""
    items = []
    for item in quote["items"]:
        price = round(item["unit_price"] * (1 + percent / 100))
        items.append({**item, "unit_price": price, "total": price * item["qty"]})
    city = quote.get("city") or ""
    if items and city and not any(c in city for c in LOCAL_CITIES):
        # תוספת מחוץ לאזור מגולמת בסעיף קיים, בלי שורה נפרדת. עדיפות לסעיף בכמות 1
        item = next((i for i in items if i["qty"] == 1), items[0])
        item["unit_price"] += math.ceil(OUT_OF_AREA_FUEL / item["qty"])
        item["total"] = item["unit_price"] * item["qty"]
    return items


def bidi_hebrew(text: str) -> str:
    """המרת טקסט עברי מעורב באנגלית/מספרים לתצוגה תקינה ב-PDF."""
    if not text:
        return ""
    return get_display(str(text), base_dir="R")


def wrap_hebrew(pdf, text: str, width: float) -> list:
    """שבירת שורות לפני היפוך הכיוון, כדי שסדר השורות יישמר."""
    lines, current = [], ""
    for word in str(text).split():
        candidate = f"{current} {word}".strip()
        if current and pdf.get_string_width(candidate) > width - 4:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    return [bidi_hebrew_rtl(line) for line in lines]


def bidi_hebrew_rtl(text: str) -> str:
    return get_display(str(text), base_dir="R") if text else ""


def find_hebrew_font() -> str:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return ""


def find_hebrew_bold_font() -> str:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return find_hebrew_font()


class QuotePDF(FPDF):
    def __init__(self, regular_font: str, bold_font: str):
        super().__init__()
        self.has_custom_font = bool(regular_font)
        if self.has_custom_font:
            self.add_font("HebFont", "", regular_font)
            self.add_font("HebFont", "B", bold_font or regular_font)

    def set_heb_font(self, style: str = "", size: int = 11):
        if self.has_custom_font:
            self.set_font("HebFont", style=style, size=size)
        else:
            self.set_font("Helvetica", style=style, size=size)

    def footer(self):
        self.set_y(-16)
        self.set_draw_color(200, 200, 200)
        self.line(15, self.get_y(), 195, self.get_y())
        self.ln(2)
        self.set_heb_font("", 9)
        self.set_text_color(90, 90, 90)
        self.cell(0, 8, bidi_hebrew(FOOTER_RIGHTS), align="C")


def generate_pdf_bytes(quote_data: dict, customer_name: str, adjustment: float) -> bytes:
    reg_font = find_hebrew_font()
    bold_font = find_hebrew_bold_font()
    pdf = QuotePDF(reg_font, bold_font)
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=22)

    today_str = datetime.date.today().strftime("%d/%m/%Y")

    # כותרת עליונה (Header)
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 36, "F")

    pdf.set_text_color(255, 255, 255)
    pdf.set_heb_font("B", 18)
    pdf.set_xy(15, 9)
    pdf.cell(180, 10, bidi_hebrew(BUSINESS_NAME), align="R")

    pdf.set_heb_font("", 11)
    pdf.set_xy(15, 21)
    pdf.cell(180, 8, bidi_hebrew(f"טלפון ליצירת קשר: {BUSINESS_PHONE}"), align="R")

    pdf.ln(24)
    pdf.set_text_color(20, 20, 20)

    # פרטי הצעה ולקוח
    pdf.set_heb_font("B", 15)
    pdf.cell(0, 10, bidi_hebrew("הערכת מחיר ראשונית / כתב כמויות" if quote_data.get("preliminary") else "הצעת מחיר / כתב כמויות"), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_heb_font("", 11)
    client_display = customer_name.strip() if customer_name.strip() else "לקוח/ה יקר/ה"
    city_display = quote_data.get("city", "ראשון לציון")
    work_title = quote_data.get("work_title", "עבודות חשמל")

    meta_lines = [
        f"לכבוד: {client_display}",
        f"עיר / מיקום ביצוע: {city_display}",
        f"נושא: {work_title}",
        f"תאריך הפקה: {today_str} | תוקף ההצעה: להיום בלבד ({today_str})",
    ]
    for line in meta_lines:
        pdf.cell(0, 7, bidi_hebrew(line), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(5)

    # כותרות טבלה (מימין לשמאל)
    # עמודות מימין לשמאל: סה"כ (30) | מחיר יח' (28) | יחידה (22) | כמות (20) | תיאור העבודה (80)
    col_widths = [30, 28, 22, 20, 90]
    headers = ['סה"כ (ש"ח)', 'מחיר יח\'', "יחידה", "כמות", "תיאור הסעיף"]

    pdf.set_fill_color(226, 232, 240)
    pdf.set_heb_font("B", 10)
    for w, h in zip(col_widths, headers):
        pdf.cell(w, 9, bidi_hebrew(h), border=1, align="C", fill=True)
    pdf.ln()

    # שורות טבלה
    pdf.set_heb_font("", 10)
    subtotal = 0.0
    for item in quote_data.get("items", []):
        desc = str(item.get("description", ""))
        qty = float(item.get("qty", 1))
        unit = str(item.get("unit", "יח'"))
        unit_price = float(item.get("unit_price", 0))
        row_total = float(item.get("total", qty * unit_price))
        subtotal += row_total

        qty_str = f"{int(qty)}" if qty.is_integer() else f"{qty:.1f}"
        row_vals = [
            f"{row_total:,.0f}",
            f"{unit_price:,.0f}",
            unit,
            qty_str,
            desc,
        ]

        # חישוב גובה שורה לפי רוחב התיאור בפועל
        desc_lines = wrap_hebrew(pdf, desc, col_widths[4])
        row_h = max(8, len(desc_lines) * 6)

        if pdf.get_y() + row_h > 265:
            pdf.add_page()
        x_start = pdf.get_x()
        y_start = pdf.get_y()

        x = x_start
        for w, val in zip(col_widths[:4], row_vals[:4]):
            pdf.set_xy(x, y_start)
            pdf.cell(w, row_h, bidi_hebrew(val), border=1, align="C")
            x += w

        pdf.rect(x, y_start, col_widths[4], row_h)
        line_h = row_h / len(desc_lines)
        for n, line in enumerate(desc_lines):
            pdf.set_xy(x, y_start + n * line_h)
            pdf.cell(col_widths[4], line_h, line, align="R")

        pdf.set_xy(x_start, y_start + row_h)

    # שורת התאמה ידנית (אם הוזנה)
    if adjustment != 0:
        adj_label = "תוספת התאמה מיוחדת" if adjustment > 0 else "הנחה / הפחתה מיוחדת"
        row_vals = [f"{adjustment:,.0f}", "-", "-", "1", adj_label]
        for idx, (w, val) in enumerate(zip(col_widths, row_vals)):
            align = "R" if idx == 4 else "C"
            pdf.cell(w, 8, bidi_hebrew(val), border=1, align=align)
        pdf.ln()

    final_total = max(MIN_CALLOUT_PRICE, subtotal + adjustment)
    before_vat = final_total / (1 + VAT_RATE)
    vat_amount = final_total - before_vat

    pdf.ln(5)

    # סיכום כספי
    pdf.set_heb_font("", 10)
    pdf.cell(0, 6, bidi_hebrew(f'סכום לפני מע"מ: {before_vat:,.2f} ש"ח'), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, bidi_hebrew(f'מע"מ (18%): {vat_amount:,.2f} ש"ח'), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_heb_font("B", 13)
    pdf.set_fill_color(241, 245, 249)
    pdf.cell(
        0,
        11,
        bidi_hebrew(f'סה"כ לתשלום כולל מע"מ (18%): {final_total:,.0f} ש"ח'),
        border=1,
        align="R",
        fill=True,
        new_x="LMARGIN", new_y="NEXT",
    )

    pdf.ln(6)

    # הערות ותנאים
    pdf.set_heb_font("B", 11)
    pdf.cell(0, 7, bidi_hebrew("הערות ותנאי הצעה:"), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_heb_font("", 10)

    notes = list(quote_data.get("notes", []))
    default_notes = [
        'המחירים כוללים מע"מ כחוק (18%).',
        f"תוקף הצעת המחיר הינו להיום בלבד ({today_str}).",
        "עבודות חציבה אינן כוללות סגירת טיח / צבע אלא אם צוין אחרת במפורש.",
    ]
    if quote_data.get("preliminary"):
        default_notes.insert(0, "הערכה ראשונית בלבד. המחיר הסופי ייקבע לאחר ביקור בשטח.")
        default_notes.insert(1, 'ביקור להצעת מחיר: 200 ש"ח, יזוכו במלואם במידה והעבודה תוזמן.')
    for dn in default_notes:
        if not any(dn[:15] in existing for existing in notes):
            notes.append(dn)

    for note in notes:
        for line in wrap_hebrew(pdf, f"• {note}", pdf.epw):
            pdf.cell(0, 6, line, align="R", new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())


def parse_json_response(raw_text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.MULTILINE)
    return json.loads(cleaned)


def analyze_work(api_key: str, description: str, uploaded_files: list) -> dict:
    client = genai.Client(api_key=api_key)
    catalog_text = "\n".join(f"{code} = {name} ({unit})" for code, (name, unit, _) in CATALOG.items())
    contents = [PRICING_RULES_PROMPT.replace("%CATALOG%", catalog_text)]
    # לקריאת תוכניות מתחילים מהמודל החזק יותר
    models = sorted(GEMINI_MODELS, key=lambda m: "lite" in m) if uploaded_files else GEMINI_MODELS

    if description.strip():
        contents.append(f"תיאור העבודה והמיקום מהמשתמש:\n{description.strip()}")

    for number, uploaded_file in enumerate(uploaded_files, start=1):
        contents.append(f"קובץ {number} מתוך {len(uploaded_files)}: {uploaded_file.name}")
        if uploaded_file.type == "application/pdf":
            contents.append(
                types.Part.from_bytes(data=uploaded_file.getvalue(), mime_type="application/pdf")
            )
        else:
            contents.append(Image.open(BytesIO(uploaded_file.getvalue())))

    if uploaded_files:
        contents.append(
            "מצורפים קבצים של תוכניות אדריכליות/חשמל או צילומים מהשטח. "
            "עבור על כל הקבצים והפק כתב כמויות אחד, מלא ומסכם לכולם יחד. "
            "אם אותו אזור או אותה נקודה מופיעים ביותר מקובץ אחד, ספור אותם פעם אחת בלבד. "
            "תוספת נסיעה ומינימום יציאה יחושבו פעם אחת לכל ההצעה. "
            "אם קובץ אינו קריא, או שלא ברור אם יש חפיפה בין קבצים, ציין זאת בהערות."
        )

    last_error = None
    for attempt in range(3):
        if attempt:
            time.sleep(5 * attempt)  # המתנה לפני ניסיון חוזר בזמן עומס
        for model_name in models:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                return parse_json_response(response.text)
            except Exception as exc:
                last_error = exc
    raise last_error


# --- סרגל צד להגדרת מפתח API ---
with st.sidebar:
    st.header("⚙️ הגדרות חיבור")
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        secret_key = ""
    if secret_key:
        api_key_input = secret_key
        st.success("מפתח Gemini מוגדר ✔")
    else:
        api_key_input = st.text_input(
            "מפתח Gemini API",
            type="password",
            help="הדבק מפתח מ-Google AI Studio או הגדר ב-Secrets של Streamlit Cloud.",
        )
    st.divider()
    with st.expander('💰 המחירון שלי (כולל מע"מ)'):
        st.caption("שינוי כאן תקף עד רענון הדף. לשינוי קבוע עדכן את CATALOG בקוד.")
        prices = {
            code: st.number_input(f"{name} ({unit})", min_value=0, value=price, step=50, key=f"price_{code}")
            for code, (name, unit, price) in CATALOG.items()
        }

# --- ממשק ראשי ---
st.markdown(
    f"""
    <div class="hero">
        <div class="title">⚡ {BUSINESS_NAME}</div>
        <div class="sub"><bdi>הצעות מחיר וכתבי כמויות ב-PDF</bdi> &nbsp;|&nbsp;
        <a href="tel:{BUSINESS_PHONE}">{BUSINESS_PHONE}</a></div>
    </div>
    """,
    unsafe_allow_html=True,
)

col_in1, col_in2 = st.columns([2, 1])
with col_in1:
    work_desc = st.text_area(
        "תאר את העבודה והעיר בחופשיות (לדוגמה: עבודה בחולון שקע תלת פאזי לאינדוקציה 6 מטר חציבה כולל חומר)",
        height=120,
        placeholder="רשום כאן מה העבודה, איזו עיר, כמה מטר חציבה או פרטים מהשטח...",
    )
with col_in2:
    customer_name = st.text_input("שם הלקוח (אופציונלי)", placeholder="לדוגמה: ישראל ישראלי")
    plan_files = st.file_uploader(
        "העלאת תוכניות / תמונות מהשטח (אפשר כמה קבצים יחד)",
        accept_multiple_files=True,
        type=["pdf", "png", "jpg", "jpeg"],
    )

preliminary = st.checkbox("הערכה ראשונית לפני ביקור בשטח", value=True)

if st.button("חשב הצעת מחיר סופית ⚡", type="primary", width="stretch"):
    if not api_key_input:
        st.error("יש להזין מפתח Gemini API בסרגל הצד (או להגדיר ב-Secrets של Streamlit).")
    elif not work_desc.strip() and not plan_files:
        st.warning("נא לרשום תיאור עבודה או להעלות תוכנית אדריכלית.")
    else:
        with st.spinner("מנתח את העבודה, סופר כמויות ומכין הצעה. עם תוכניות זה יכול לקחת כמה דקות..."):
            try:
                result = analyze_work(api_key_input, work_desc, plan_files)
                st.session_state["quote_data"] = price_quote(result, prices)
                level = str(result.get("risk_level", ""))
                st.session_state["risk"] = next(
                    (k for k in RISK_LEVELS if level and k.startswith(level)), "ללא"
                )
                st.session_state["run_id"] = st.session_state.get("run_id", 0) + 1
            except Exception as exc:
                st.error(f"אירעה שגיאה בניתוח הנתונים: {exc}")

# --- תצוגת תוצאה, התאמת מחיר והפקת PDF ---
if "quote_data" in st.session_state:
    q = st.session_state["quote_data"]
    st.divider()
    st.subheader("📋 תצוגה מקדימה והתאמה לפני הפקת PDF")

    st.markdown(
        f"""
        <div class="quote-box">
            <strong>עיר ביצוע:</strong> {q.get('city', 'ראשון לציון')} &nbsp;|&nbsp;
            <strong>נושא:</strong> {q.get('work_title', '')} &nbsp;|&nbsp;
            <strong>תוקף הצעה:</strong> להיום בלבד
        </div>
        """,
        unsafe_allow_html=True,
    )

    risk = st.selectbox("מקדם סיכון (ה-AI הציע, אתה מחליט)", list(RISK_LEVELS), key="risk")
    for reason in q.get("risk_reasons", []):
        st.caption(f"• {reason}")
    if q.get("to_check"):
        st.warning("לבדיקה לפני שליחה (לא מופיע ב-PDF):\n\n" + "\n".join(f"- {t}" for t in q["to_check"]))
    st.caption("שינוי מקדם הסיכון מאפס עריכות ידניות בטבלה.")

    edited_items = st.data_editor(
        apply_risk_and_travel(q, RISK_LEVELS[risk]),
        num_rows="dynamic",
        width="stretch",
        column_config={
            "description": st.column_config.TextColumn("תיאור הסעיף", width="large"),
            "qty": st.column_config.NumberColumn("כמות", min_value=0.5, step=0.5),
            "unit": st.column_config.TextColumn("יחידה", width="small"),
            "unit_price": st.column_config.NumberColumn('מחיר יח\' (כולל מע"מ)', min_value=0, step=10),
            "total": st.column_config.NumberColumn('סה"כ שורה (כולל מע"מ)', min_value=0, step=10),
        },
        key=f"items_editor_{risk}_{st.session_state.get('run_id', 0)}",
    )

    # סנכרון חישוב שורות אם נערכו ידנית
    for item in edited_items:
        item["description"] = item.get("description") or ""
        item["unit"] = item.get("unit") or "יח'"
        item["qty"] = float(item.get("qty") or 1)
        item["unit_price"] = float(item.get("unit_price") or 0)
        item["total"] = item["qty"] * item["unit_price"]

    base_sum = sum(float(i.get("total", 0)) for i in edited_items)

    col_adj1, col_adj2 = st.columns([1, 2])
    with col_adj1:
        price_adjustment = st.number_input(
            "הוספה / הפחתה ידנית בש\"ח (לפני הפקת PDF)",
            value=0,
            step=50,
            help="הכנס מספר חיובי להוספה (למשל 200) או שלילי להנחה (למשל -150).",
        )
    with col_adj2:
        final_price = max(MIN_CALLOUT_PRICE, base_sum + price_adjustment)
        st.metric(
            label='מחיר סופי ללקוח (כולל 18% מע"מ)',
            value=f"{final_price:,.0f} ₪",
            delta=f"{price_adjustment:+,.0f} ₪ התאמה" if price_adjustment != 0 else None,
        )

    pdf_bytes = generate_pdf_bytes(
        {**q, "items": edited_items, "preliminary": preliminary}, customer_name, float(price_adjustment)
    )
    safe_city = re.sub(r"[^\w\u0590-\u05FF-]+", "_", q.get("city", "quote"))
    file_name = f"הצעת_מחיר_{safe_city}_{datetime.date.today().strftime('%d-%m-%Y')}.pdf"

    st.download_button(
        label="📄 הורד הצעת מחיר מוכנה ב-PDF",
        data=pdf_bytes,
        file_name=file_name,
        mime="application/pdf",
        type="primary",
        width="stretch",
    )
