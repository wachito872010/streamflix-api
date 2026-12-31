from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import httpx
from bs4 import BeautifulSoup
import asyncio
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
DOMAINS = {"cuevana": "https://cuevana3m.pro", "cinehax": "https://cinehax.com"}
HEADERS = {"User-Agent": "Mozilla/5.0"}
def clean(el):
    if not el: return ""
    for t in el.find_all(["span","b","strong","i","em","small"]): t.decompose()
    return el.get_text(strip=True)

@app.get("/")
def root(): return {"status":"✅ OK"}

@app.get("/api/{provider}/home")
async def home(provider: str):
    domain = DOMAINS.get(provider)
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c:
        r = await c.get(domain)
    soup = BeautifulSoup(r.text, "lxml")
    seen=set(); items=[]
    for a in soup.select("article, .TPost, .item"):
        link=a.select_one("a"); img=a.select_one("img"); t=a.select_one(".Title, .title, h2, h3")
        if not link or not t: continue
        href=link.get("href","")
        if not href.startswith("http"): href=domain+href
        if href in seen: continue
        seen.add(href)
        title=clean(t)
        poster=img.get("data-src") or img.get("src") if img else None
        is_serie="serie" in href
        items.append({"id":href,"title":title,"poster":poster,"banner":poster,"type":"tvshow" if is_serie else "movie","quality":"HD"})
    return {"categories":[{"name":"Featured","list":items[:10]},{"name":"Películas Recientes","list":[x for x in items if x["type"]=="movie"][:20]},{"name":"Series Populares","list":[x for x in items if x["type"]=="tvshow"][:20]}]}

@app.get("/api/{provider}/movies")
async def movies(provider: str, page: int=1):
    domain=DOMAINS[provider]
    url=f"{domain}/peliculas/page/{page}" if provider=="cuevana" else f"{domain}/pelicula/page/{page}"
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c:
        r=await c.get(url)
        if r.status_code==404: return []
    soup=BeautifulSoup(r.text,"lxml"); seen=set(); res=[]
    for a in soup.select("article, .TPost, .item"):
        link=a.select_one("a"); img=a.select_one("img"); t=a.select_one(".Title, h2")
        if not link or not t: continue
        href=link.get("href","")
        if href in seen: continue
        seen.add(href)
        res.append({"id":href if href.startswith("http") else domain+href,"title":clean(t),"poster":img.get("data-src") or img.get("src") if img else None,"type":"movie"})
    return res

@app.get("/api/{provider}/tvshows")
async def tvshows(provider: str, page: int=1):
    domain=DOMAINS[provider]
    url=f"{domain}/series/page/{page}"
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c:
        r=await c.get(url)
        if r.status_code==404: return []
    soup=BeautifulSoup(r.text,"lxml"); seen=set(); res=[]
    for a in soup.select("article, .TPost, .item"):
        link=a.select_one("a"); img=a.select_one("img"); t=a.select_one(".Title, h2")
        if not link or not t: continue
        href=link.get("href","")
        if href in seen: continue
        seen.add(href)
        res.append({"id":href if href.startswith("http") else domain+href,"title":clean(t),"poster":img.get("data-src") or img.get("src") if img else None,"type":"tvshow"})
    return res

@app.get("/api/{provider}/search")
async def search(provider: str, q: str):
    domain=DOMAINS[provider]
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c:
        r=await c.get(f"{domain}/?s={q}")
    soup=BeautifulSoup(r.text,"lxml"); seen=set(); res=[]
    for a in soup.select("article, .TPost"):
        link=a.select_one("a"); t=a.select_one(".Title, h2")
        if not link or not t: continue
        href=link.get("href","")
        if href in seen: continue
        seen.add(href)
        res.append({"id":href if href.startswith("http") else domain+href,"title":clean(t),"poster":a.select_one("img").get("data-src") if a.select_one("img") else None,"type":"tvshow" if "serie" in href else "movie"})
    return res

@app.get("/api/{provider}/genre")
async def genre(provider: str, id: str, page: int=1):
    domain=DOMAINS[provider]
    url=f"{domain}/genero/{id}/page/{page}" if provider=="cuevana" else f"{domain}/genero/{id}/page/{page}"
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c:
        r=await c.get(url)
    soup=BeautifulSoup(r.text,"lxml"); res=[]
    for a in soup.select("article, .TPost"):
        link=a.select_one("a"); t=a.select_one(".Title, h2")
        if not link or not t: continue
        href=link.get("href","")
        res.append({"id":href if href.startswith("http") else domain+href,"title":clean(t),"poster":a.select_one("img").get("data-src") if a.select_one("img") else None,"type":"tvshow" if "serie" in href else "movie"})
    return res

@app.get("/api/{provider}/detail")
async def detail(provider: str, url: str):
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c: r=await c.get(url)
    soup=BeautifulSoup(r.text,"lxml")
    title=clean(soup.select_one("h1, .data h1")); desc=soup.select_one(".wp-content p, .description"); poster=soup.select_one(".poster img")
    p=poster.get("data-src") or poster.get("src") if poster else None
    if "serie" in url:
        eps=[]
        for a in soup.select(".episodios a, a[href*='/episodio/']"): eps.append({"id":a.get("href",""),"number":len(eps)+1,"title":a.get_text(strip=True),"poster":p})
        return {"id":url,"title":title,"overview":desc.get_text(strip=True) if desc else "","poster":p,"banner":p,"type":"tvshow","seasons":[{"number":1,"title":"Temporada 1","episodes":eps}] if eps else []}
    return {"id":url,"title":title,"overview":desc.get_text(strip=True) if desc else "","poster":p,"banner":p,"type":"movie"}

@app.get("/api/{provider}/servers")
async def servers(provider: str, url: str):
    domain=DOMAINS[provider]
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=25) as c:
        r=await c.get(url); soup=BeautifulSoup(r.text,"lxml"); out=[]
        for idx, opt in enumerate(soup.select("#playeroptionsul li, .dooplay_player_option")):
            name=opt.get_text(strip=True) or f"Servidor {idx+1}"
            direct=opt.get("data-video")
            if direct and "http" in direct: out.append({"id":f"srv_{idx}","name":name,"src":direct}); continue
            pid=opt.get("data-post"); nume=opt.get("data-nume")
            if pid and nume:
                try:
                    ar=await c.post(f"{domain}/wp-admin/admin-ajax.php", data={"action":"doo_player_ajax","post":pid,"nume":nume,"type":"movie"})
                    emb=ar.json().get("embed_url","")
                    if "<iframe" in emb: src=BeautifulSoup(emb,"lxml").select_one("iframe").get("src")
                    else: src=emb
                    if src: out.append({"id":f"srv_{idx}","name":name,"src":src})
                except: pass
        if not out:
            for i, fr in enumerate(soup.select("iframe")):
                s=fr.get("src")
                if s and "http" in s: out.append({"id":f"srv_{i}","name":f"Servidor {i+1}","src":s})
        return out
