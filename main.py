from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import httpx
from bs4 import BeautifulSoup
import asyncio

app = FastAPI(title="StreamFlix API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DOMAINS = {
    "cuevana": "https://cuevana3m.pro",
    "cinehax": "https://cinehax.com",
    "cine24h": "https://cine24h.online"
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "X-Requested-With": "XMLHttpRequest"
}

def clean_title(el):
    if not el:
        return ""
    # Elimina números de calificación pegados en <span>, <b>, etc.
    for tag in el.find_all(["span", "b", "strong", "i", "em", "small"]):
        tag.decompose()
    return el.get_text(strip=True)

@app.get("/")
def root():
    return {"status": "✅ StreamFlix API funcionando", "version": "2.1"}

# ════════════════════════════════════════
# 1. HOME (Obligatorio 'Featured' para evitar pantalla negra)
# ════════════════════════════════════════
@app.get("/api/{provider}/home")
async def get_home(provider: str):
    domain = DOMAINS.get(provider)
    if not domain:
        raise HTTPException(status_code=404, detail="Provider no encontrado")
    
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(domain)
        
        soup = BeautifulSoup(res.text, "lxml")
        items = []

        for art in soup.select("article, .item, .TPost, .movie-item"):
            link = art.select_one("a")
            img = art.select_one("img")
            title_el = art.select_one(".title, .Title, h2, h3")
            
            if not link or not title_el:
                continue
                
            href = link.get("href", "")
            if href and not href.startswith("http"):
                href = f"{domain}{href}"
                
            title = clean_title(title_el)
            if not title:
                continue
                
            poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src") if img else None
            is_serie = "serie" in href.lower() or "series" in href.lower()

            items.append({
                "id": href,
                "title": title,
                "poster": poster,
                "banner": poster,
                "type": "tvshow" if is_serie else "movie",
                "quality": "HD"
            })
            
        return {
            "categories": [
                {"name": "Featured", "list": items[:10]},
                {"name": "Películas Recientes", "list": [x for x in items if x["type"] == "movie"][10:30]},
                {"name": "Series Populares", "list": [x for x in items if x["type"] == "tvshow"][:20]}
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ════════════════════════════════════════
# 2. PESTAÑA PELÍCULAS
# ════════════════════════════════════════
@app.get("/api/{provider}/movies")
async def get_movies(provider: str, page: int = 1):
    domain = DOMAINS.get(provider)
    try:
        url = f"{domain}/peliculas/page/{page}" if page > 1 else f"{domain}/peliculas"
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(url)

        soup = BeautifulSoup(res.text, "lxml")
        movies = []
        for art in soup.select("article, .item, .TPost"):
            link = art.select_one("a")
            img = art.select_one("img")
            title_el = art.select_one(".title, .Title, h2, h3")
            if not link or not title_el:
                continue
            href = link.get("href", "")
            if href and not href.startswith("http"):
                href = f"{domain}{href}"
            movies.append({
                "id": href,
                "title": clean_title(title_el),
                "poster": img.get("data-src") or img.get("src") if img else None,
                "banner": img.get("data-src") or img.get("src") if img else None,
                "type": "movie"
            })
        return movies
    except Exception:
        return []

# ════════════════════════════════════════
# 3. PESTAÑA SERIES
# ════════════════════════════════════════
@app.get("/api/{provider}/tvshows")
async def get_tvshows(provider: str, page: int = 1):
    domain = DOMAINS.get(provider)
    try:
        url = f"{domain}/series/page/{page}" if page > 1 else f"{domain}/series"
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(url)

        soup = BeautifulSoup(res.text, "lxml")
        shows = []
        for art in soup.select("article, .item, .TPost"):
            link = art.select_one("a")
            img = art.select_one("img")
            title_el = art.select_one(".title, .Title, h2, h3")
            if not link or not title_el:
                continue
            href = link.get("href", "")
            if href and not href.startswith("http"):
                href = f"{domain}{href}"
            shows.append({
                "id": href,
                "title": clean_title(title_el),
                "poster": img.get("data-src") or img.get("src") if img else None,
                "banner": img.get("data-src") or img.get("src") if img else None,
                "type": "tvshow"
            })
        return shows
    except Exception:
        return []

# ════════════════════════════════════════
# 4. BÚSQUEDA
# ════════════════════════════════════════
@app.get("/api/{provider}/search")
async def search(provider: str, q: str = Query(...)):
    domain = DOMAINS.get(provider)
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(f"{domain}/?s={q}")
        
        soup = BeautifulSoup(res.text, "lxml")
        results = []

        for art in soup.select("article, .item, .TPost, .result-item"):
            link = art.select_one("a")
            img = art.select_one("img")
            title_el = art.select_one(".title, .Title, h2, h3")
            if not link or not title_el:
                continue
            href = link.get("href", "")
            if href and not href.startswith("http"):
                href = f"{domain}{href}"
            is_serie = "serie" in href.lower() or "series" in href.lower()
            results.append({
                "id": href,
                "title": clean_title(title_el),
                "poster": img.get("data-src") or img.get("src") if img else None,
                "type": "tvshow" if is_serie else "movie"
            })
        return results
    except Exception:
        return []

# ════════════════════════════════════════
# 5. DETALLE DE PELÍCULA / SERIE
# ════════════════════════════════════════
@app.get("/api/{provider}/detail")
async def get_detail(provider: str, url: str = Query(...)):
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(url)
            
        soup = BeautifulSoup(res.text, "lxml")
        
        title_el = soup.select_one("h1, .data h1, .entry-title")
        title = clean_title(title_el) if title_el else "Sin título"
        
        desc = soup.select_one(".wp-content p, .description, .entry-content, .overview")
        overview = desc.get_text(strip=True) if desc else ""
        
        img = soup.select_one(".poster img, .sheader .poster img, img")
        poster = img.get("data-src") or img.get("src") if img else None

        is_serie = "serie" in url.lower() or "series" in url.lower()

        if is_serie:
            episodes = []
            for ep in soup.select("a[href*='/episodio/'], a[href*='/episode/'], .episodios a"):
                episodes.append({
                    "id": ep.get("href", ""),
                    "number": len(episodes) + 1,
                    "title": ep.get_text(strip=True) or f"Episodio {len(episodes) + 1}",
                    "poster": poster
                })
            return {
                "id": url,
                "title": title,
                "overview": overview,
                "poster": poster,
                "banner": poster,
                "type": "tvshow",
                "seasons": [{"number": 1, "title": "Temporada 1", "episodes": episodes}] if episodes else []
            }
        else:
            return {
                "id": url,
                "title": title,
                "overview": overview,
                "poster": poster,
                "banner": poster,
                "quality": "HD",
                "type": "movie"
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ════════════════════════════════════════
# 6. SERVIDORES (Resolución AJAX Dooplay)
# ════════════════════════════════════════
@app.get("/api/{provider}/servers")
async def get_servers(provider: str, url: str = Query(...)):
    domain = DOMAINS.get(provider)
    servers = []
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(url)
            soup = BeautifulSoup(res.text, "lxml")

            # Buscar botones de reproductor Dooplay
            player_options = soup.select("#playeroptionsul li, .dooplay_player_option")

            async def resolve_option(opt, index):
                name_el = opt.select_one(".server, .title, span")
                srv_name = name_el.get_text(strip=True) if name_el else f"Servidor {index + 1}"
                
                # Caso A: Si tiene la URL directa en data-video
                direct = opt.get("data-video") or opt.get("data-src")
                if direct and "http" in direct:
                    return {"id": f"srv_{index}", "name": srv_name, "src": direct}
                
                # Caso B: Petición Dooplay AJAX (admin-ajax.php)
                post_id = opt.get("data-post")
                nume = opt.get("data-nume")
                p_type = opt.get("data-type", "movie")
                
                if post_id and nume:
                    try:
                        ajax_res = await client.post(
                            f"{domain}/wp-admin/admin-ajax.php",
                            data={"action": "doo_player_ajax", "post": post_id, "nume": nume, "type": p_type},
                            timeout=10
                        )
                        if ajax_res.status_code == 200:
                            raw = ajax_res.json().get("embed_url", "")
                            if "<iframe" in raw:
                                ifr = BeautifulSoup(raw, "lxml").select_one("iframe")
                                if ifr and ifr.get("src"):
                                    return {"id": f"srv_{index}", "name": srv_name, "src": ifr["src"]}
                            elif raw.startswith("http"):
                                return {"id": f"srv_{index}", "name": srv_name, "src": raw}
                    except Exception:
                        pass
                return None

            tasks = [resolve_option(opt, i) for i, opt in enumerate(player_options)]
            results = await asyncio.gather(*tasks)
            servers = [r for r in results if r is not None]

            # Respaldo: Si no era Dooplay estándar, buscar iframes directos
            if not servers:
                for idx, ifr in enumerate(soup.select("iframe")):
                    src = ifr.get("src") or ifr.get("data-src")
                    if src and "http" in src and not any(x in src for x in ["facebook", "google", "disqus"]):
                        servers.append({"id": f"srv_{idx}", "name": f"Servidor {idx + 1}", "src": src})

        return servers
    except Exception:
        return []
