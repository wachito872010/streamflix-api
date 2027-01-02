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
    if t.lower().startswith("ver "): t = t[4:].strip()
    if t.lower().startswith("serie "): t = t[6:].strip()
    if " - Temporada" in t: t = t.split(" - Temporada")[0].strip()
    t = re.sub(r'\s*\(\d{4}\)\s*$', '', t)
    return t.strip()

def is_valid_content(href: str) -> bool:
    # SOLO deja pasar /pelicula/un-slug o /serie/un-slug
    # BLOQUEA /series, /peliculas, /series?orden=, /peliculas?page=2, /favoritos
    if not href: return False
    if "temporada-" in href and href.count("/") > 5: # es pagina de temporada, no contenido principal
        return False
    if re.search(r'/(pelicula|serie)/[a-z0-9\-_]+', href, re.I):
        if href.rstrip("/").endswith("/series"): return False
        if href.rstrip("/").endswith("/peliculas"): return False
        if "?orden=" in href or "/favoritos" in href: return False
        if href.count("/serie/") > 1 or href.count("/pelicula/") > 1: return False
        return True
    return False

def get_soup(url: str):
    if url.startswith("/"):
        url = PROVIDERS["cuevana"]["base"] + url
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def parse_card(el, base) -> dict | None:
    if el is None: return None
    if "cloned" in el.get("class", []): return None
    a = el.select_one("a[href]")
    if not a and el.name == "a": a = el
    if not a: return None
    href = abs_url(a.get("href", ""), base)
    if not is_valid_content(href): return None # <-- FILTRO ANTI-MENU

    title_el = el.select_one(".item-detail p, h3, h2, .Title")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, .Year, .Qlty"): bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else:
        title = clean_title(a.get_text(strip=True))
    if not title or len(title) < 2 or title.lower() in ["series","peliculas","destacadas","siguiente","anterior"]: return None

    img = el.select_one("img.poster, img")
    poster = None
    if img:
        poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src") or img.get("data-srcset","").split(" ")[0]
        poster = abs_url(poster, base) if poster else None
    type_ = "tvshow" if "/serie" in href else "movie"
    return {"id": href, "title": title, "type": type_, "poster": poster, "banner": poster}

@app.get("/api/{provider}/home")
def home(provider: str):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(cfg["base"] + "/")
    categories = []
    seen=set()
    # cuevana3b usa h2.subtitle + ul.objects-lists
    for h in soup.select("h2.subtitle, h2.widget-title, h2.Title"):
        cat_name = h.get_text(strip=True)
        if not cat_name or "episodio" in cat_name.lower() or len(cat_name)>35: continue
        # busca el ul siguiente
        ul = h.find_next("ul", class_="objects-lists")
        if not ul: continue
        items=[]
        for el in ul.select("li.objects-item, li, a"):
            c = parse_card(el, cfg["base"])
            if c and c["id"] not in seen:
                seen.add(c["id"]); items.append(c)
        if len(items) >= 3:
            categories.append({"name": cat_name, "list": items})
    return {"categories": categories}

@app.get("/api/{provider}/movies")
def movies(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(cfg["base"] + cfg["movies"].format(page=page))
    items, seen=[], set()
    for a in soup.select("ul.objects-lists a[href*='/pelicula/']"):
        c = parse_card(a.find_parent("li") or a, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/tvshows")
def tvshows(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    soup = get_soup(cfg["base"] + cfg["tvshows"].format(page=page))
    items, seen=[], set()
    for a in soup.select("ul.objects-lists a[href*='/serie/']"):
        # evita agarrar /temporada-1
        href = abs_url(a.get("href"), cfg["base"])
        if "temporada-" in href: continue
        c = parse_card(a.find_parent("li") or a, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/detail")
def detail(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    
    title_el = soup.select_one("h1, .sheader h1, .data h1")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, .Year"): bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else: title = "Sin titulo"

    poster_el = soup.select_one(".poster img, .sheader img, .Image img, img[alt*='poster']")
    poster = abs_url(poster_el.get("data-src") or poster_el.get("src"), cfg["base"]) if poster_el else None
    if poster and poster.startswith("//"): poster="https:"+poster

    # Resumen general para cuevana3b
    overview = ""
    for sec in soup.select("div.section"):
        if "Resumen" in sec.get_text():
            p = sec.select_one("p")
            if p: overview = p.get_text(strip=True)
            break
    if not overview:
        o = soup.select_one("[itemprop='description'], .Description p")
        if o: overview=o.get_text(strip=True)

    is_tv = "/serie" in url or soup.select_one("a[href*='/temporada-']") is not None
    seasons=[]
    if is_tv:
        # NUEVA LOGICA PARA CUEVANA3B - busca links a temporadas
        temp_links = soup.select("a[href*='/temporada-']")
        uniq = {}
        for a in temp_links: uniq[abs_url(a.get("href"), cfg["base"])] = a
        for t_href, a in uniq.items():
            m = re.search(r'temporada[-/](\d+)', t_href, re.I)
            s_num = int(m.group(1)) if m else len(seasons)+1
            # Intenta sacar poster de temporada
            img = a.select_one("img")
            s_poster = abs_url(img.get("src"), cfg["base"]) if img else poster
            episodes=[]
            # Hay que entrar a la pagina de la temporada para sacar episodios
            try:
                s_soup = get_soup(t_href)
                for ep_a in s_soup.select("a[href*='/episodio'], a[href*='/capitulo']"):
                    ep_href = abs_url(ep_a.get("href"), cfg["base"])
                    if ep_href == t_href: continue
                    ep_title = clean_title(ep_a.get_text(strip=True)) or f"Episodio {len(episodes)+1}"
                    m2 = re.search(r'episodio[-/](\d+)', ep_href, re.I)
                    ep_num = int(m2.group(1)) if m2 else len(episodes)+1
                    img_e = ep_a.select_one("img")
                    ep_post = abs_url(img_e.get("src"), cfg["base"]) if img_e else s_poster
                    episodes.append({"id": ep_href, "number": ep_num, "title": ep_title, "poster": ep_post})
                episodes = sorted(list({e["id"]:e for e in episodes}.values()), key=lambda x: x["number"])
            except: pass
            seasons.append({"number": s_num, "title": f"Temporada {s_num}", "episodes": episodes})
        
        # Fallback si no hay temporadas pero hay episodios directos
        if not seasons:
            eps=[]
            for a in soup.select("a[href*='/episodio']"):
                href=abs_url(a.get("href"), cfg["base"])
                eps.append({"id":href, "number":len(eps)+1, "title":clean_title(a.get_text(strip=True)), "poster":poster})
            if eps: seasons=[{"number":1,"title":"Temporada 1","episodes":eps}]
        type_="tvshow"
    else: type_="movie"
    return {"id": url, "title": title, "type": type_, "poster": poster, "banner": poster, "overview": overview, "seasons": seasons if is_tv else None}

@app.get("/api/{provider}/servers")
def servers(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    servers=[]
    # ... (deja tu codigo de servers igual, ya funciona)
    for li in soup.select("#playeroptionsul li, li[data-post]"):
        post,nume=li.get("data-post"), li.get("data-nume")
        name=li.get_text(strip=True).lower() or "servidor"
        if post and nume:
            try:
                r=requests.post(cfg["base"]+"/wp-admin/admin-ajax.php", data={"action":"doo_player_ajax","post":post,"nume":nume,"type":"movie"}, headers=HEADERS, timeout=10)
                m=re.search(r'"embed_url"\s*:\s*"([^"]+)"', r.text)
                if m: servers.append({"id":f"{post}-{nume}","name":name,"src":html.unescape(m.group(1).replace("\\/","/"))})
            except: pass
    for iframe in soup.select("iframe"):
        src=iframe.get("src") or iframe.get("data-src")
        if not src or "youtube" in src: continue
        src=abs_url(src, cfg["base"])
        name="unlimplay" if "unlimplay" in src else "player"
        servers.append({"id":name,"name":name,"src":src})
    return list({s["src"]:s for s in servers}.values())

@app.get("/api/{provider}/search")
def search(provider: str, q: str, page: int = 1):
    cfg=PROVIDERS.get(provider)
    soup=get_soup(f"{cfg['base']}/?s={q}")
    items,seen=[],set()
    for a in soup.select("a[href*='/pelicula/'], a[href*='/serie/']"):
        c=parse_card(a, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
@app.get("/api/{provider}/genre")
def genre(provider: str, id: str, page: int = 1):
    cfg=PROVIDERS.get(provider)
    soup=get_soup(f"{cfg['base']}/genero/{id}/page/{page}/")
    items,seen=[],set()
    for a in soup.select("a[href*='/pelicula/'], a[href*='/serie/']"):
        c=parse_card(a, cfg["base"])
        if c and c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items
