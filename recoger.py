"""Recoge las noticias de los medios de fuentes.json y genera:

- web/noticias.json      lista ligera para la portada
- web/a/<id>.json        artículo completo de cada noticia (texto, imágenes y vídeos)

El texto completo sale del propio feed cuando el medio lo incluye; si no, se descarga
la página de la noticia y se extrae el artículo con trafilatura.
Los artículos ya generados se reutilizan entre ejecuciones (caché en web/a).
"""
import gzip
import hashlib
import html
import json
import re
import ssl
import sys
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

from clasificar import clasificar

try:
    import trafilatura
except ImportError:  # sin trafilatura solo se usa el texto del feed
    trafilatura = None

VERSION = 1  # súbelo para regenerar todos los artículos guardados
RAIZ = Path(__file__).resolve().parent
WEB = RAIZ / "web"
ARTICULOS = WEB / "a"
UA = "Mozilla/5.0 (compatible; AducciGameFeed/1.0)"
UA_NAVEGADOR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
try:  # certificados actualizados (certifi viene con trafilatura)
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()
MIN_TEXTO_FEED = 1500   # caracteres de texto para dar por bueno el artículo del feed
MIN_TEXTO_WEB = 400

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "media": "http://search.yahoo.com/mrss/",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
}
IMG_RE = re.compile(r"<img[^>]+?(?:data-src|data-lazy-src|src)=[\"']([^\"']+)[\"']", re.I)
TAG_RE = re.compile(r"<[^>]+>")
ESPACIOS_RE = re.compile(r"\s+")


# ---------------------------------------------------------------- utilidades

def descargar(url, acepta="*/*"):
    """Descarga una URL. Si falla, reintenta una vez identificándose como navegador normal."""
    ultimo_error = None
    for ua in (UA, UA_NAVEGADOR):
        req = urllib.request.Request(url, headers={
            "User-Agent": ua, "Accept": acepta, "Accept-Encoding": "gzip",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"})
        try:
            with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as r:
                datos = r.read()
                if r.headers.get("Content-Encoding") == "gzip" or datos[:2] == b"\x1f\x8b":
                    datos = gzip.decompress(datos)
                return datos, r.headers.get_content_charset()
        except Exception as e:
            ultimo_error = e
    raise ultimo_error


def texto(el):
    return (el.text or "").strip() if el is not None else ""


def solo_texto(html_txt):
    t = html.unescape(TAG_RE.sub(" ", html_txt or ""))
    return ESPACIOS_RE.sub(" ", t).strip()


def recortar(t, largo=220):
    return t if len(t) <= largo else t[:largo].rsplit(" ", 1)[0] + "…"


def fecha_iso(valor):
    if not valor:
        return None
    valor = valor.strip()
    try:
        d = parsedate_to_datetime(valor)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def id_de(enlace):
    return hashlib.sha1(enlace.encode("utf-8")).hexdigest()[:14]


# ---------------------------------------------------------------- feeds

def buscar_imagen(item, *html_bloques):
    for el in item.findall("media:content", NS) + item.findall("media:group/media:content", NS):
        url = el.get("url")
        if url and (el.get("medium") == "image" or (el.get("type") or "").startswith("image")
                    or re.search(r"\.(jpe?g|png|webp|gif)", url, re.I)):
            return url
    for el in item.findall("media:thumbnail", NS) + item.findall("media:group/media:thumbnail", NS):
        if el.get("url"):
            return el.get("url")
    for el in item.findall("enclosure"):
        if (el.get("type") or "").startswith("image") and el.get("url"):
            return el.get("url")
    for bloque in html_bloques:
        m = IMG_RE.search(bloque or "")
        if m:
            return html.unescape(m.group(1))
    return None


def parsear(xml_bytes):
    raiz = ET.fromstring(xml_bytes.lstrip())
    items = []
    if raiz.tag.endswith("rss") or raiz.find("channel") is not None:
        for it in raiz.iter("item"):
            desc = texto(it.find("description"))
            cont = texto(it.find("content:encoded", NS))
            items.append({
                "titulo": html.unescape(texto(it.find("title"))),
                "enlace": texto(it.find("link")),
                "fecha": fecha_iso(texto(it.find("pubDate")) or texto(it.find("dc:date", NS))),
                "imagen": buscar_imagen(it, desc, cont),
                "_desc": desc, "_cont": cont,
                "_cats": [c.text.strip() for c in it.findall("category") if c.text],
            })
    else:  # Atom
        for it in raiz.findall("atom:entry", NS):
            enlace = ""
            for l in it.findall("atom:link", NS):
                if l.get("rel", "alternate") == "alternate":
                    enlace = l.get("href", "")
                    break
            resumen = texto(it.find("atom:summary", NS))
            contenido = texto(it.find("atom:content", NS))
            items.append({
                "titulo": html.unescape(texto(it.find("atom:title", NS))),
                "enlace": enlace,
                "fecha": fecha_iso(texto(it.find("atom:published", NS)) or texto(it.find("atom:updated", NS))),
                "imagen": buscar_imagen(it, resumen, contenido),
                "_desc": resumen, "_cont": contenido,
                "_cats": [c.get("term", "") for c in it.findall("atom:category", NS) if c.get("term")],
            })
    return [i for i in items if i["titulo"] and i["enlace"]]


# ---------------------------------------------------------------- vídeos

IFRAME_RE = re.compile(r"<iframe\b([^>]*)>(?:.*?</iframe>)?", re.I | re.S)
VIDEO_TAG_RE = re.compile(r"<video\b.*?</video>", re.I | re.S)
LITE_YT_RE = re.compile(r"<(?:lite-youtube|div)\b[^>]*?(?:videoid|data-youtube-id|data-videoid)=[\"']([\w-]{11})[\"'][^>]*>", re.I)
YT_ID_RE = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=|v/|shorts/)|youtu\.be/)([\w-]{11})", re.I)
SRC_RE = re.compile(r"(?:data-src|data-lazy-src|src)=[\"']([^\"']+)[\"']", re.I)
HOSTS_VIDEO = ("dailymotion", "vimeo", "twitch", "jwplayer", "jwplatform", "brightcove",
               "player", "video", "streamable", "kaltura", "vid.")


def marcar_videos(h):
    """Sustituye los vídeos del HTML por marcas de texto que sobreviven a la extracción."""
    def iframe(m):
        attrs = m.group(1)
        src = (SRC_RE.search(attrs) or [None, ""])[1]
        yt = YT_ID_RE.search(src)
        if yt:
            return f"<p>[[YT:{yt.group(1)}]]</p>"
        if any(h in src.lower() for h in HOSTS_VIDEO):
            return "<p>[[VIDEO]]</p>"
        return ""
    h = IFRAME_RE.sub(iframe, h)
    h = LITE_YT_RE.sub(lambda m: f"<p>[[YT:{m.group(1)}]]</p>", h)
    h = VIDEO_TAG_RE.sub("<p>[[VIDEO]]</p>", h)
    return h


def poner_videos(h, enlace, yt_ids, hay_otro_video):
    """Convierte las marcas en vídeos de YouTube o en enlaces a la noticia original."""
    vistos = set()

    def yt(m):
        vid = m.group(1)
        if vid in vistos:
            return ""
        vistos.add(vid)
        return (f'<div class="video"><iframe src="https://www.youtube-nocookie.com/embed/{vid}" '
                'title="Vídeo" loading="lazy" allow="accelerometer; encrypted-media; gyroscope; picture-in-picture; fullscreen" '
                'allowfullscreen></iframe></div>')

    enlace_video = (f'<p class="video-enlace"><a href="{html.escape(enlace)}" target="_blank" rel="noopener">'
                    '▶ Ver el vídeo en la noticia original</a></p>')
    h = re.sub(r"(?:<p>\s*)?\[\[YT:([\w-]{11})\]\](?:\s*</p>)?", yt, h)
    puso_enlace = "[[VIDEO]]" in h
    h = re.sub(r"(?:<p>\s*)?\[\[VIDEO\]\](?:\s*</p>)?", enlace_video, h, count=1)
    h = h.replace("[[VIDEO]]", "")
    # Vídeos que la extracción se comió: se ponen al principio
    faltan = "".join(yt(re.match(r"([\w-]{11})", v)) for v in yt_ids if v not in vistos)
    if hay_otro_video and not puso_enlace:
        faltan += enlace_video
    return faltan + h


# ---------------------------------------------------------------- limpieza del HTML

PERMITIDAS = {"p", "br", "h2", "h3", "h4", "ul", "ol", "li", "blockquote", "strong", "em",
              "a", "img", "figure", "figcaption", "hr", "table", "thead", "tbody", "tr", "td", "th"}
RENOMBRAR = {"b": "strong", "i": "em", "h1": "h2", "h5": "h4", "h6": "h4"}
DESCARTAR = {"script", "style", "noscript", "iframe", "svg", "form", "button", "nav", "aside",
             "footer", "header", "select", "template", "object", "embed"}
VACIAS = {"br", "img", "hr"}


class Limpiador(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.out, self.saltar, self.imgs = base, [], 0, set()

    def handle_starttag(self, tag, attrs):
        if tag in DESCARTAR:
            if tag not in VACIAS:
                self.saltar += 1
            return
        if self.saltar:
            return
        tag = RENOMBRAR.get(tag, tag)
        if tag not in PERMITIDAS:
            return
        a = dict(attrs)
        if tag == "img":
            src = a.get("data-src") or a.get("data-lazy-src") or a.get("data-original") or a.get("src") or ""
            if not src and a.get("srcset"):
                src = a["srcset"].split(",")[0].split()[0]
            src = urljoin(self.base, src.strip())
            if (not src.startswith("http") or src in self.imgs or a.get("width") in ("1", "0")
                    or re.search(r"(pixel|tracking|spacer|blank)\.(gif|png)", src, re.I)):
                return
            self.imgs.add(src)
            alt = html.escape(a.get("alt") or "", quote=True)
            self.out.append(f'<img src="{html.escape(src, quote=True)}" alt="{alt}" loading="lazy" referrerpolicy="no-referrer">')
        elif tag == "a":
            href = urljoin(self.base, (a.get("href") or "").strip())
            if href.startswith("http"):
                self.out.append(f'<a href="{html.escape(href, quote=True)}" target="_blank" rel="noopener">')
            else:
                self.out.append("<a>")
        else:
            self.out.append(f"<{tag}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in DESCARTAR:
            if tag not in VACIAS and self.saltar:
                self.saltar -= 1
            return
        if self.saltar:
            return
        tag = RENOMBRAR.get(tag, tag)
        if tag in PERMITIDAS and tag not in VACIAS:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.saltar:
            self.out.append(html.escape(data, quote=False))


def limpiar_html(h, base):
    p = Limpiador(base)
    p.feed(h)
    p.close()
    limpio = "".join(p.out)
    limpio = re.sub(r"<(p|li|h2|h3|h4|figcaption|strong|em)>\s*</\1>", "", limpio)
    return limpio.strip()


# ---------------------------------------------------------------- artículos

def extraer_de_web(enlace):
    datos, charset = descargar(enlace, "text/html,application/xhtml+xml")
    crudo = datos.decode(charset or "utf-8", errors="replace")
    if not charset:
        m = re.search(r"<meta[^>]+charset=[\"']?([\w-]+)", crudo[:3000], re.I)
        if m and m.group(1).lower() not in ("utf-8", "utf8"):
            try:
                crudo = datos.decode(m.group(1), errors="replace")
            except LookupError:
                pass
    marcado = marcar_videos(crudo)
    extraido = trafilatura.extract(
        marcado, url=enlace, output_format="html", include_images=True, include_links=True,
        include_tables=True, include_comments=False, favor_recall=True,
    ) or ""
    return marcado, extraido


def construir_articulo(n):
    """Devuelve el artículo completo de una noticia (dict) listo para guardar."""
    enlace = n["enlace"]
    feed_html = max((n["_cont"], n["_desc"]), key=lambda x: len(solo_texto(x)))
    fuente_html, parcial, origen = feed_html, True, "feed"

    if len(solo_texto(feed_html)) >= MIN_TEXTO_FEED:
        fuente_html, parcial = marcar_videos(feed_html), False
    elif trafilatura is not None:
        try:
            marcado, extraido = extraer_de_web(enlace)
            if len(solo_texto(extraido)) >= MIN_TEXTO_WEB:
                fuente_html, parcial, origen = extraido, False, "web"
                # vídeos de la página que la extracción pudo descartar
                feed_html = marcado
            else:
                fuente_html = marcar_videos(feed_html)
        except Exception as e:
            print(f"  · sin página ({e.__class__.__name__}) {enlace}", file=sys.stderr)
            fuente_html = marcar_videos(feed_html)
    else:
        fuente_html = marcar_videos(feed_html)

    # Vídeos presentes en el origen completo (página o feed), por si la extracción los quitó
    origen_completo = feed_html if origen == "web" else fuente_html
    yt_ids = list(dict.fromkeys(re.findall(r"\[\[YT:([\w-]{11})\]\]", origen_completo)))
    hay_otro = "[[VIDEO]]" in origen_completo
    if origen == "web":
        # solo vídeos que estuvieran dentro del artículo extraído o, si no hay ninguno, el primero de la página
        en_articulo = re.findall(r"\[\[YT:([\w-]{11})\]\]", fuente_html)
        yt_ids = en_articulo or yt_ids[:1]
        hay_otro = "[[VIDEO]]" in fuente_html

    cuerpo = limpiar_html(fuente_html, enlace)
    # restos de los reproductores de YouTube
    cuerpo = re.sub(r"<p>\s*(?:<a[^>]*>)?\s*(?:Ver en YouTube|Watch on YouTube|Ver vídeo en YouTube)\s*(?:</a>)?\s*</p>",
                    "", cuerpo, flags=re.I)
    cuerpo = re.sub(r"(?:<a[^>]*>)?\s*(?:Ver en YouTube|Watch on YouTube)\s*(?:</a>)?", "", cuerpo, flags=re.I)
    # titular repetido al principio del texto
    m = re.match(r"\s*(?:<img[^>]*>\s*)?<h[234]>(.*?)</h[234]>", cuerpo, re.S)
    if m and solo_texto(m.group(1)).lower() == n["titulo"].strip().lower():
        cuerpo = cuerpo.replace(m.group(0)[m.group(0).index("<h"):], "", 1)
    cuerpo = poner_videos(cuerpo, enlace, yt_ids, hay_otro)
    if n.get("imagen") and "<img" not in cuerpo[:1500]:
        cuerpo = (f'<img src="{html.escape(n["imagen"], quote=True)}" alt="" loading="lazy" '
                  f'referrerpolicy="no-referrer">' + cuerpo)

    return {
        "v": VERSION, "id": n["id"], "titulo": n["titulo"], "enlace": enlace, "fecha": n["fecha"],
        "fuente": n["fuente"], "imagen": n.get("imagen"), "parcial": parcial, "html": cuerpo,
    }


def asegurar_articulo(n):
    ruta = ARTICULOS / f"{n['id']}.json"
    if ruta.exists():
        try:
            if json.loads(ruta.read_text(encoding="utf-8")).get("v") == VERSION:
                return "caché"
        except ValueError:
            pass
    try:
        art = construir_articulo(n)
    except Exception as e:
        print(f"  · error en artículo {n['enlace']}: {e}", file=sys.stderr)
        art = {"v": VERSION, "id": n["id"], "titulo": n["titulo"], "enlace": n["enlace"], "fecha": n["fecha"],
               "fuente": n["fuente"], "imagen": n.get("imagen"), "parcial": True,
               "html": f"<p>{html.escape(n.get('resumen', ''))}</p>"}
    ruta.write_text(json.dumps(art, ensure_ascii=False), encoding="utf-8")
    return "nuevo" if not art["parcial"] else "parcial"


# ---------------------------------------------------------------- principal

def recoger_fuente(f, por_medio):
    try:
        datos, _ = descargar(f["feed"], "application/rss+xml, application/atom+xml, application/xml, text/xml, */*")
        items = parsear(datos)
        items.sort(key=lambda i: i["fecha"] or "", reverse=True)
        items = items[:por_medio]
        for i in items:
            i["fuente"] = f["id"]
            i["id"] = id_de(i["enlace"])
            i["resumen"] = recortar(solo_texto(i["_desc"] or i["_cont"]))
            i["seccion"], i["tema"] = clasificar(i["titulo"], i["_cats"], i["enlace"])
        print(f"OK    {f['nombre']}: {len(items)} noticias")
        return items, True
    except Exception as e:  # un medio caído no debe tumbar el resto
        print(f"FALLO {f['nombre']}: {e}", file=sys.stderr)
        return [], False


def main():
    if trafilatura is None:
        print("Aviso: trafilatura no está instalado; solo se usará el texto que traen los feeds.", file=sys.stderr)
    config = json.loads((RAIZ / "fuentes.json").read_text(encoding="utf-8"))
    por_medio = config.get("noticias_por_medio", 10)
    ARTICULOS.mkdir(parents=True, exist_ok=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        resultados = list(pool.map(lambda f: recoger_fuente(f, por_medio), config["fuentes"]))

    fuentes, noticias = [], []
    for f, (items, ok) in zip(config["fuentes"], resultados):
        fuentes.append({k: f[k] for k in ("id", "nombre", "color", "web", "idioma")} | {"ok": ok})
        noticias.extend(items)
    if not noticias:
        sys.exit("No se ha podido recoger ninguna noticia.")

    # quitar duplicados (mismo enlace en dos feeds)
    noticias = list({n["id"]: n for n in noticias}.values())

    with ThreadPoolExecutor(max_workers=8) as pool:
        estados = list(pool.map(asegurar_articulo, noticias))
    print("Artículos:", {e: estados.count(e) for e in set(estados)})

    # borrar artículos que ya no están en portada
    vigentes = {n["id"] for n in noticias}
    for ruta in ARTICULOS.glob("*.json"):
        if ruta.stem not in vigentes:
            ruta.unlink()

    noticias.sort(key=lambda i: i["fecha"] or "", reverse=True)
    portada = [{k: n.get(k) for k in ("id", "titulo", "fecha", "resumen", "imagen", "fuente", "seccion", "tema")}
               for n in noticias]
    print("Secciones:", {s: sum(n["seccion"] == s for n in portada) for s in ("videojuegos", "otros")})
    (WEB / "noticias.json").write_text(json.dumps({
        "actualizado": datetime.now(timezone.utc).isoformat(),
        "fuentes": fuentes,
        "noticias": portada,
    }, ensure_ascii=False), encoding="utf-8")
    print(f"Guardadas {len(portada)} noticias.")


if __name__ == "__main__":
    main()
