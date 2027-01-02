from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
import requests
from bs4 import BeautifulSoup
import re
import html

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36", "Accept-Language": "es-ES,es;q=0.9"}

PROVIDERS = {
   "cuevana": {"base": "https://cuevana3b.pro", "movies": "/peliculas?page={page}", "tvshows": "/series?page={page}"},
   "cinehax": {"base": "https://cinehax.com", "movies": "/peliculas/page/{page}/", "tvshows": "/series/page/{page}/"},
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
    if not href: return False
    if "temporada-" in href.lower(): return False # no son pelis, son temporadas
    m = re.search(r'/(pelicula|serie)/([^/?#]+)', href, re.I)
    if not m: return False
    slug = m.group(2).strip()
    if len(slug) < 2: return False
    if slug.lower() in ["page","genero"]: return False
    return True

def get_soup(url: str):
    if url.startswith("/"): url = PROVIDERS["cuevana"]["base"] + url
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def parse_card(el, base):
    if el is None: return None
    if "cloned" in el.get("class", []): return None
    a = el.select_one("a[href]")
    if not a and el.name == "a": a = el
    if not a: return None
    href = abs_url(a.get("href",""), base)
    if not is_valid_content(href): return None

    title_el = el.select_one(".item-detail p, h3, h2, .Title, .entry-title, figcaption")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, .Year, .Qlty"): bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else:
        title = clean_title(a.get_text(strip=True))
    if not title or len(title)<2 or title.lower() in ["series","peliculas","destacadas","siguiente","anterior"]: return None

    img = el.select_one("img.poster, img")
    poster = None
    if img:
        poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
        if poster: poster = abs_url(poster, base)
    type_ = "tvshow" if "/serie" in href else "movie"
    return {"id": href, "title": title, "type": type_, "poster": poster, "banner": poster}

def collect_from_anchors(soup, base, keyword):
    items=[]; seen=set()
    for a in soup.select(f"a[href*='{keyword}']"):
        href = abs_url(a.get("href"), base)
        if not is_valid_content(href): continue
        if "temporada-" in href: continue
        parent = a.find_parent("li") or a.find_parent("article") or a.find_parent("div") or a
        c = parse_card(parent, base)
        if not c: c = parse_card(a, base)
        if not c: continue
        if not c.get("poster"): continue # FILTRO ANTI-MENU: menu no tiene poster
        if c["id"] not in seen:
            seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/home")
def home(provider: str):
    cfg = PROVIDERS.get(provider)
    if not cfg: return {"categories": []}
    try: soup = get_soup(cfg["base"] + "/")
    except Exception as e: return {"categories": [], "error": str(e)}
    categories=[]; seen_global=set()

    # ESTRATEGIA A: la que ya te funcionaba
    for block in soup.select("section, div.module, div.Top, .home-section"):
        h = block.select_one("h2, h3, .widget-title, .Title, .subtitle")
        if not h: continue
        cat_name = re.sub(r'Ver\s+mas.*','',h.get_text(strip=True),flags=re.I).strip()
        if not cat_name or len(cat_name)<3 or len(cat_name)>35: continue
        if "episodio" in cat_name.lower(): continue
        items=[]
        for el in block.select("article, .TPostMv, .TPost, .poster, li.TPostMv, .item, .movie-item, li.objects-item"):
            if el.find_parent(["nav","header","footer"]): continue
            card = parse_card(el, cfg["base"])
            if card and card.get("poster") and card["id"] not in seen_global:
                seen_global.add(card["id"]); items.append(card)
        if len(items)>=3:
            categories.append({"name": cat_name, "list": items})

    # ESTRATEGIA B: fallback si A falla - agrupa todo
    if not categories:
        all_c = collect_from_anchors(soup, cfg["base"], "/pelicula/") + collect_from_anchors(soup, cfg["base"], "/serie/")
        mov = [x for x in all_c if x["type"]=="movie"]
        tv = [x for x in all_c if x["type"]=="tvshow"]
        if mov: categories.append({"name":"Películas Online","list":mov[:20]})
        if tv: categories.append({"name":"Series Online","list":tv[:20]})
    return {"categories": categories}

@app.get("/api/{provider}/movies")
def movies(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    soup = get_soup(cfg["base"] + cfg["movies"].format(page=page))
    items = collect_from_anchors(soup, cfg["base"], "/pelicula/")
    if not items: # fallback contenedores
        seen=set()
        for el in soup.select("article, .TPostMv, .TPost, .item, li.objects-item, .movie-item, ul.objects-lists li"):
            c = parse_card(el, cfg["base"])
            if c and c["type"]=="movie" and c.get("poster") and c["id"] not in seen:
                seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/tvshows")
def tvshows(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    soup = get_soup(cfg["base"] + cfg["tvshows"].format(page=page))
    items = collect_from_anchors(soup, cfg["base"], "/serie/")
    if not items:
        seen=set()
        for el in soup.select("article, .TPostMv, .TPost, .item, li.objects-item, ul.objects-lists li"):
            c = parse_card(el, cfg["base"])
            if c and c["type"]=="tvshow" and c.get("poster") and c["id"] not in seen:
                seen.add(c["id"]); items.append(c)
    return items

@app.get("/api/{provider}/detail")
def detail(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    title_el = soup.select_one("h1, .sheader h1")
    if title_el:
        clone = BeautifulSoup(str(title_el), "html.parser")
        for bad in clone.select("span, small, .Year"): bad.decompose()
        title = clean_title(clone.get_text(strip=True))
    else: title="Sin titulo"
    poster_el = soup.select_one(".poster img, .sheader img, .Image img")
    poster = abs_url(poster_el.get("data-src") or poster_el.get("src"), cfg["base"]) if poster_el else None
    overview=""
    for sec in soup.select("div.section"):
        if "Resumen" in sec.get_text():
            p=sec.select_one("p")
            if p: overview=p.get_text(strip=True); break
    is_tv = "/serie" in url or soup.select_one("a[href*='/temporada-']") is not None
    seasons=[]
    if is_tv:
        uniq={}
        for a in soup.select("a[href*='/temporada-']"): uniq[abs_url(a.get("href"),cfg["base"])]=a
        for t_href in uniq:
            m=re.search(r'temporada[-/](\d+)',t_href,re.I)
            s_num=int(m.group(1)) if m else len(seasons)+1
            episodes=[]
            try:
                s_soup=get_soup(t_href)
                for ep_a in s_soup.select("a[href*='/episodio'], a[href*='/capitulo']"):
                    ep_href=abs_url(ep_a.get("href"),cfg["base"])
                    ep_title=clean_title(ep_a.get_text(strip=True)) or f"Episodio {len(episodes)+1}"
                    m2=re.search(r'episodio[-/](\d+)',ep_href,re.I)
                    ep_num=int(m2.group(1)) if m2 else len(episodes)+1
                    episodes.append({"id":ep_href,"number":ep_num,"title":ep_title,"poster":poster})
                episodes=sorted(list({e["id"]:e for e in episodes}.values()),key=lambda x:x["number"])
            except: pass
            seasons.append({"number":s_num,"title":f"Temporada {s_num}","episodes":episodes})
        type_="tvshow"
    else: type_="movie"
    return {"id":url,"title":title,"type":type_,"poster":poster,"banner":poster,"overview":overview,"seasons":seasons if is_tv else None}

@app.get("/api/{provider}/servers")
def servers(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    servers=[]
    for iframe in soup.select("iframe"):
        src=iframe.get("src") or iframe.get("data-src")
        if not src or "youtube" in src: continue
        src=abs_url(src,cfg["base"])
        name="unlimplay" if "unlimplay" in src else "player"
        servers.append({"id":name,"name":name,"src":src})
    return list({s["src"]:s for s in servers}.values())

@app.get("/api/{provider}/search")
def search(provider: str, q: str, page: int = 1):
    cfg=PROVIDERS.get(provider)
    for url in [f"{cfg['base']}/search?q={q}", f"{cfg['base']}/?s={q}", f"{cfg['base']}/buscar/{q}"]:
        try:
            soup=get_soup(url)
            items=collect_from_anchors(soup,cfg["base"],"/pelicula/")+collect_from_anchors(soup,cfg["base"],"/serie/")
            if items: return items
        except: continue
    return []

@app.get("/api/{provider}/genre")
def genre(provider: str, id: str, page: int = 1):
    cfg=PROVIDERS.get(provider)
    if provider=="cuevana":
        urls=[f"{cfg['base']}/peliculas?genero={id}&page={page}", f"{cfg['base']}/series?genero={id}&page={page}"]
        all_items=[]
        for u in urls:
            try:
                s=get_soup(u)
                all_items+=collect_from_anchors(s,cfg["base"],"/pelicula/")+collect_from_anchors(s,cfg["base"],"/serie/")
            except: continue
        return all_items
    else:
        soup=get_soup(f"{cfg['base']}/genero/{id}/page/{page}/")
        return collect_from_anchors(soup,cfg["base"],"/pelicula/")+collect_from_anchors(soup,cfg["base"],"/serie/")
