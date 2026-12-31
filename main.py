from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import httpx
from bs4 import BeautifulSoup
import asyncio

app = FastAPI(title="StreamFlix API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

DOMAINS = {
    "cuevana": "https://cuevana3m.pro",
    "cinehax": "https://cinehax.com",
    "cine24h": "https://cine24h.online"
}
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

def clean_title(el):
    if not el: return ""
    for tag in el.find_all(["span","b","strong","i","em","small"]): tag.decompose()
    return el.get_text(strip=True)

# HOME - CON DEDUPLICACIÓN Y CATEGORÍA FEATURED OBLIGATORIA
@app.get("/api/{provider}/home")
async def get_home(provider: str):
    domain = DOMAINS.get(provider)
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(domain)
        soup = BeautifulSoup(res.text, "lxml")
        raw_items = []
        for art in soup.select("article, .item, .TPost"):
            link = art.select_one("a")
            img = art.select_one("img")
            title_el = art.select_one(".title, .Title, h2, h3")
            if not link or not title_el: continue
            href = link.get("href","")
            if href and not href.startswith("http"): href = f"{domain}{href}"
            title = clean_title(title_el)
            if not title: continue
            poster = img.get("data-src") or img.get("data-lazy-src") or img.get("src") if img else None
            is_serie = "serie" in href.lower()
            raw_items.append({"id": href, "title": title, "poster": poster, "banner": poster, "type": "tvshow" if is_serie else "movie", "quality":"HD"})
        
        # --- ANTI-DUPLICADOS ---
        seen = set()
        items = []
        for it in raw_items:
            if it["id"] not in seen:
                seen.add(it["id"])
                items.append(it)
        
        movies = [x for x in items if x["type"]=="movie"]
        series = [x for x in items if x["type"]=="tvshow"]
        return {"categories": [
            {"name": "Featured", "list": items[:10]},
            {"name": "Películas Recientes", "list": movies[:20]},
            {"name": "Series Populares", "list": series[:20]}
        ]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# PELICULAS CON PAGINACIÓN REAL
@app.get("/api/{provider}/movies")
async def get_movies(provider: str, page: int = 1):
    domain = DOMAINS.get(provider)
    try:
        urls = [f"{domain}/peliculas/page/{page}", f"{domain}/pelicula/page/{page}", f"{domain}/page/{page}"]
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = None
            for u in urls:
                r = await client.get(u)
                if r.status_code == 200 and "404" not in r.text[:500]: 
                    res = r; break
            if not res: return []
        soup = BeautifulSoup(res.text, "lxml")
        seen=set(); movies=[]
        for art in soup.select("article, .item, .TPost"):
            link=art.select_one("a"); img=art.select_one("img"); title_el=art.select_one(".title, h2, h3")
            if not link or not title_el: continue
            href=link.get("href",""); 
            if href not in seen:
                seen.add(href)
                movies.append({"id": f"{domain}{href}" if not href.startswith("http") else href, "title": clean_title(title_el), "poster": img.get("data-src") or img.get("src") if img else None, "type":"movie"})
        return movies
    except: return []

# SERIES CON PAGINACIÓN REAL
@app.get("/api/{provider}/tvshows")
async def get_tvshows(provider: str, page: int = 1):
    domain = DOMAINS.get(provider)
    try:
        urls = [f"{domain}/series/page/{page}", f"{domain}/serie/page/{page}"]
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = None
            for u in urls:
                r = await client.get(u)
                if r.status_code == 200: res=r; break
            if not res: return []
        soup = BeautifulSoup(res.text, "lxml")
        seen=set(); shows=[]
        for art in soup.select("article, .item, .TPost"):
            link=art.select_one("a"); img=art.select_one("img"); title_el=art.select_one(".title, h2, h3")
            if not link or not title_el: continue
            href=link.get("href","")
            if href not in seen:
                seen.add(href)
                shows.append({"id": f"{domain}{href}" if not href.startswith("http") else href, "title": clean_title(title_el), "poster": img.get("data-src") or img.get("src") if img else None, "type":"tvshow"})
        return shows
    except: return []

@app.get("/api/{provider}/search")
async def search(provider: str, q: str = Query(...)):
    domain = DOMAINS.get(provider)
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=25, follow_redirects=True) as client:
            res = await client.get(f"{domain}/?s={q}")
        soup = BeautifulSoup(res.text, "lxml")
        results=[]
        seen=set()
        for art in soup.select("article, .item, .TPost"):
            link=art.select_one("a"); title_el=art.select_one(".title, h2, h3")
            if not link or not title_el: continue
            href=link.get("href","")
            if href in seen: continue
            seen.add(href)
            is_serie="serie" in href.lower()
            results.append({"id": href if href.startswith("http") else f"{domain}{href}", "title": clean_title(title_el), "poster": art.select_one("img").get("data-src") if art.select_one("img") else None, "type":"tvshow" if is_serie else "movie"})
        return results
    except: return []

# ... deja tus endpoints detail y servers igual que te pasé antes ...
