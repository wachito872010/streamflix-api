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

def norm_id(href: str) -> str:
    return href.rstrip("/").lower().split("?")[0].split("#")[0]

def is_valid_content(href: str) -> bool:
    if not href: return False
    if "temporada-" in href.lower(): return False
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

def extract_poster(img, base: str):
    if img is None: return None
    for attr in ["data-src","data-lazy-src","data-original","srcset","data-srcset","src"]:
        val = img.get(attr)
        if not val: continue
        val = val.strip()
        if "," in val and " " in val: # srcset: toma la mas grande
            try:
                parts = [p.strip().split(" ")[0] for p in val.split(",")]
                val = parts[-1]
            except: pass
        elif " " in val:
            val = val.split(" ")[0]
        if val.startswith("data:"): continue
        if "placeholder" in val.lower() or "loading.gif" in val.lower(): continue
        if val.startswith("//") or val.startswith("http") or val.startswith("/"):
            return abs_url(val, base)
    return None

def tmdb_backdrop(poster: str | None):
    if not poster: return poster
    if "image.tmdb.org" in poster:
        return re.sub(r'/w\d+/', '/w1280/', poster)
    return poster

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
    poster = extract_poster(img, base) if img else None
    banner = tmdb_backdrop(poster)
    type_ = "tvshow" if "/serie" in href else "movie"
    return {"id": href, "title": title, "type": type_, "poster": poster, "banner": banner}

def collect_from_anchors(soup, base, keyword):
    items=[]; seen=set()
    for a in soup.select(f"a[href*='{keyword}']"):
        href = abs_url(a.get("href"), base)
        if not is_valid_content(href): continue
        if "temporada-" in href: continue
        nid = norm_id(href)
        if nid in seen: continue
        parent = a.find_parent("li") or a.find_parent("article") or a.find_parent("div") or a
        c = parse_card(parent, base)
        if not c: c = parse_card(a, base)
        if not c: continue
        if not c.get("poster"): continue
        seen.add(nid); items.append(c)
    return items

@app.get("/api/{provider}/home")
def home(provider: str):
    cfg = PROVIDERS.get(provider)
    if not cfg: return {"categories": []}
    try: soup = get_soup(cfg["base"] + "/")
    except Exception as e: return {"categories": [], "error": str(e)}
    categories=[]; seen_global=set()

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
            if not card or not card.get("poster"): continue
            nid = norm_id(card["id"])
            if nid in seen_global: continue
            seen_global.add(nid); items.append(card)
        # dedup por titulo para evitar Beast Games x3
        items = list({re.sub(r'\s+',' ',x["title"].lower()): x for x in items}.values())
        if len(items)>=3:
            categories.append({"name": cat_name, "list": items})

    if not categories:
        all_c = collect_from_anchors(soup, cfg["base"], "/pelicula/") + collect_from_anchors(soup, cfg["base"], "/serie/")
        mov = [x for x in all_c if x["type"]=="movie"]
        tv = [x for x in all_c if x["type"]=="tvshow"]
        if mov: categories.append({"name":"Películas Online","list":mov[:20]})
        if tv: categories.append({"name":"Series Online","list":tv[:20]})

    # FEATURED PARA EL SLIDER - no rompe nada, solo lo agrega al inicio
    if categories and not any(c["name"].lower()=="featured" for c in categories):
        feat=[]; seen_f=set()
        for cat in categories:
            for it in cat["list"]:
                nid=norm_id(it["id"])
                if nid in seen_f: continue
                seen_f.add(nid); feat.append(it)
                if len(feat)>=10: break
            if len(feat)>=10: break
        if len(feat)>=3:
            categories.insert(0, {"name":"Featured","list":feat})
    return {"categories": categories}

@app.get("/api/{provider}/movies")
def movies(provider: str, page: int = 1):
    cfg = PROVIDERS.get(provider)
    if not cfg: return []
    soup = get_soup(cfg["base"] + cfg["movies"].format(page=page))
    items = collect_from_anchors(soup, cfg["base"], "/pelicula/")
    if not items:
        seen=set()
        for el in soup.select("article, .TPostMv, .TPost, .item, li.objects-item, .movie-item, ul.objects-lists li"):
            c = parse_card(el, cfg["base"])
            if c and c["type"]=="movie" and c.get("poster") and norm_id(c["id"]) not in seen:
                seen.add(norm_id(c["id"])); items.append(c)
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
            if c and c["type"]=="tvshow" and c.get("poster") and norm_id(c["id"]) not in seen:
                seen.add(norm_id(c["id"])); items.append(c)
    return items

def get_detail_images(soup, base):
    poster=None; banner=None
    og = soup.select_one('meta[property="og:image"]')
    if og and og.get("content"):
        poster = abs_url(og.get("content").strip(), base)
    if not poster or "placeholder" in poster.lower():
        for sel in [".poster img",".sheader img",".Image img","img.poster",".title-detail img"]:
            el = soup.select_one(sel)
            cand = extract_poster(el, base) if el else None
            if cand and "image.tmdb.org" in cand:
                poster=cand; break
            if cand and not poster: poster=cand
    if not poster:
        for img in soup.select("img"):
            cand = extract_poster(img, base)
            if cand and "image.tmdb.org" in cand:
                poster=cand; break
    for img in soup.select("img"):
        cand = extract_poster(img, base)
        if cand and ("w1280" in cand or "w780" in cand or "original" in cand):
            banner=cand; break
    if not banner:
        m = re.search(r'background-image\s*:\s*url\(["\']?(https?://[^"\')]+)', str(soup))
        if m: banner=abs_url(m.group(1), base)
    if not banner and poster and "image.tmdb.org" in poster:
        banner = re.sub(r'/w\d+/', '/w1280/', poster)
    if not banner: banner=poster
    return poster, banner

def get_overview(soup):
    for sel in ['meta[property="og:description"]','meta[name="description"]']:
        el=soup.select_one(sel)
        if el and el.get("content") and len(el.get("content").strip())>20:
            return el.get("content").strip()
    for sec in soup.select("div.section"):
        if "Resumen" in sec.get_text():
            p=sec.select_one("p")
            if p and len(p.get_text(strip=True))>20:
                return p.get_text(strip=True)
    for sel in [".Description p",".Description",".overview p",".overview","[itemprop='description']"]:
        el=soup.select_one(sel)
        if el and len(el.get_text(strip=True))>30:
            return el.get_text(strip=True)
    return ""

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
    poster, banner = get_detail_images(soup, cfg["base"])
    overview = get_overview(soup)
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
    return {"id":url,"title":title,"type":type_,"poster":poster,"banner":banner,"overview":overview,"seasons":seasons if is_tv else None}

@app.get("/api/{provider}/servers")
def servers(provider: str, url: str = Query(...)):
    cfg = PROVIDERS.get(provider)
    url = abs_url(url, cfg["base"])
    soup = get_soup(url)
    html_str = str(soup)
    servers=[]
    def add(name, src):
        if not src: return
        src=abs_url(src.strip(), cfg["base"])
        if "youtube" in src or "facebook" in src or src.startswith("data:"): return
        if len(src)<10: return
        servers.append({"id":name.lower(),"name":name.lower(),"src":src})
    # 1. iframes
    for iframe in soup.select("iframe"):
        src=iframe.get("src") or iframe.get("data-src") or iframe.get("data-lazy-src")
        if src: add("unlimplay" if "unlimplay" in src else "player", src)
    # 2. video/source
    for v in soup.select("video source, video"):
        src=v.get("src") or v.get("data-src")
        if src: add("directo", src)
    # 3. data attrs
    for el in soup.select("[data-src],[data-url],[data-embed],[data-player],[data-tplayernv]"):
        for at in ["data-tplayernv","data-src","data-url","data-embed","data-player"]:
            if el.get(at): add(el.get_text(strip=True)[:20] or "player", el.get(at))
    # 4. scripts m3u8/mp4/unlimplay
    for m in re.finditer(r'https?://[^"\']+\.(?:m3u8|mp4)[^"\']*', html_str):
        add("directo", m.group(0))
    for m in re.finditer(r'https?://[^"\']*(?:unlimplay|voe|filemoon|mixdrop|streamwish|dood|uqload|okru|netu|waaw|filelions|vidhide)[^"\']*', html_str, re.I):
        u=html.unescape(m.group(0)).replace("\\/","/")
        add("unlimplay" if "unlimplay" in u.lower() else "embed", u)
    for m in re.finditer(r'"(?:embed_url|file|source|src)"\s*:\s*"([^"]+)"', html_str):
        u=html.unescape(m.group(1)).replace("\\/","/")
        if u.startswith("http"): add("embed", u)
    # 5. __NEXT_DATA__
    nxt=soup.select_one("script#__NEXT_DATA__")
    if nxt:
        txt=nxt.get_text()
        for m in re.finditer(r'https?://[^"\']+(?:\.m3u8|\.mp4|unlimplay|/embed/)[^"\']*', txt):
            add("next", html.unescape(m.group(0)))
    # 6. si vacio, sigue links /ver /player /embed
    if not servers:
        for a in soup.select("a[href]")[:40]:
            href=abs_url(a.get("href"), cfg["base"])
            if any(k in href.lower() for k in ["/ver","/play","/reproducir","/watch","/embed","/player","/server"]):
                try:
                    s2=get_soup(href)
                    for ifr in s2.select("iframe"):
                        src=ifr.get("src") or ifr.get("data-src")
                        if src: add("player", src)
                    if servers: break
                except: continue
    uniq={}
    for s in servers:
        if s["src"] not in uniq: uniq[s["src"]]=s
    return list(uniq.values())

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
