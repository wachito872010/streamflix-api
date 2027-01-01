from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
import requests
from bs4 import BeautifulSoup
import re
import html

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept-Language": "es-ES,es;q=0.9",
    "Referer": "https://www.google.com/"
}

PROVIDERS = {
   "cuevana": {
    "base": "https://cuevana3b.pro",
    "movies": "/peliculas?page={page}",
    "tvshows": "/series?page={page}",
},
    "cinehax": {
        "base": "https://cinehax.com",
        "movies": "/peliculas/page/{page}/",
        "tvshows": "/series/page/{page}/",
    }
}

def clean_title(t: str) -> str:
    if not t: return ""
    t = html.unescape(t).strip()
    # Limpia "Ver " del principio que mete CineHax/Cuevana
    if t.lower().startswith("ver "):
        t = t[4:].strip()
    # Si es titulo de episodio "Beast Games - Temporada 3 - Episodio 7 (2024)" -> solo "Beast Games"
    if " - Temporada" in t:
        t = t.split(" - Temporada")[0].strip()
    t = re.sub(r'\s*\(\d{4}\)\s*$', '', t) # quita (2024) al final
    return t.strip()

def get_soup(url: str):
    try:
        r = requests.get(url, headers=HEADERS, timeout=25)
        r.raise_for_status()
        return BeautifulSoup(r.text, "html.parser")
    except requests.exceptions.RequestException as e:
        print(f"ERROR AL CONECTAR CON {url}: {e}")
        raise

def parse_card(el) -> dict | None:
    if el is None: return None
    # FILTRO CLAVE PARA DUPLICADOS
    cls = el.get("class", [])
    if "cloned" in cls or "swiper-slide-duplicate" in cls:
        return None

    a = el.select_one("a[href]")
    if not a: return None
    href = a.get("href", "").strip()
    if not href or href == "#": return None
    # Si es episodio, lo ignoramos en el home - debe ser serie
    if "/episodio/" in href:
        return None

    # Titulo
    title_el = el.select_one(
    ".item-detail p, h3, h2, .title, .entry-title, figcaption")
    title = clean_title(title_el.get_text(strip=True) if title_el else a.get_text(strip=True))
    if not title or len(title) < 2: return None

    # Poster - soporta data-src, src, data-lazy-src
    img = el.select_one("img.poster, img")
    poster = None
    if img:
        poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
        if poster and poster.startswith("//"): poster = "https:" + poster
        if poster and poster.startswith("/"): 
            # poster relativo
            pass

    # Tipo por URL
    type_ = "tvshow" if ("/serie" in href or "/series" in href) else "movie"
    return {"id": href, "title": title, "type": type_, "poster": poster, "banner": poster}
@app.get("/api/{provider}/home")
def home(provider: str):
    cfg = PROVIDERS.get(provider)
    if not cfg:
        return {"categories": []}
    try:
        soup = get_soup(cfg["base"] + "/")
    except Exception as e:
        print(f"ERROR HOME {provider}: {e}")
        return {"categories": [], "error": str(e)}
    categories = []
    seen_ids = set()
    # Cuevana y CineHax usan .module, section, .Top
    for block in soup.select("section, div.module, div.Top, .home-section"):
        h = block.select_one("h2, h3, .widget-title, .Title")
        if not h: continue
        cat_name = h.get_text(strip=True)
        if not cat_name: continue
        if "episodio" in cat_name.lower(): # FILTRO: NO MOSTRAR "Ultimos Episodios" en home
            continue
        if len(cat_name) > 35: continue
        items = []
        for el in block.select("article, .TPost, .poster, li.TPostMv, .item"):
            card = parse_card(el)
            if card and card["id"] not in seen_ids:
                seen_ids.add(card["id"])
                items.append(card)        
        # Deduplica por id dentro de la categoria
        items = list({x["id"]: x for x in items}.values())
        if len(items) >= 3: # solo categorias con contenido
            categories.append({"name": cat_name, "list": items})
    return {"categories": categories}
def fetch_catalog(provider: str, type_: str):
    cfg = PROVIDERS[provider]
    return cfg["movies"] if type_ == "movies" else cfg["tvshows"]
@app.get("/api/{provider}/movies")
def movies(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    path = fetch_catalog(provider, "movies").format(page=page)
    soup = get_soup(cfg["base"] + path)
    items = []
    seen=set()
    for el in soup.select(".movie-item"):
        c = parse_card(el)
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
@app.get("/api/{provider}/tvshows")
def tvshows(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg:
        return []

    path = fetch_catalog(provider, "tvshows").format(page=page)
    soup = get_soup(cfg["base"] + path)

    items = []
    seen = set()

    if provider == "cuevana":
        for a in soup.select("a[href*='/serie/']"):
            href = a.get("href", "").strip()

            if not href or href in seen:
                continue

            title_el = a.select_one(".item-detail p")
            img = a.select_one("img.poster")

            title = clean_title(
                title_el.get_text(strip=True) if title_el else ""
            )

            if not title or not img:
                continue

            poster = (
                img.get("data-src")
                or img.get("data-lazy-src")
                or img.get("src")
            )

            if poster and poster.startswith("//"):
                poster = "https:" + poster
            elif poster and poster.startswith("/"):
                poster = cfg["base"] + poster

            seen.add(href)

            items.append({
                "id": href,
                "title": title,
                "type": "tvshow",
                "poster": poster,
                "banner": poster
            })

        return items

    for el in soup.select("article, .TPost, .poster, li"):
        c = parse_card(el)
        if c and c["type"] == "tvshow" and c["id"] not in seen:
            seen.add(c["id"])
            items.append(c)

    return items
@app.get("/api/{provider}/detail")
def detail(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    # Si es URL de episodio, redirigir a la serie madre
    if "/episodio/" in url:
        s = get_soup(url)
        # Cuevana tiene <a href=".../serie/..."> ir a serie
        serie_a = s.select_one("a[href*='/serie/'], a[href*='/series/']")
        if serie_a:
            url = serie_a.get("href")
    soup = get_soup(url)
    # Titulo
    title_el = soup.select_one("h1, .sheader h1, .data h1, .Title")
    title = clean_title(title_el.get_text(strip=True) if title_el else "Sin titulo")    
    poster_el = soup.select_one(".poster img, .sheader .poster img, .Image img")
    poster = poster_el.get("data-src") or poster_el.get("src") if poster_el else None
    if poster and poster.startswith("//"): poster = "https:" + poster
    overview_el = soup.select_one(".wp-content p, .overview p, .Description p, [itemprop='description']")
    overview = overview_el.get_text(strip=True) if overview_el else ""
    is_tv = "/serie" in url or "/series" in url or soup.select_one(".se-c, #seasons, .episodios") is not None
    seasons = []
    if is_tv:
        # CUEVANA: .se-c > .se-q (numero) y .se-a li
        blocks = soup.select(".se-c, div[id^='season'], .aa-drp")
        if not blocks: # fallback: buscar todos los links de episodios y agrupar
            blocks = []
            eps = soup.select("a[href*='/episodio/']")
            # crear temporada unica si no hay estructura
            if eps:
                episodes=[]
                              for idx, a in enumerate(eps[:30], 1):
                    ep_href = a.get("href")
                    ep_title = clean_title(a.get_text(strip=True)) or f"Episodio {idx}"

                    m = re.search(r'episodio-(\d+)', ep_href)
                    num = int(m.group(1)) if m else idx

                    episodes.append({
                        "id": ep_href,
                        "number": num,
                        "title": ep_title,
                        "poster": poster
                    })

                episodes = list({
                    e["id"]: e for e in episodes
                }.values())

                episodes.sort(key=lambda e: e["number"])

                seasons.append({
                    "number": 1,
                    "title": "Temporada 1",
                    "episodes": episodes
                })
        else:
            for s_idx, block in enumerate(blocks, 1):
                # numero de temporada
                num_el = block.select_one(".se-q, .title, span")
                txt = num_el.get_text(strip=True) if num_el else f"Temporada {s_idx}"
                m = re.search(r'(\d+)', txt)
                s_num = int(m.group(1)) if m else s_idx
                episodes=[]
                for ep_el in block.select("li, a[href*='/episodio/']"):
                    a = ep_el.select_one("a[href*='/episodio/']") or ep_el if ep_el.name == "a" else None
                    if not a: continue
                    ep_href = a.get("href")
                    if not ep_href or "/episodio/" not in ep_href: continue
                    # Titulo del episodio
                    ep_title_el = ep_el.select_one(".episodiotitle, .title, img[alt]")
                    ep_title = ep_title_el.get_text(strip=True) if ep_title_el and ep_title_el.get_text(strip=True) else a.get_text(strip=True)
                    ep_title = clean_title(ep_title) or f"Episodio {len(episodes)+1}"
                    # filtra titulos basura
                    if ep_title.lower().startswith("ver "): ep_title = clean_title(ep_title)
                    m2 = re.search(r'[xX\- ](\d+)$', ep_href)
                    ep_num = int(m2.group(1)) if m2 else len(episodes)+1
                    episodes.append({"id": ep_href, "number": ep_num, "title": ep_title, "poster": poster})                
                # Deduplica episodios y los ordena por número
                episodes = list({
                    e["id"]: e for e in episodes
                }.values())

                episodes.sort(key=lambda e: e["number"])
                if episodes:
                    seasons.append({"number": s_num, "title": f"Temporada {s_num}", "episodes": episodes})
        type_ = "tvshow"
    else:
        type_ = "movie"
    return {
        "id": url, "title": title, "type": type_, 
        "poster": poster, "banner": poster, "overview": overview,
        "seasons": seasons if is_tv else None
    }
@app.get("/api/{provider}/servers")
def servers(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(url)
    servers = []
    if provider == "cuevana":
        # DooPlay: data-post / data-nume
        for li in soup.select("#playeroptionsul li, li[data-post]"):
            post = li.get("data-post")
            nume = li.get("data-nume")
            tipe = li.get("data-type") or "movie"
            name = li.get_text(strip=True).lower() or "servidor"
            if post and nume:
                try:
                    r = requests.post(cfg["base"] + "/wp-admin/admin-ajax.php",
                        data={"action": "doo_player_ajax", "post": post, "nume": nume, "type": tipe},
                        headers=HEADERS, timeout=10)
                    m = re.search(r'"embed_url"\s*:\s*"([^"]+)"', r.text)
                    if m:
                        src = m.group(1).replace("\\/", "/")
                        src = html.unescape(src)
                        servers.append({"id": f"{post}-{nume}", "name": name, "src": src})
                        continue
                    m2 = re.search(r'src="([^"]+)"', r.text)
                    if m2:
                        servers.append({"id": f"{post}-{nume}", "name": name, "src": html.unescape(m2.group(1))})
                except: pass
            # fallback iframe directo
            iframe = li.select_one("iframe")
            if iframe and iframe.get("src"):
                servers.append({"id": name, "name": name, "src": iframe.get("src")})
    # CINEHAX y fallback generico para ambos
    # Busca todos los iframes y opciones con data-server
    for iframe in soup.select("iframe"):
        src = iframe.get("src") or iframe.get("data-src")
        if not src: continue
        if src.startswith("//"): src = "https:" + src
        if "youtube" in src or "facebook" in src: continue
        name = "unlimplay" if "unlimplay" in src else iframe.get("title") or "player"
        servers.append({"id": name.lower(), "name": name.lower(), "src": src})
    for li in soup.select("[data-server], .OptionsLangDisp li, .player-option"):
        src = li.get("data-src") or li.get("data-link") or li.get("data-url")
        name = (li.get("data-server") or li.get_text(strip=True) or "servidor").lower()
        if src:
            if src.startswith("//"): src = "https:" + src
            servers.append({"id": name, "name": name, "src": src})
    # Deduplica por src y asegura que unlimplay no se filtre
    uniq = {}
    for s in servers:
        if s["src"] not in uniq:
            uniq[s["src"]] = s
    return list(uniq.values())
@app.get("/api/{provider}/search")
def search(provider: str, q: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(f"{cfg['base']}/?s={q}")
    items=[]
    seen=set()
    for el in soup.select("article, .TPost, .result-item"):
        c = parse_card(el)
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
@app.get("/api/{provider}/genre")
def genre(provider: str, id: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    # genero/accion/page/1/ con slash final
    soup = get_soup(f"{cfg['base']}/genero/{id}/page/{page}/")
    items=[]
    seen=set()
    for el in soup.select("article, .TPost"):
        c = parse_card(el)
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
