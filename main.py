from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import httpx
from bs4 import BeautifulSoup

app = FastAPI(title="StreamFlix API")

# Permite que tu app Android se conecte
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ════════════════════════════════════════
# DOMINIOS (se actualizan sin tocar Android)
# ════════════════════════════════════════
DOMAINS = {
    "cuevana": "https://cuevana3m.pro",
    "cinehax": "https://cinehax.com",
    "cine24h": "https://cine24h.online"
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

# ════════════════════════════════════════
# ENDPOINT DE PRUEBA
# ════════════════════════════════════════
@app.get("/")
def root():
    return {"status": "✅ StreamFlix API funcionando", "version": "1.0"}


# ════════════════════════════════════════
# CUEVANA - HOME
# ════════════════════════════════════════
@app.get("/api/cuevana/home")
async def cuevana_home():
    domain = DOMAINS["cuevana"]
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=30) as client:
            response = await client.get(f"{domain}/peliculas")
        
        soup = BeautifulSoup(response.text, "lxml")
        movies = []

        for item in soup.select(".movie-item, article"):
            try:
                link = item.select_one("a")
                img = item.select_one("img")
                title_el = item.select_one(".movie-item-data h2, h2, .title")
                
                if not link or not title_el:
                    continue
                    
                href = link.get("href", "")
                if not href.startswith("http"):
                    href = f"{domain}{href}"
                    
                movies.append({
                    "id": href,
                    "title": title_el.get_text(strip=True),
                    "poster": img.get("src") or img.get("data-src") if img else None,
                    "banner": None,
                    "overview": None,
                    "rating": None,
                    "quality": None,
                    "type": "movie"
                })
            except Exception:
                continue
                
        return {
            "categories": [
                {"name": "Películas", "list": movies}
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ════════════════════════════════════════
# CUEVANA - BÚSQUEDA
# ════════════════════════════════════════
@app.get("/api/cuevana/search")
async def cuevana_search(q: str):
    domain = DOMAINS["cuevana"]
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=30) as client:
            response = await client.get(f"{domain}/explorar?s={q}")
        
        soup = BeautifulSoup(response.text, "lxml")
        results = []

        for item in soup.select(".movie-item, article"):
            try:
                link = item.select_one("a")
                img = item.select_one("img")
                title_el = item.select_one("h2, .title")
                
                if not link or not title_el:
                    continue
                    
                href = link.get("href", "")
                if not href.startswith("http"):
                    href = f"{domain}{href}"

                is_serie = "serie" in href or "series" in href
                    
                results.append({
                    "id": href,
                    "title": title_el.get_text(strip=True),
                    "poster": img.get("src") or img.get("data-src") if img else None,
                    "type": "tvshow" if is_serie else "movie"
                })
            except Exception:
                continue
                
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
