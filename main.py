from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import httpx
from bs4 import BeautifulSoup
import re
import json

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

DOMAINS = {
    "cuevana": "https://cuevana3m.pro",
    "cinehax": "https://cinehax.com"
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"
}

def clean_title(el):
    if not el:
        return ""
    # Clonamos para no destruir el árbol original
    txt = el.get_text(" ", strip=True)
    # Limpiamos prefijos de DooPlay como "-- Episodio X"
    txt = re.sub(r'^[-\s:]+', '', txt)
    return txt.strip()

def fix_url(href: str, domain: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        return f"https:{href}"
    if href.startswith("/"):
        return f"{domain}{href}"
    return href

def parse_card(elem, domain: str):
    # Ignorar clones de Swiper / carruseles
    classes = elem.get("class", [])
    if "cloned" in classes or "swiper-slide-duplicate" in classes:
        return None

    link = elem if elem.name == "a" else elem.select_one("a")
    if not link:
        return None

    href = fix_url(link.get("href", ""), domain)
    if not href or href == domain or href.endswith("#"):
        return None

    title_elem = elem.select_one(".title, .Title, .entry-title, h2, h3, h4, .cx-card-title")
    title = clean_title(title_elem) if title_elem else link.get("title", "").strip()
    if not title:
        img_alt = elem.select_one("img")
        title = img_alt.get("alt", "").strip() if img_alt else ""

    if not title:
        return None

    img = elem.select_one("img")
    poster = ""
    if img:
        poster = img.get("data-src") or img.get("data-lazy-src") or img.get("data-original") or img.get("src") or ""
        poster = fix_url(poster, domain)

    is_serie = "/serie" in href or "/series" in href or "/tv" in href

    return {
        "id": href,
        "title": title,
        "poster": poster,
        "banner": poster,
        "type": "tvshow" if is_serie else "movie",
        "quality": "HD"
    }

@app.get("/")
def root():
    return {"status": "✅ StreamFlix API OK"}

# ═════════════════════════════════════════════════════════
# 1. HOME (INICIO)
# ═════════════════════════════════════════════════════════
@app.get("/api/{provider}/home")
async def get_home(provider: str):
    domain = DOMAINS.get(provider.lower())
    if not domain:
        raise HTTPException(status_code=404, detail="Provider no encontrado")

    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as client:
        r = await client.get(domain)

    soup = BeautifulSoup(r.text, "lxml")
    categories = []
    seen_ids = set()

    # 1. Slider / Featured
    featured_items = []
    # Intento JS slider CineHax
    script = soup.find("script", string=re.compile(r'movies\s*='))
    if script and script.string:
        try:
            raw = script.string.split("movies =")[1].split(";")[0].strip()
            data = json.loads(raw)
            for item in data:
                slug = item.get("slug") or item.get("url") or item.get("link") or ""
                url = fix_url(slug, domain)
                if url and url not in seen_ids:
                    seen_ids.add(url)
                    title = item.get("title") or item.get("title_text") or item.get("name") or ""
                    bg = fix_url(item.get("backdrop") or item.get("bg") or item.get("poster") or "", domain)
                    is_serie = "/serie" in url
                    featured_items.append({
                        "id": url,
                        "title": title,
                        "poster": bg,
                        "banner": bg,
                        "type": "tvshow" if is_serie else "movie",
                        "rating": float(item.get("rating", 0.0))
                    })
        except Exception:
            pass

    # Si no hubo slider JS, buscar slider HTML (Cuevana / DooPlay)
    if not featured_items:
        for card in soup.select(".featured .item, .slider-movies .item, #featured-titles article"):
            p = parse_card(card, domain)
            if p and p["id"] not in seen_ids:
                seen_ids.add(p["id"])
                featured_items.append(p)

    if featured_items:
        categories.append({"name": "Featured", "list": featured_items[:12]})

    # 2. Secciones completas de Home
    sections = soup.select(".scroll-section, section, .items-section, #archive-content")
    for sec in sections:
        title_elem = sec.select_one(".scroll-title, .section-title, h2, h3")
        sec_title = clean_title(title_elem) if title_elem else ""
        if not sec_title or sec_title.lower() in ["filtros", "destacadas"]:
            continue

        items = []
        for card in sec.select(".cx-card, a.cx-card, article, .item"):
            p = parse_card(card, domain)
            if p and p["id"] not in seen_ids:
                seen_ids.add(p["id"])
                items.append(p)

        if items:
            categories.append({"name": sec_title, "list": items})

    # 3. Fallback de emergencia si no se detectaron secciones
    if len(categories) <= 1:
        movies_list = []
        shows_list = []
        for card in soup.select(".cx-card, a.cx-card, article, .item"):
            p = parse_card(card, domain)
            if p and p["id"] not in seen_ids:
                seen_ids.add(p["id"])
                if p["type"] == "tvshow":
                    shows_list.append(p)
                else:
                    movies_list.append(p)

        if movies_list:
            categories.append({"name": "Películas Recientes", "list": movies_list[:20]})
        if shows_list:
            categories.append({"name": "Series Populares", "list": shows_list[:20]})

    return {"categories": categories}

# ═════════════════════════════════════════════════════════
# 2. PELÍCULAS (MOVIES TAB)
# ═════════════════════════════════════════════════════════
@app.get("/api/{provider}/movies")
async def get_movies(provider: str, page: int = 1):
    domain = DOMAINS.get(provider.lower())
    if not domain:
        return []

    # URLs correctas para cada CMS
    if provider.lower() == "cinehax":
        url = f"{domain}/movies?page={page}" if page > 1 else f"{domain}/movies"
    else:
        url = f"{domain}/pelicula/page/{page}/" if page > 1 else f"{domain}/pelicula/"

    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as client:
        r = await client.get(url)
        if r.status_code == 404:
            return []

    soup = BeautifulSoup(r.text, "lxml")
    seen_ids = set()
    result = []

    for card in soup.select(".cx-card, a.cx-card, article, .item"):
        p = parse_card(card, domain)
        if p and p["id"] not in seen_ids:
            p["type"] = "movie"
            seen_ids.add(p["id"])
            result.append(p)

    return result

# ═════════════════════════════════════════════════════════
# 3. SERIES (TV SHOWS TAB)
# ═════════════════════════════════════════════════════════
@app.get("/api/{provider}/tvshows")
async def get_tvshows(provider: str, page: int = 1):
    domain = DOMAINS.get(provider.lower())
    if not domain:
        return []

    if provider.lower() == "cinehax":
        url = f"{domain}/series?page={page}" if page > 1 else f"{domain}/series"
    else:
        url = f"{domain}/serie/page/{page}/" if page > 1 else f"{domain}/serie/"

    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as client:
        r = await client.get(url)
        if r.status_code == 404:
            return []

    soup = BeautifulSoup(r.text, "lxml")
    seen_ids = set()
    result = []

    for card in soup.select(".cx-card, a.cx-card, article, .item"):
        p = parse_card(card, domain)
        if p and p["id"] not in seen_ids:
            p["type"] = "tvshow"
            seen_ids.add(p["id"])
            result.append(p)

    return result

# ═════════════════════════════════════════════════════════
# 4. BÚSQUEDA (SEARCH)
# ═════════════════════════════════════════════════════════
@app.get("/api/{provider}/search")
async def search(provider: str, q: str, page: int = 1):
    domain = DOMAINS.get(provider.lower())
    if not domain:
        return []

    if provider.lower() == "cinehax":
        url = f"{domain}/search?q={q}&page={page}"
    else:
        url = f"{domain}/page/{page}/?s={q}" if page > 1 else f"{domain}/?s={q}"

    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as client:
        r = await client.get(url)

    soup = BeautifulSoup(r.text, "lxml")
    seen_ids = set()
    result = []

    for card in soup.select(".cx-card, a.cx-card, article, .item, .result-item"):
        p = parse_card(card, domain)
        if p and p["id"] not in seen_ids:
            seen_ids.add(p["id"])
            result.append(p)

    return result

# ═════════════════════════════════════════════════════════
# 5. DETALLE DE PELÍCULA / SERIE
# ═════════════════════════════════════════════════════════
@app.get("/api/{provider}/detail")
async def get_detail(provider: str, url: str):
    domain = DOMAINS.get(provider.lower())
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as client:
        r = await client.get(url)

    soup = BeautifulSoup(r.text, "lxml")
    
    # 1. Título
    title_el = soup.select_one("h1.entry-title, .data h1, h1, .title")
    title = clean_title(title_el) if title_el else ""

    # 2. Sinopsis
    desc_el = soup.select_one(".sinopsis, .overview, .entry-content p, .wp-content p, .description")
    overview = desc_el.get_text(strip=True) if desc_el else ""

    # 3. Imágenes
    poster_el = soup.select_one(".poster img, .cover img, meta[property='og:image']")
    poster = ""
    if poster_el:
        poster = poster_el.get("content") if poster_el.name == "meta" else (poster_el.get("data-src") or poster_el.get("src") or "")
        poster = fix_url(poster, domain)

    # 4. Año y Rating
    date_el = soup.select_one(".year, .date, .release-date")
    year = date_el.get_text(strip=True)[:4] if date_el else None
    
    rating_el = soup.select_one(".rating, .vote-average, .dt_rating_vgs")
    rating = None
    if rating_el:
        try:
            rating = float(re.findall(r"\d+\.?\d*", rating_el.get_text())[0])
        except Exception:
            rating = None

    is_serie = "/serie" in url or "/series" in url

    if is_serie:
        episodes = []
        # DooPlay episodes selector
        ep_elements = soup.select(".episodios li, .episodes-list li, .se-c .episodes li")
        for idx, ep_el in enumerate(ep_elements):
            ep_link = ep_el.select_one("a")
            if not ep_link:
                continue
            ep_url = fix_url(ep_link.get("href", ""), domain)
            ep_title_el = ep_el.select_one(".episodiotitle a, .ep-title, .title, a")
            ep_title = ep_title_el.get_text(strip=True) if ep_title_el else f"Episodio {idx + 1}"
            
            # Número de temporada / episodio
            numerando = ep_el.select_one(".numerando")
            s_num, e_num = 1, idx + 1
            if numerando and "-" in numerando.get_text():
                parts = numerando.get_text().split("-")
                s_num = int(parts[0].strip()) if parts[0].strip().isdigit() else 1
                e_num = int(parts[1].strip()) if parts[1].strip().isdigit() else idx + 1

            episodes.append({
                "id": ep_url,
                "number": e_num,
                "season": s_num,
                "title": ep_title,
                "poster": poster
            })

        return {
            "id": url,
            "title": title,
            "overview": overview,
            "poster": poster,
            "banner": poster,
            "releaseDate": year,
            "rating": rating,
            "type": "tvshow",
            "seasons": [{
                "number": 1,
                "title": "Temporada 1",
                "episodes": episodes
            }] if episodes else []
        }

    return {
        "id": url,
        "title": title,
        "overview": overview,
        "poster": poster,
        "banner": poster,
        "releaseDate": year,
        "rating": rating,
        "type": "movie"
    }

# ═════════════════════════════════════════════════════════
# 6. SERVIDORES DE VIDEO
# ═════════════════════════════════════════════════════════
@app.get("/api/{provider}/servers")
async def get_servers(provider: str, url: str):
    domain = DOMAINS.get(provider.lower())
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as client:
        r = await client.get(url)
        soup = BeautifulSoup(r.text, "lxml")
        servers = []

        # 1. DooPlay AJAX (Cuevana)
        for idx, opt in enumerate(soup.select("#playeroptionsul li, .dooplay_player_option")):
            name = opt.select_one(".title, span")
            s_name = name.get_text(strip=True) if name else f"Servidor {idx + 1}"
            
            pid = opt.get("data-post")
            nume = opt.get("data-nume")
            dtype = opt.get("data-type", "movie")
            if pid and nume:
                try:
                    ajax_res = await client.post(
                        f"{domain}/wp-admin/admin-ajax.php",
                        data={"action": "doo_player_ajax", "post": pid, "nume": nume, "type": dtype}
                    )
                    data = ajax_res.json()
                    embed_url = data.get("embed_url", "")
                    if "<iframe" in embed_url:
                        embed_url = BeautifulSoup(embed_url, "lxml").select_one("iframe").get("src", "")
                    
                    if embed_url:
                        embed_url = fix_url(embed_url, domain)
                        servers.append({"id": f"srv_{idx}", "name": s_name, "src": embed_url})
                except Exception:
                    pass

        # 2. Iframes directos / UnlimPlay (CineHax)
        if not servers:
            for idx, iframe in enumerate(soup.select("#cx-main-iframe, iframe[src]")):
                src = iframe.get("src", "")
                if src and not "about:blank" in src and not "google" in src:
                    src = fix_url(src, domain)
                    servers.append({
                        "id": f"srv_{idx}",
                        "name": "UnlimPlay" if "unlimplay" in src else f"Servidor {idx + 1}",
                        "src": src
                    })

        return servers
