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
    if not href: return href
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
    if t.lower().startswith("serie "): # limpia "Serie Harry Potter" -> "Harry Potter"
        t = t[6:].strip()
    if " - Temporada" in t:
        t = t.split(" - Temporada")[0].strip()
    t = re.sub(r'\s*\(\d{4}\)\s*$', '', t)
    return t.strip()

def get_soup(url: str):
    # si te llega url relativa, la hacemos absoluta con cuevana por defecto
    if url.startswith("/"):
        url = PROVIDERS["cuevana"]["base"] + url
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def parse_card(el, base) -> dict | None:
    if el is None: return None
    cls = el.get("class", [])
    if "cloned" in cls or "swiper-slide-duplicate" in cls:
        return None
    a = el.select_one("a[href]")
    if not a: return None
    href = abs_url(a.get("href", ""), base)
    if not href or href == "#": return None
    if "/episodio/" in href:
        return None

    # TITULO - elimina badges <span>4K</span> <span>2024</span> que causan el "Bars4"
    title_el = el.select_one(".item-detail p, h3, h2, .Title, .entry-title, figcaption")
    if title_el:
        # clonamos para no borrar original y le quitamos spans
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, i, .Year, .Qlty"):
            bad.decompose()
        title = clean_title(clone.get_text(strip=True))
        if not title:
            title = clean_title(title_el.get_text(strip=True))
    else:
        title = clean_title(a.get_text(strip=True))
    
    if not title or len(title) < 2: return None

    img = el.select_one("img.poster, img")
    poster = None
    if img:
        poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
        poster = abs_url(poster, base) if poster else None

    type_ = "tvshow" if ("/serie" in href or "/series" in href) else "movie"
    return {"id": href, "title": title, "type": type_, "poster": poster, "banner": poster}

@app.get("/api/{provider}/home")
def home(provider: str):
    cfg = PROVIDERS.get(provider)
    if not cfg: return {"categories": []}
    try:
        soup = get_soup(cfg["base"] + "/")
    except Exception as e:
        return {"categories": [], "error": str(e)}
    
    categories = []
    seen_ids = set()
    for block in soup.select("section, div.module, div.Top, .home-section"):
        h = block.select_one("h2, h3, .widget-title, .Title")
        if not h: continue
        cat_name = h.get_text(strip=True)
        if not cat_name or "episodio" in cat_name.lower() or len(cat_name) > 35:
            continue
        items = []
        for el in block.select("article, .TPost, .poster, li.TPostMv, .item, .TPostMv"):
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
    path = cfg["movies"].format(page=page)
    soup = get_soup(cfg["base"] + path)
    items, seen = [], set()
    # .movie-item NO existe, usamos selectores reales de cuevana3b
    for el in soup.select("article, .TPostMv, .TPost, li, .item"):
        c = parse_card(el, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/tvshows")
def tvshows(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    path = cfg["tvshows"].format(page=page)
    soup = get_soup(cfg["base"] + path)
    items, seen = [], set()
    for el in soup.select("article, .TPostMv, .TPost, li, .item"):
        c = parse_card(el, cfg["base"])
        if c and c["type"] == "tvshow" and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    # fallback especial para cuevana
    if not items:
        for a in soup.select("a[href*='/serie/']"):
            href = abs_url(a.get("href"), cfg["base"])
            if href in seen: continue
            c = parse_card(a.find_parent("article") or a.find_parent("li") or a, cfg["base"])
            if c and c["id"] not in seen:
                seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/detail")
def detail(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    if not cfg: return {"id": url, "title": "Error", "type": "movie"}
    
    url = abs_url(url, cfg["base"])
    
    if "/episodio/" in url:
        s = get_soup(url)
        serie_a = s.select_one("a[href*='/serie/'], a[href*='/series/']")
        if serie_a:
            url = abs_url(serie_a.get("href"), cfg["base"])

    soup = get_soup(url)
    
    title_el = soup.select_one("h1, .sheader h1, .data h1, .Title")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, .Year, .Qlty"):
            bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else:
        title = "Sin titulo"
    
    poster_el = soup.select_one(".poster img, .sheader .poster img, .Image img, .TPostBg img")
    poster = None
    if poster_el:
        poster = poster_el.get("data-src") or poster_el.get("data-lazy-src") or poster_el.get("src")
        poster = abs_url(poster, cfg["base"]) if poster else None

    overview_el = soup.select_one(".wp-content p, .overview p, .Description p, [itemprop='description'], .Description")
    overview = overview_el.get_text(strip=True) if overview_el else ""

    is_tv = "/serie" in url or "/series" in url or soup.select_one(".se-c, #seasons, .episodios, .TPTblCn, .Seasons") is not None

    seasons = []
    if is_tv:
        blocks = soup.select(".se-c, div[id^='season'], .TPTblCn, .Seasons .Se-a")
        if not blocks:
            eps = soup.select("a[href*='/episodio/']")
            if eps:
                episodes=[]
                for idx, a in enumerate(eps, 1):
                    ep_href = abs_url(a.get("href"), cfg["base"])
                    ep_title = clean_title(a.get_text(strip=True)) or f"Episodio {idx}"
                    m = re.search(r'episodio-(\d+)', ep_href)
                    num = int(m.group(1)) if m else idx
                    episodes.append({"id": ep_href, "number": num, "title": ep_title, "poster": poster})
                episodes = list({e["id"]: e for e in episodes}.values())
                episodes.sort(key=lambda e: e["number"])
                seasons.append({"number": 1, "title": "Temporada 1", "episodes": episodes})
        else:
            for s_idx, block in enumerate(blocks, 1):
                num_el = block.select_one(".se-q, .title, span, .SeasName")
                txt = num_el.get_text(strip=True) if num_el else f"Temporada {s_idx}"
                m = re.search(r'(\d+)', txt)
                s_num = int(m.group(1)) if m else s_idx
                episodes=[]
                for ep_el in block.select("li, a[href*='/episodio/']"):
                    a = ep_el.select_one("a[href*='/episodio/']") or (ep_el if ep_el.name == "a" else None)
                    if not a: continue
                    ep_href = abs_url(a.get("href"), cfg["base"])
                    if "/episodio/" not in ep_href: continue
                    ep_title = clean_title(a.get_text(strip=True)) or f"Episodio {len(episodes)+1}"
                    m2 = re.search(r'[xX\- ](\d+)$', ep_href)
                    ep_num = int(m2.group(1)) if m2 else len(episodes)+1
                    episodes.append({"id": ep_href, "number": ep_num, "title": ep_title, "poster": poster})
                episodes = list({e["id"]: e for e in episodes}.values())
                episodes.sort(key=lambda e: e["number"])
                if episodes:
                    seasons.append({"number": s_num, "title": f"Temporada {s_num}", "episodes": episodes})
        type_ = "tvshow"
    else:
        type_ = "movie"

    return {"id": url, "title": title, "type": type_, "poster": poster, "banner": poster, "overview": overview, "seasons": seasons if is_tv else None}

@app.get("/api/{provider}/servers")
def servers(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    servers = []
    
    # 1. DooPlay AJAX (cuevana viejo)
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
                    src = html.unescape(m.group(1).replace("\\/", "/"))
                    servers.append({"id": f"{post}-{nume}", "name": name, "src": src})
                    continue
            except: pass
    
    # 2. Cuevana3b - TPlayerNv
    for li in soup.select(".TPlayerNv li, li[data-tplayernv], .TPlayer li"):
        src = li.get("data-tplayernv") or li.get("data-src") or li.get("data-url")
        # a veces el src esta en data-lity o en onclick
        if not src:
            iframe = li.select_one("iframe")
            if iframe: src = iframe.get("src") or iframe.get("data-src")
        name = li.get_text(strip=True).lower() or "player"
        if src:
            src = abs_url(src, cfg["base"])
            if "youtube" not in src:
                servers.append({"id": name, "name": name, "src": src})

    # 3. Iframes directos (cinehax unlimplay y cuevana3b)
    for iframe in soup.select("iframe, .TPlayer iframe, .player iframe, .rptss iframe"):
        src = iframe.get("src") or iframe.get("data-src") or iframe.get("data-lazy-src")
        if not src: continue
        src = abs_url(src, cfg["base"])
        if "youtube" in src or "facebook" in src: continue
        name = "unlimplay" if "unlimplay" in src else "player"
        servers.append({"id": name, "name": name, "src": src})

    uniq = {}
    for s in servers:
        if s["src"] not in uniq:
            uniq[s["src"]] = s
    return list(uniq.values())

@app.get("/api/{provider}/search")
def search(provider: str, q: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(f"{cfg['base']}/?s={q}")
    items, seen = [], set()
    for el in soup.select("article, .TPost, .TPostMv, .result-item"):
        c = parse_card(el, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/genre")
def genre(provider: str, id: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(f"{cfg['base']}/genero/{id}/page/{page}/")
    items, seen = [], set()
    for el in soup.select("article, .TPost"):
        c = parse_card(el, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
