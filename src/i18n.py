"""
Arayüz dil desteği (Türkçe / English).

Kaynak kod ve tüm metinler Türkçe yazılmaya devam eder. Bu modül, metinleri
ekrana basılmadan hemen önce seçili dile çevirir:

* ``install_translation(st)`` Streamlit görüntüleme fonksiyonlarını (metric,
  markdown, caption, info, selectbox, dataframe, plotly_chart ...) bir kez sarar.
  Seçili dil Türkçe ise metinler hiç değiştirilmeden geçer.
* ``render_language_switch(st)`` kenar çubuğuna ``Türkçe | English`` seçicisini
  çizer. Seçim ``?lang=en`` sorgu parametresiyle URL'ye bağlanır, böylece
  İngilizce görünüm bağlantı olarak paylaşılabilir.
* Widget değerleri (sayfa adları, filtre seçenekleri) değişmez; yalnızca
  görüntülenen etiketler çevrilir. Böylece uygulama mantığı dilden bağımsızdır.

Çeviriler ``src/translations_en.py`` içindedir. Çevirisi bulunmayan metin
Türkçe olarak gösterilir (uygulama asla bozulmaz). ``DASHBOARD_I18N_REPORT``
ortam değişkeni bir dosya yolu verirse, eksik çeviriler o dosyaya yazılır.
"""

from __future__ import annotations

import copy
import functools
import os
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from src.report_recorder import get_active_capture
from src.translations_en import EXACT, PATTERNS, TEMPLATES

LANG_KEY = "lang"
DEFAULT_LANG = "tr"
LANGUAGES: Dict[str, str] = {"tr": "Türkçe", "en": "English"}

_INSTALLED_FLAG = "_ev_i18n_installed"
_REPORT_ENV = "DASHBOARD_I18N_REPORT"

# Sayı benzeri parçalar: 17.375 · 43,8 · 2026-12-11 · 04:54:27 · 7
_NUM_RE = re.compile(r"\d(?:[\d.,:/-]*\d)?")
# Türkçe biçimli sayılar: binlik nokta ve/veya ondalık virgül
_TR_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+(?:,\d+)?$")
_TR_DECIMAL_RE = re.compile(r"^\d+,\d+$")
_LETTER_RE = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşü]")
_TURKISH_HINT_RE = re.compile(r"[ÇĞİÖŞÜçğıöşü]")
_TURKISH_WORD_RE = re.compile(
    r"\b(ve|pay|payı|oran|oranı|soket|istasyon|il|gün|tip|tarih|sayı|toplam|ort|kayıt|veri|yok|tüm|yeni|eski)\b",
    re.IGNORECASE,
)
_HTML_TEXT_RE = re.compile(r"(>)([^<>]+)(<)")
_HTML_TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")
_HOVER_SPLIT_RE = re.compile(r"(%\{[^}]*\}|<[^>]+>)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÇĞİÖŞÜ0-9*(])")

# Yeni geliştirilen modüller/etiketler için alan sözlüğü (yalnızca tam eşleşme yoksa devreye girer)
_FALLBACK_GLOSSARY = [
    (r"\bSoket Sayısı\b", "Socket Count"),
    (r"\bİstasyon Sayısı\b", "Station Count"),
    (r"\bKurulu Güç\b", "Installed Power"),
    (r"\bPazar Payı\b", "Market Share"),
    (r"\bUltra-Hızlı\b", "Ultra-Fast"),
    (r"\bKayıtlı\b", "Registered"),
    (r"\bBenzersiz\b", "Unique"),
    (r"\bOrtalama\b", "Average"),
    (r"\bToplam\b", "Total"),
    (r"\bOperatör\b", "Operator"),
    (r"\bDağılımı\b", "Distribution"),
    (r"\bDeğişimi\b", "Change"),
    (r"\bKarşılaştırması\b", "Comparison"),
    (r"\bAnalizi\b", "Analysis"),
    (r"\bGünlük\b", "Daily"),
    (r"\bHaftalık\b", "Weekly"),
    (r"\bAylık\b", "Monthly"),
    (r"\bBütçe\b", "Budget"),
    (r"\bHedef\b", "Target"),
    (r"\bMaliyet\b", "Cost"),
    (r"\bTarih\b", "Date"),
    (r"\bSoket\b", "Socket"),
    (r"\bİstasyon\b", "Station"),
    (r"\bPayı\b", "Share"),
    (r"\bİl\b", "Province"),
]
_COMPILED_FALLBACK = [(re.compile(pat, re.IGNORECASE), rep) for pat, rep in _FALLBACK_GLOSSARY]

_COMPILED_PATTERNS = [(re.compile(src), dst) for src, dst in PATTERNS]
_missing: set = set()


# ------------------------------------------------------------------------------
# Dil durumu
# ------------------------------------------------------------------------------
def get_language() -> str:
    """Seçili arayüz dilini döndürür (varsayılan: Türkçe)."""
    try:
        import streamlit as st

        lang = st.session_state.get(LANG_KEY)
    except Exception:  # Streamlit oturumu dışında (testler, betikler)
        lang = None
    return lang if lang in LANGUAGES else DEFAULT_LANG


# ------------------------------------------------------------------------------
# Metin çevirisi
# ------------------------------------------------------------------------------
def _convert_number(token: str) -> str:
    """Türkçe sayı biçimini İngilizce biçime çevirir (17.375,5 -> 17,375.5)."""
    if _TR_THOUSANDS_RE.match(token) or _TR_DECIMAL_RE.match(token):
        return token.replace(".", "\x00").replace(",", ".").replace("\x00", ",")
    return token


def _record_missing(text: str) -> None:
    path = os.environ.get(_REPORT_ENV)
    if not path or text in _missing:
        return
    if not _TURKISH_HINT_RE.search(text) and not _TURKISH_WORD_RE.search(text):
        return
    _missing.add(text)
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text.replace("\n", "\\n") + "\n")
    except OSError:
        pass


def _lookup(core: str) -> Optional[str]:
    """Tek bir metin parçasını sözlükten çevirir; bulunamazsa None."""
    hit = EXACT.get(core)
    if hit is not None:
        return hit

    # Sayıları yer tutucuya çevirip şablon ara: "Pay: %{0}" gibi
    tokens = _NUM_RE.findall(core)
    if tokens:
        counter = iter(range(len(tokens)))
        key = _NUM_RE.sub(lambda _m: "{%d}" % next(counter), core)
        tmpl = TEMPLATES.get(key)
        if tmpl is not None:
            return tmpl.format(*[_convert_number(t) for t in tokens])

    # İçinde serbest ad (il, operatör, tarih) geçen kalıplar
    for rx, dst in _COMPILED_PATTERNS:
        m = rx.match(core)
        if m:
            groups = [translate(g) if g is not None else "" for g in m.groups()]
            return dst.format(*groups)
    return None


def _fallback_translate(core: str) -> str:
    """Bilinmeyen yeni geliştirme metinleri için sayı ve alan terimi dönüşümü uygular."""
    converted = _NUM_RE.sub(lambda m: _convert_number(m.group(0)), core)
    # Tamamı büyük harf olan şirket/özel adları koru
    if converted.isupper():
        return converted
    if not _TURKISH_HINT_RE.search(core) and not _TURKISH_WORD_RE.search(core):
        return converted
    result = converted
    for rx, rep in _COMPILED_FALLBACK:
        result = rx.sub(rep, result)
    return result


def _translate_core(core: str, depth: int = 0) -> str:
    hit = _lookup(core)
    if hit is not None:
        return hit

    if depth < 2:
        # Çok satırlı metinleri satır satır, sonra cümle cümle dene
        if "\n" in core:
            return "\n".join(_translate_piece(line, depth + 1) for line in core.split("\n"))
        parts = _SENTENCE_SPLIT_RE.split(core)
        if len(parts) > 1:
            return " ".join(_translate_piece(p, depth + 1) for p in parts)
        # "Başlık: değer" biçimindeki metinler
        if ": " in core:
            head, _, tail = core.partition(": ")
            head_t = _lookup(head + ":")
            if head_t is None:
                head_t = _lookup(head)
                if head_t is not None:
                    head_t += ":"
            if head_t is not None:
                return f"{head_t} {_translate_piece(tail, depth + 1)}"

    # Çeviri yoksa alan sözlüğü fallback'i uygula ve eksik raporuna kaydet
    _record_missing(core)
    return _fallback_translate(core)


def _translate_piece(text: str, depth: int = 0) -> str:
    """Baştaki/sondaki boşlukları ve markdown vurgu işaretlerini koruyarak çevirir."""
    if not text or not text.strip():
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    core = text.strip()

    # **kalın**, _italik_ gibi sarmalayıcıları koru
    for wrap in ("**", "__", "*", "_", "`"):
        if len(core) > 2 * len(wrap) and core.startswith(wrap) and core.endswith(wrap):
            inner = core[len(wrap): -len(wrap)]
            if wrap not in inner:
                return f"{lead}{wrap}{_translate_piece(inner, depth)}{wrap}{trail}"

    if not _LETTER_RE.search(core):
        hit = _lookup(core)
        if hit is None:
            hit = _NUM_RE.sub(lambda m: _convert_number(m.group(0)), core)
        return lead + hit + trail
    return lead + _translate_core(core, depth) + trail


def translate(text: Any, lang: Optional[str] = None) -> Any:
    """Bir metni seçili dile çevirir. Metin olmayan değerler aynen döner."""
    if not isinstance(text, str) or not text:
        return text
    lang = lang or get_language()
    if lang == DEFAULT_LANG:
        return text
    if _HTML_TAG_RE.search(text):
        return _translate_html(text)
    return _translate_piece(text)


def _translate_html(html: str) -> str:
    """HTML/markdown içindeki etiketlere dokunmadan yalnızca metin düğümlerini çevirir."""
    first = html.find("<")
    head = _translate_piece(html[:first]) if first > 0 else ""
    last = html.rfind(">")
    tail = _translate_piece(html[last + 1:]) if last + 1 < len(html) else ""
    body = html[max(first, 0): last + 1]
    body = _HTML_TEXT_RE.sub(lambda m: m.group(1) + _translate_piece(m.group(2)) + m.group(3), body)
    return head + body + tail


def _translate_hover(template: str) -> str:
    """Plotly hovertemplate: %{...} ve etiketleri koruyup metin parçalarını çevirir."""
    pieces = _HOVER_SPLIT_RE.split(template)
    out = []
    for piece in pieces:
        if not piece or _HOVER_SPLIT_RE.fullmatch(piece):
            out.append(piece)
            continue
        stripped = piece.strip()
        suffix = ""
        while stripped and stripped[-1] in ":=":
            suffix = stripped[-1] + suffix
            stripped = stripped[:-1].rstrip()
        if stripped and _LETTER_RE.search(stripped):
            lead = piece[: len(piece) - len(piece.lstrip())]
            trail = piece[len(piece.rstrip()):]
            if "=" in stripped and not suffix:
                head, _, value = stripped.partition("=")
                text = f"{_translate_piece(head)}={translate_value(value)}"
            else:
                text = _translate_piece(stripped)
            out.append(f"{lead}{text}{suffix}{trail}")
        else:
            out.append(piece)
    return "".join(out)


def translate_value(value: Any) -> Any:
    """Tablo ve grafik kategorileri için yalnızca birebir sözlük eşleşmesi."""
    if isinstance(value, str):
        hit = EXACT.get(value.strip())
        if hit is not None:
            return hit
        if not _LETTER_RE.search(value):
            return _NUM_RE.sub(lambda m: _convert_number(m.group(0)), value)
    return value


# ------------------------------------------------------------------------------
# Plotly ve tablo çevirisi
# ------------------------------------------------------------------------------
def _translate_seq(seq: Any, exact_only: bool = True) -> Any:
    if seq is None or isinstance(seq, (str, bytes)):
        return seq
    try:
        items = list(seq)
    except TypeError:
        return seq
    if not items or not any(isinstance(v, str) for v in items):
        return seq
    fn = translate_value if exact_only else translate
    return [fn(v) for v in items]


def _translate_title(obj: Any) -> None:
    title = getattr(obj, "title", None)
    if title is not None and getattr(title, "text", None):
        title.text = translate(title.text)


def translate_figure(fig: Any) -> Any:
    """Plotly figürünün bir kopyasını seçili dile çevirir."""
    if get_language() == DEFAULT_LANG or fig is None:
        return fig
    try:
        import plotly.graph_objects as go

        fig = go.Figure(fig)
    except Exception:
        return fig

    layout = fig.layout
    layout.separators = ".,"
    _translate_title(layout)
    if layout.legend is not None:
        _translate_title(layout.legend)
    for name in dir(layout):
        if name.startswith(("xaxis", "yaxis", "coloraxis", "polar", "geo")):
            sub = getattr(layout, name, None)
            if sub is None:
                continue
            _translate_title(sub)
            colorbar = getattr(sub, "colorbar", None)
            if colorbar is not None:
                _translate_title(colorbar)
            ticktext = getattr(sub, "ticktext", None)
            if ticktext:
                sub.ticktext = _translate_seq(ticktext, exact_only=False)
    for ann in layout.annotations or ():
        if ann.text:
            ann.text = translate(ann.text)
    for menu in layout.updatemenus or ():
        for button in menu.buttons or ():
            if button.label:
                button.label = translate(button.label)

    for trace in fig.data:
        if getattr(trace, "name", None):
            trace.name = translate(trace.name)
        if getattr(trace, "hovertemplate", None):
            trace.hovertemplate = _translate_hover(trace.hovertemplate)
        for attr in ("x", "y", "labels", "ids", "parents", "locations_text"):
            if hasattr(trace, attr):
                val = getattr(trace, attr, None)
                if val is not None:
                    new_val = _translate_seq(val)
                    if new_val is not val:
                        try:
                            setattr(trace, attr, new_val)
                        except Exception:
                            pass
        if hasattr(trace, "text"):
            txt = getattr(trace, "text", None)
            if isinstance(txt, str):
                trace.text = translate(txt)
            elif txt is not None:
                new_txt = _translate_seq(txt)
                if new_txt is not txt:
                    trace.text = new_txt
        if hasattr(trace, "texttemplate") and getattr(trace, "texttemplate", None):
            trace.texttemplate = _translate_hover(trace.texttemplate)
        marker = getattr(trace, "marker", None)
        colorbar = getattr(marker, "colorbar", None) if marker is not None else None
        if colorbar is not None:
            _translate_title(colorbar)
        if hasattr(trace, "colorbar") and trace.colorbar is not None:
            _translate_title(trace.colorbar)
        if hasattr(trace, "header") and trace.header is not None and trace.header.values is not None:
            trace.header.values = _translate_seq(trace.header.values, exact_only=False)
    return fig


def _translate_dataframe_args(data: Any, kwargs: Dict[str, Any]) -> Any:
    """Sütun başlıklarını column_config ile, metin hücrelerini kopya üzerinde çevirir."""
    try:
        import pandas as pd
    except Exception:  # pragma: no cover
        return data

    if isinstance(data, pd.DataFrame):
        df = data.copy()
        for col in df.columns:
            dtype = df[col].dtype
            if dtype == object or pd.api.types.is_string_dtype(dtype) or isinstance(dtype, pd.CategoricalDtype):
                df[col] = df[col].astype(object).map(translate_value)
        if isinstance(df.index, pd.Index) and df.index.dtype == object:
            df.index = df.index.map(translate_value)
        columns = list(df.columns)
    else:
        df = data
        frame = getattr(data, "data", None)  # pandas Styler
        columns = list(frame.columns) if isinstance(frame, pd.DataFrame) else []

    config = dict(kwargs.get("column_config") or {})
    for col in columns:
        if not isinstance(col, str):
            continue
        current = config.get(col)
        if current is None:
            label = translate(col)
            if label != col:
                config[col] = label
        elif isinstance(current, dict) and not current.get("label"):
            label = translate(col)
            if label != col:
                current = dict(current)
                current["label"] = label
                config[col] = current
    if config:
        kwargs["column_config"] = config
    return df


# ------------------------------------------------------------------------------
# Streamlit fonksiyonlarını sarma
# ------------------------------------------------------------------------------
def _arg_or_kw(args: tuple, kwargs: Dict[str, Any], index: int, name: str):
    if len(args) > index:
        return args[index], True
    return kwargs.get(name), False


def _set_arg(args: list, kwargs: Dict[str, Any], index: int, name: str, value: Any, positional: bool) -> None:
    if positional:
        args[index] = value
    elif name in kwargs:
        kwargs[name] = value


@functools.lru_cache(maxsize=4096)
def _english_label(text: str) -> str:
    return translate(text, lang="en")


def _choice_call(func: Callable, offset: int, args: tuple, kwargs: Dict[str, Any]) -> Any:
    """Seçim widget'ları (radio, selectbox, multiselect, segmented_control, pills).

    Etiketler çevrilir ama uygulamaya daima orijinal (Türkçe) değer döner. Dil
    değiştirilirken tarayıcı bir anlığına çevrilmiş etiketi ("Overview") geri
    gönderebilir; bu değer burada orijinal seçeneğe ("Genel Bakış") geri eşlenir.
    """
    args = list(args)
    original_fmt = kwargs.get("format_func")
    options, _ = _arg_or_kw(tuple(args), kwargs, offset + 1, "options")
    try:
        opt_list = list(options) if options is not None else []
    except TypeError:
        opt_list = []

    reverse: Dict[str, Any] = {}
    for opt in opt_list:
        try:
            base = original_fmt(opt) if original_fmt is not None else str(opt)
        except Exception:
            continue
        for label in (base, _english_label(base)):
            if isinstance(label, str):
                reverse.setdefault(label, opt)

    def restore(value: Any) -> Any:
        if not reverse:
            return value
        if isinstance(value, (list, tuple)):
            return type(value)(restore(v) for v in value)
        try:
            if value in opt_list:
                return value
        except Exception:
            return value
        if isinstance(value, str) and value in reverse:
            return reverse[value]
        return value

    key = kwargs.get("key")
    if key is not None and key != LANG_KEY:
        try:
            import streamlit as st

            if key in st.session_state:
                current = st.session_state[key]
                fixed = restore(current)
                if fixed is not current and fixed != current:
                    st.session_state[key] = fixed
        except Exception:
            pass

    if get_language() != DEFAULT_LANG:
        value, positional = _arg_or_kw(tuple(args), kwargs, offset, "label")
        if value is not None:
            _set_arg(args, kwargs, offset, "label", translate(value), positional)
        if isinstance(kwargs.get("help"), str):
            kwargs["help"] = translate(kwargs["help"])
        if original_fmt is None:
            kwargs["format_func"] = lambda v: translate(str(v))
        else:
            kwargs["format_func"] = lambda v, _o=original_fmt: translate(_o(v))
    return restore(func(*args, **kwargs))


def _record_call(kind: str, func_name: str, offset: int, args: Sequence[Any], kwargs: Dict[str, Any]) -> None:
    """Zero-overhead hook feeding already-translated UI elements to the active PDF recorder."""
    capture = get_active_capture()
    if capture is None:
        return
    i0 = offset
    if kind == "metric":
        label, _ = _arg_or_kw(tuple(args), kwargs, i0, "label")
        value, _ = _arg_or_kw(tuple(args), kwargs, i0 + 1, "value")
        delta, _ = _arg_or_kw(tuple(args), kwargs, i0 + 2, "delta")
        capture.record_metric(label, value, delta)
    elif kind == "plotly":
        fig, _ = _arg_or_kw(tuple(args), kwargs, i0, "figure_or_data")
        capture.record_plotly(fig)
    elif kind == "dataframe":
        data, _ = _arg_or_kw(tuple(args), kwargs, i0, "data")
        capture.record_dataframe(data, column_config=kwargs.get("column_config"))
    elif kind == "text":
        body, _ = _arg_or_kw(tuple(args), kwargs, i0, "body")
        capture.record_text(func_name, body)
    elif kind == "write":
        if len(args) == i0 + 1 and isinstance(args[i0], str):
            capture.record_text("write", args[i0])


def _make_wrapper(func: Callable, kind: str, bound: bool) -> Callable:
    offset = 0 if bound else 1  # sınıf metodlarında args[0] = self
    func_name = getattr(func, "__name__", kind)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if kind == "choice":
            return _choice_call(func, offset, args, kwargs)
        if get_language() == DEFAULT_LANG:
            _record_call(kind, func_name, offset, args, kwargs)
            return func(*args, **kwargs)
        args = list(args)
        i0 = offset

        def tr_arg(index: int, name: str, fn: Callable = translate) -> None:
            value, positional = _arg_or_kw(tuple(args), kwargs, index, name)
            if value is not None:
                _set_arg(args, kwargs, index, name, fn(value), positional)

        if "help" in kwargs and isinstance(kwargs["help"], str):
            kwargs["help"] = translate(kwargs["help"])

        if kind == "text":
            tr_arg(i0, "body")
        elif kind == "write":
            if len(args) == i0 + 1 and isinstance(args[i0], str):
                args[i0] = translate(args[i0])
        elif kind == "metric":
            tr_arg(i0, "label")
            tr_arg(i0 + 1, "value")
            tr_arg(i0 + 2, "delta")
        elif kind == "label":
            tr_arg(i0, "label")
        elif kind == "tabs":
            value, positional = _arg_or_kw(tuple(args), kwargs, i0, "tabs")
            if value is not None:
                _set_arg(args, kwargs, i0, "tabs", [translate(t) for t in value], positional)
        elif kind == "plotly":
            value, positional = _arg_or_kw(tuple(args), kwargs, i0, "figure_or_data")
            if value is not None:
                _set_arg(args, kwargs, i0, "figure_or_data", translate_figure(value), positional)
        elif kind == "dataframe":
            value, positional = _arg_or_kw(tuple(args), kwargs, i0, "data")
            if value is not None:
                _set_arg(args, kwargs, i0, "data", _translate_dataframe_args(value, kwargs), positional)
        elif kind == "spinner":
            tr_arg(i0, "text")
        _record_call(kind, func_name, offset, args, kwargs)
        return func(*args, **kwargs)

    wrapper.__wrapped_i18n__ = True  # type: ignore[attr-defined]
    return wrapper


def _make_column_wrapper(func: Callable) -> Callable:
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if get_language() != DEFAULT_LANG:
            args = list(args)
            if args and isinstance(args[0], str):
                args[0] = translate(args[0])
            for name in ("label", "help"):
                if isinstance(kwargs.get(name), str):
                    kwargs[name] = translate(kwargs[name])
        return func(*args, **kwargs)

    return wrapper


_KINDS: Dict[str, Iterable[str]] = {
    "text": ("markdown", "caption", "info", "warning", "error", "success", "title", "header", "subheader", "text"),
    "write": ("write",),
    "metric": ("metric",),
    "label": ("expander", "button", "download_button", "checkbox", "toggle", "slider", "select_slider",
              "date_input", "number_input", "text_input", "popover"),
    "choice": ("selectbox", "radio", "multiselect", "segmented_control", "pills"),
    "tabs": ("tabs",),
    "plotly": ("plotly_chart",),
    "dataframe": ("dataframe", "table", "data_editor"),
    "spinner": ("spinner",),
}


def install_translation(st_module: Any) -> None:
    """Streamlit görüntüleme fonksiyonlarını bir kez çeviri katmanıyla sarar."""
    if getattr(st_module, _INSTALLED_FLAG, False):
        return
    from streamlit.delta_generator import DeltaGenerator

    for kind, names in _KINDS.items():
        for name in names:
            cls_func = getattr(DeltaGenerator, name, None)
            if callable(cls_func) and not getattr(cls_func, "__wrapped_i18n__", False):
                setattr(DeltaGenerator, name, _make_wrapper(cls_func, kind, bound=False))
            mod_func = getattr(st_module, name, None)
            if callable(mod_func) and not getattr(mod_func, "__wrapped_i18n__", False):
                setattr(st_module, name, _make_wrapper(mod_func, kind, bound=True))

    cc = getattr(st_module, "column_config", None)
    if cc is not None:
        for name in dir(cc):
            if name.endswith("Column"):
                setattr(cc, name, _make_column_wrapper(getattr(cc, name)))

    setattr(st_module, _INSTALLED_FLAG, True)


_SWITCH_CSS = """
<style>
.sidebar-lang-label {
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #94A3B8 !important;
    padding: 0 4px 2px 4px;
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] {
    margin-bottom: 10px;
    padding-bottom: 12px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.12);
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] > div,
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] [role="radiogroup"] {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: nowrap !important;
    gap: 0 !important;
    width: 100% !important;
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button {
    flex: 1 1 0 !important;
    min-width: 0 !important;
    background-color: rgba(255, 255, 255, 0.04) !important;
    border: 1px solid rgba(255, 255, 255, 0.16) !important;
    min-height: 32px !important;
    padding: 2px 10px !important;
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button p {
    color: #CBD5E1 !important;
    font-size: 12.5px !important;
    font-weight: 500 !important;
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button:hover {
    background-color: rgba(255, 255, 255, 0.10) !important;
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[kind="segmented_controlActive"],
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[aria-checked="true"],
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[aria-pressed="true"] {
    background-color: var(--primary-teal, #087E89) !important;
    border-color: var(--primary-teal, #087E89) !important;
}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] p,
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[aria-checked="true"] p,
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[aria-pressed="true"] p {
    color: #FFFFFF !important;
    font-weight: 600 !important;
}
</style>
"""


def render_language_switch(st_module: Any, show_label: bool = True) -> str:
    """Dil seçicisini çizer ve seçili dili döndürür (üst çubukta etiketsiz kullanılır)."""
    st_module.markdown(_SWITCH_CSS, unsafe_allow_html=True)
    if show_label:
        st_module.markdown('<div class="sidebar-lang-label">Dil / Language</div>', unsafe_allow_html=True)
    choice = st_module.segmented_control(
        "Dil / Language",
        options=list(LANGUAGES.keys()),
        default=DEFAULT_LANG,
        required=True,
        format_func=lambda code: LANGUAGES[code],
        key=LANG_KEY,
        bind="query-params",
        label_visibility="collapsed",
        width="stretch",
    )
    return choice if choice in LANGUAGES else DEFAULT_LANG


__all__: List[str] = [
    "LANG_KEY",
    "LANGUAGES",
    "get_language",
    "install_translation",
    "render_language_switch",
    "translate",
    "translate_figure",
    "translate_value",
]
