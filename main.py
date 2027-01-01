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

def abs_url(href: str, base: str) -> str:
    if not href: return ""
    href = href.strip()
    if href.startswith("http"): return href
    if href.startswith("//"): return "https:" + href
    if href.startswith("/"): return base.rstrip("/") + href
    return base.rstrip("/") + "/" + href

def clean_title(t: str) -> str:
    if not t: return ""
    t = html.unescape(t).strip()
    if t.lower().startswith("ver "):
        t = t[4:].strip()
    if t.lower().startswith("serie "):
        t = t[6:].strip()
    if " - Temporada" in t:
        t = t.split(" - Temporada")[0].strip()
    t = re.sub(r'\s*\(\d{4}\)\s*$', '', t)
    return t.strip()

def is_valid_content(href: str) -> bool:
    # SOLO deja pasar /pelicula/slug o /serie/slug - BLOQUEA /series, /peliculas, ?orden=, ?page=, /favoritos
    if not href: return False
    # debe contener /pelicula/XXXX o /serie/XXXX con slug
    return bool(re.search(r'/(pelicula|serie)/[a-z0-9\-_]+', href, re.I))

def get_soup(url: str):
    if url.startswith("/"):
        url = PROVIDERS["cuevana"]["base"] + url
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def parse_card(el, base) -> dict | None:
    if el is None: return None
    if "cloned" in el.get("class", []) or "swiper-slide-duplicate" in el.get("class", []):
        return None
    
    a = el.select_one("a[href]")
    if not a: 
        # si el mismo elemento es el <a>
        if el.name == "a" and el.get("href"):
            a = el
        else:
            return None
            
    href = abs_url(a.get("href", ""), base)
    if not is_valid_content(href): # <--- FILTRO CLAVE ANTI-MENU
        return None

    # Titulo - quita badges <span>4K</span> que causaban el "Bars4"
    title_el = el.select_one(".item-detail p, h3, h2, .Title, .entry-title")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, i, .Year, .Qlty"):
            bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else:
        title = clean_title(a.get_text(strip=True))
    
    if not title or len(title) < 2 or title.lower() in ["series","peliculas","destacadas","siguiente","anterior"]:
        return None

    img = el.select_one("img.poster, img")
    poster = None
    if img:
        poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src") or img.get("data-srcset", "").split(" ")[0]
        poster = abs_url(poster, base) if poster else None

    type_ = "tvshow" if "/serie" in href else "movie"
    return {"id": href, "title": title, "type": type_, "poster": poster, "banner": poster}

@app.get("/api/{provider}/home")
def home(provider: str):
    cfg = PROVIDERS.get(provider)
    if not cfg: return {"categories": []}
    soup = get_soup(cfg["base"] + "/")
    categories = []
    seen_ids = set()
    for block in soup.select("section, div.module, div.Top, .home-section, main"):
        h = block.select_one("h2, h3, .widget-title, .Title")
        if not h: continue
        cat_name = h.get_text(strip=True)
        if not cat_name or "episodio" in cat_name.lower() or len(cat_name) > 35: continue
        items = []
        for el in block.select("article, .TPostMv, .TPost, .item, a[href*='/pelicula/'], a[href*='/serie/']"):
            card = parse_card(el, cfg["base"])
            if card and card["id"] not in seen_ids:
                seen_ids.add(card["id"])
                items.append(card)
        items = list({x["id"]: x for x in items}.values())
        if len(items) >= 3:
            categories.append({"name": cat_name, "list": items})
    return {"categories": categories}

@app.get("/api/{provider}/movies")
def movies(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    url = cfg["base"] + cfg["movies"].format(page=page)
    soup = get_soup(url)
    items, seen = [], set()
    # SOLO busca links que sean peliculas
    for a in soup.select("a[href*='/pelicula/']"):
        parent = a.find_parent("article") or a.find_parent("div") or a
        c = parse_card(parent, cfg["base"])
        if not c: c = parse_card(a, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/tvshows")
def tvshows(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    url = cfg["base"] + cfg["tvshows"].format(page=page)
    soup = get_soup(url)
    items, seen = [], set()
    for a in soup.select("a[href*='/serie/']"):
        parent = a.find_parent("article") or a.find_parent("div") or a
        c = parse_card(parent, cfg["base"])
        if not c: c = parse_card(a, cfg["base"])
        if c and c["type"] == "tvshow" and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/detail")
def detail(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    if "/episodio/" in url:
        s = get_soup(url)
        serie_a = s.select_one("a[href*='/serie/']")
        if serie_a: url = abs_url(serie_a.get("href"), cfg["base"])
    
    soup = get_soup(url)
    title_el = soup.select_one("h1, .sheader h1, .data h1")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, .Year"): bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else: title = "Sin titulo"
    
    poster_el = soup.select_one(".poster img, .sheader img, .Image img")
    poster = abs_url(poster_el.get("data-src") or poster_el.get("src"), cfg["base"]) if poster_el else None
    overview_el = soup.select_one(".wp-content p, .Description p, [itemprop='description']")
    overview = overview_el.get_text(strip=True) if overview_el else ""
    is_tv = "/serie" in url or soup.select_one(".se-c, #seasons, .episodios, .Seasons") is not None
    
    seasons = []
    if is_tv:
        # Intento 1: estructura vieja .se-c
        blocks = soup.select(".se-c, .TPTblCn, .Seasons .Se-a, div[id^='season']")
        if blocks:
            for s_idx, block in enumerate(blocks, 1):
                m = re.search(r'(\d+)', block.select_one(".se-q, .SeasName, span").get_text(strip=True) if block.select_one(".se-q, .SeasName, span") else "")
                s_num = int(m.group(1)) if m else s_idx
                episodes=[]
                for a in block.select("a[href*='/episodio/'], a[href*='/serie/']"):
                    href = abs_url(a.get("href"), cfg["base"])
                    if not is_valid_content(href) and "/episodio/" not in href: continue
                    if href == url: continue
                    # si es link de episodio
                    if "/episodio/" in href or re.search(r'/\d+x\d+', href):
                        ep_title = clean_title(a.get_text(strip=True)) or f"Episodio {len(episodes)+1}"
                        episodes.append({"id": href, "number": len(episodes)+1, "title": ep_title, "poster": poster})
                if episodes:
                    seasons.append({"number": s_num, "title": f"Temporada {s_num}", "episodes": episodes})
        
        # Intento 2: si sigue vacio, busca TODOS los links de episodios en la pagina
        if not seasons:
            all_eps = []
            for a in soup.select("a[href]"):
                href = abs_url(a.get("href"), cfg["base"])
                # cuevana3b usa /episodio/... o a veces /serie/harry-potter/episodio-1
                if "/episodio/" in href or "/capitulo/" in href:
                    if href not in [e["id"] for e in all_eps]:
                        all_eps.append({"id": href, "number": len(all_eps)+1, "title": clean_title(a.get_text(strip=True)) or f"Episodio {len(all_eps)+1}", "poster": poster})
            # tambien busca en scripts por si esta en JSON
            if not all_eps:
                html_str = str(soup)
                for m in re.finditer(r'https://cuevana3b\.pro/episodio/[^"\']+', html_str):
                    href = m.group(0)
                    if href not in [e["id"] for e in all_eps]:
                        all_eps.append({"id": href, "number": len(all_eps)+1, "title": f"Episodio {len(all_eps)+1}", "poster": poster})
            if all_eps:
                # agrupa en temporada 1 si no hay separacion
                seasons.append({"number": 1, "title": "Temporada 1", "episodes": all_eps})
        type_ = "tvshow"
    else: type_ = "movie"
    return {"id": url, "title": title, "type": type_, "poster": poster, "banner": poster, "overview": overview, "seasons": seasons if is_tv else None}

@app.get("/api/{provider}/servers")
def servers(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    servers = []
    for li in soup.select("#playeroptionsul li, li[data-post]"):
        post, nume = li.get("data-post"), li.get("data-nume")
        name = li.get_text(strip=True).lower() or "servidor"
        if post and nume:
            try:
                r = requests.post(cfg["base"] + "/wp-admin/admin-ajax.php", data={"action": "doo_player_ajax", "post": post, "nume": nume, "type": "movie"}, headers=HEADERS, timeout=10)
                m = re.search(r'"embed_url"\s*:\s*"([^"]+)"', r.text)
                if m: servers.append({"id": f"{post}-{nume}", "name": name, "src": html.unescape(m.group(1).replace("\\/", "/"))})
            except: pass
    for li in soup.select(".TPlayerNv li, li[data-tplayernv]"):
        src = li.get("data-tplayernv") or li.get("data-src")
        if src: servers.append({"id": li.get_text(strip=True).lower(), "name": li.get_text(strip=True).lower(), "src": abs_url(src, cfg["base"])})
    for iframe in soup.select("iframe"):
        src = iframe.get("src") or iframe.get("data-src")
        if not src or "youtube" in src: continue
        src = abs_url(src, cfg["base"])
        name = "unlimplay" if "unlimplay" in src else "player"
        servers.append({"id": name, "name": name, "src": src})
    return list({s["src"]: s for s in servers}.values())

@app.get("/api/{provider}/search")
def search(provider: str, q: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(f"{cfg['base']}/?s={q}")
    items, seen = [], set()
    for el in soup.select("a[href*='/pelicula/'], a[href*='/serie/']"):
        c = parse_card(el, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/genre")
def genre(provider: str, id: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(f"{cfg['base']}/genero/{id}/page/{page}/")
    items, seen = [], set()
    for a in soup.select("a[href*='/pelicula/'], a[href*='/serie/']"):
        c = parse_card(a, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
