"""Decide si una noticia es de videojuegos o de otro tema (cine y series, música...).

Puntúa el titular, las categorías que pone el propio medio y la ruta de la URL.
Gana la sección con más puntos; en caso de empate, videojuegos.
Para ajustar la clasificación basta con añadir o quitar palabras de las listas.
"""
import re
import unicodedata
from urllib.parse import urlparse


def normalizar(t):
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("’", "'")
    # nombres que confunden: "Xbox Series X" no es una serie de TV, "Game of Thrones" no es un juego
    t = re.sub(r"\bseries [xs]\b|\bxbox series\b", " xbox ", t)
    t = re.sub(r"\bgame of thrones\b", " juego de tronos ", t)
    return t


def patron(palabras):
    return re.compile(r"(?<![\w+])(?:" + "|".join(re.escape(p) for p in palabras) + r")(?![\w+])")


# --------------------------------------------------------------------------- videojuegos
JUEGOS_FUERTE = patron("""juego|juegos|videojuego|videojuegos|jugar|jugadores|jugable|jugables|game|games|gaming|gamer|gamers|gameplay|videogame|videogames|consola|consolas|console|consoles|ps5|ps4|ps plus|playstation|xbox|game pass|nintendo|switch|switch 2|eshop|amiibo|steam|steam deck|epic games store|gog|dlc|dlcs|parche|patch|mods|speedrun|early access|acceso anticipado|remaster|remastered|remasterizado|rpg|jrpg|mmo|mmorpg|shooter|roguelike|roguelite|metroidvania|soulslike|battle royale|multijugador|multiplayer|co-op|cooperativo|metacritic|goty|the game awards|tga|tgas|gamescom|nintendo direct|state of play|xbox showcase|desarrollador|desarrolladora|desarrolladores|developer|developers|devs|playable|trofeos|trophies|logros|achievements|esports|mando|controller|demo|beta|preorder|reserva|reservar|collector's edition|edicion coleccionista|boss|jefe final|guia|guide|how to get|how to complete|how to start|locations|ubicaciones|como conseguir|como empezar|walkthrough|xsx|xbone|switch2|ps vr2|perifericos""".split("|"))

# franquicias y estudios: suman menos porque también tienen películas y series
JUEGOS_DEBIL = patron("""gta|grand theft auto|zelda|pokemon|mario|silksong|hollow knight|fortnite|minecraft|call of duty|final fantasy|elden ring|persona 6|bioshock|mass effect|halo|kotor|path of exile|armored core|duskbloods|destiny|spyro|sonic|metroid|kirby|witcher 4|the witcher 3|ace attorney|injustice 3|marvel rivals|resident evil requiem|resident evil veronica|clair obscur|exodus|rockstar|capcom|fromsoftware|bioware|ubisoft|bethesda|naughty dog|square enix|sega|atlus|konami|bandai namco|cd projekt|remedy|valve|blizzard|activision|crystal dynamics|netherrealm|insomniac|nintendo switch|remake|pc|knights of the old republic|tomb raider|god of war|warframe|starcraft|warcraft""".split("|"))

# --------------------------------------------------------------------------- otros temas
TEMAS = {
    "Cine y series": (
        patron("""pelicula|peliculas|movie|movies|cine|cines|taquilla|box office|serie de tv|series de tv|tv series|tv show|episodio|episodios|episode|episodes|netflix|hbo|hbo max|prime video|disney+|disney plus|paramount|paramount+|skyshowtime|apple tv|crunchyroll|tubi|peacock|hulu|rodaje|filming|anime|manga|documental|documentary|adaptacion animada|animated adaptation|live action|live-action|marvel studios|mcu|vengadores|avengers|actor|actriz|actress|reparto|cast|director de cine|showrunner|sitcom|trilogia|trilogy|oscar|oscars|globos de oro""".split("|")),
        patron("""serie|series|temporada|temporadas|season|adaptacion|adaptation|animada|animated|streaming|estreno|premiere|doomsday|star wars|dc|marvel|film|films|cinematic|reboot|director|thriller|television|televisión""".split("|")),
    ),
    "Música": (
        patron("""musica|music|cancion|canciones|song|songs|album|albums|disco|concierto de|rapero|rapper|cantante|singer|spotify|vinilo|vinyl|gira|tour de""".split("|")),
        patron("""banda|band|concierto|concert""".split("|")),
    ),
    "Libros y cómics": (
        patron("""libro|libros|book|books|novela|novelas|novel|novels|comic|comics|tebeo|far side|calvin and hobbes|tolkien|sanderson|cosmere""".split("|")),
        patron("""saga literaria|editorial""".split("|")),
    ),
    "Tecnología": (
        patron("""vpn|smartphone|smartphones|iphone|ipad|ram|ddr5|ddr4|procesador|chatgpt|gpt|openai|inteligencia artificial|ciberseguridad|cybersecurity|hackers|tesla|criptomoneda|bitcoin|televisor|smart tv|oled""".split("|")),
        patron("""gpu|cpu|ia|ai|hardware|software|windows|android|google|apple|portatil|laptop""".split("|")),
    ),
    "Otros": (
        patron("""lego|funko|figuras|figura|juguete|juguetes|toy|toys|happy meal|mcdonald's|mcdonalds|navidad|disneyland|audible|suscripcion|subscription""".split("|")),
        patron("""ofertas|oferta|deal|deals|merchandising|camiseta""".split("|")),
    ),
}

# categorías del propio medio (normalizadas) y rutas de URL
CAT_JUEGOS = {"juegos", "games", "gaming", "guides", "tips & guides", "noticias switch", "guias", "analisis de juegos",
              "pc", "ps5", "ps4", "xsx", "xbone", "switch", "switch2", "nintendo switch", "nintendo switch 2"}
CAT_OTROS = {
    "peliculas": "Cine y series", "hobbycine": "Cine y series", "what to watch": "Cine y series", "movies": "Cine y series",
    "tv": "Cine y series", "series": "Cine y series", "entertainment": "Cine y series", "cine": "Cine y series",
    "anime": "Cine y series", "television": "Cine y series", "books": "Libros y cómics", "comic strip": "Libros y cómics",
    "comics": "Libros y cómics", "music": "Música", "musica": "Música", "security": "Tecnología",
    "software": "Tecnología", "hardware": "Tecnología", "memory": "Tecnología", "tecnologia": "Tecnología",
}
RUTA_OTROS = {
    "tv-series": "Cine y series", "cine": "Cine y series", "series": "Cine y series", "peliculas": "Cine y series",
    "entertainment": "Cine y series", "movies": "Cine y series", "tv": "Cine y series", "anime": "Cine y series",
    "hobbycine": "Cine y series", "entretenimiento": "Cine y series", "musica": "Música", "music": "Música",
    "tecnologia": "Tecnología", "hardware": "Tecnología", "software": "Tecnología",
}
RUTA_JUEGOS = {"juegos", "videojuegos", "games", "game", "guias", "guides"}


def clasificar(titulo, categorias=(), enlace=""):
    """Devuelve ("videojuegos", None) u ("otros", tema)."""
    # se analiza el titular, las palabras de la URL y las etiquetas del medio
    ruta = urlparse(enlace).path.lower()
    slug = re.sub(r"[-_/]+", " ", ruta.rstrip("/").rsplit("/", 1)[-1])
    slug = re.sub(r"\.html?$|\d{5,}", " ", slug)
    t = normalizar(" | ".join([titulo, slug, " | ".join(categorias)]))
    juegos = 2 * len(JUEGOS_FUERTE.findall(t)) + len(JUEGOS_DEBIL.findall(t))
    otros = {tema: 2 * len(fuerte.findall(t)) + len(debil.findall(t)) for tema, (fuerte, debil) in TEMAS.items()}

    for c in categorias:
        c = normalizar(c).strip()
        if c in CAT_JUEGOS:
            juegos += 3
        elif c in CAT_OTROS:
            otros[CAT_OTROS[c]] += 3

    for parte in ruta.split("/")[:-1]:
        if parte in RUTA_JUEGOS:
            juegos += 3
        elif parte in RUTA_OTROS:
            otros[RUTA_OTROS[parte]] += 3

    tema, puntos = max(otros.items(), key=lambda x: x[1])
    if puntos > juegos:
        return "otros", tema
    return "videojuegos", None
