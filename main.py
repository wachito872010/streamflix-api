from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import httpx
from bs4 import BeautifulSoup
import re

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
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

@app.get("/")
def root():
    return {"status": "✅ StreamFlix API funcionando", "version": "1.0"}

# ════════════════════════════════════════
# 1. HOME / INICIO
# ════════════════════════════════════════
@app.get("/api/{provider}/home")
async def get_home(provider: str):
    domain = DOMAINS.get(provider)
    if not domain:
        raise HTTPException(status_code=404, detail="Provider no encontrado")
    
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(f"{domain}/peliculas")
        
        soup = BeautifulSoup(res.text, "lxml")
        movies = []

        for item in soup.select("article, .movie-item, .TPost, .item"):
            link = item.select_one("a")
            img = item.select_one("img")
            title_el = item.select_one("h2, .title, .Title")
            
            if not link or not title_el:
                continue
                
            href = link.get("href", "")
            if not href.startswith("http"):
                href = f"{domain}{href}"
                
            poster = img.get("src") or img.get("data-src") or img.get("data-lazy-src") if img else None
            
            movies.append({
                "id": href,
                "title": title_el.get_text(strip=True),
                "poster": poster,
                "banner": poster,
                "overview": None,
                "rating": None,
                "quality": "HD",
                "type": "movie"
            })
            
        return {
            "categories": [
                {"name": "Películas Destacadas", "list": movies[:20]},
                {"name": "Recientes", "list": movies[20:40] if len(movies) > 20 else movies}
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ════════════════════════════════════════
# 2. BÚSQUEDA
# ════════════════════════════════════════
@app.get("/api/{provider}/search")
async def search(provider: str, q: str = Query(...)):
    domain = DOMAINS.get(provider)
    if not domain:
        raise HTTPException(status_code=404, detail="Provider no encontrado")
        
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(f"{domain}/explorar?s={q}")
        
        soup = BeautifulSoup(res.text, "lxml")
        results = []

        for item in soup.select("article, .movie-item, .TPost, .item"):
            link = item.select_one("a")
            img = item.select_one("img")
            title_el = item.select_one("h2, .title, .Title")
            
            if not link or not title_el:
                continue
                
            href = link.get("href", "")
            if not href.startswith("http"):
                href = f"{domain}{href}"

            is_serie = "serie" in href.lower() or "series" in href.lower()
            poster = img.get("src") or img.get("data-src") or img.get("data-lazy-src") if img else None
                
            results.append({
                "id": href,
                "title": title_el.get_text(strip=True),
                "poster": poster,
                "banner": poster,
                "type": "tvshow" if is_serie else "movie"
            })
            
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ════════════════════════════════════════
# 3. DETALLE DE PELÍCULA O SERIE
# ════════════════════════════════════════
@app.get("/api/{provider}/detail")
async def get_detail(provider: str, url: str = Query(...)):
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(url)
            
        soup = BeautifulSoup(res.text, "lxml")
        
        title = soup.select_one("h1, .entry-title")
        title = title.get_text(strip=True) if title else "Sin título"
        
        overview = soup.select_one(".description, .entry-content, .overview, p")
        overview = overview.get_text(strip=True) if overview else ""
        
        img = soup.select_one(".poster img, .post-thumbnail img, img")
        poster = img.get("src") or img.get("data-src") if img else None

        is_serie = "serie" in url.lower() or "series" in url.lower()

        if is_serie:
            seasons = []
            season_elements = soup.select(".season, .seasons-list .item, .optn")
            
            if not season_elements:
                # Temporada 1 por defecto
                episodes = []
                for ep_link in soup.select("a[href*='/episodio/'], a[href*='/episode/']"):
                    episodes.append({
                        "id": ep_link.get("href", ""),
                        "number": len(episodes) + 1,
                        "title": ep_link.get_text(strip=True),
                        "poster": poster
                    })
                if episodes:
                    seasons.append({"number": 1, "title": "Temporada 1", "episodes": episodes})
            
            return {
                "id": url,
                "title": title,
                "overview": overview,
                "poster": poster,
                "banner": poster,
                "type": "tvshow",
                "seasons": seasons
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
# 4. SERVIDORES / ENLACES DE VIDEO
# ════════════════════════════════════════
@app.get("/api/{provider}/servers")
async def get_servers(provider: str, url: str = Query(...)):
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(url)
            
        soup = BeautifulSoup(res.text, "lxml")
        servers = []

        # Busca iframes de reproductores
        for idx, iframe in enumerate(soup.select("iframe, .opt, [data-src]")):
            src = iframe.get("src") or iframe.get("data-src")
            if src and "http" in src:
                name = "Servidor Principal" if idx == 0 else f"Servidor {idx + 1}"
                servers.append({
                    "id": f"srv_{idx}",
                    "name": name,
                    "src": src
                })

        return servers
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
