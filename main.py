
from fastapi import FastAPI
import httpx
from bs4 import BeautifulSoup

app = FastAPI()

@app.get("/")
def home():
    return {"status": "Servidor de StreamFlix funcionando"}

@app.get("/cuevana/home")
async def get_cuevana_home():
    url = "https://cuevana3m.pro/peliculas"

    async with httpx.AsyncClient() as client:
        response = await client.get(url)
        soup = BeautifulSoup(response.text, 'html.parser')

        results = []

        for item in soup.select('.movie-item'):
            title_element = item.select_one('.movie-title')
            link_element = item.select_one('a')
            image_element = item.select_one('img')

            if title_element and link_element and image_element:
                results.append({
                    "title": title_element.get_text(strip=True),
                    "id": link_element.get('href'),
                    "poster": image_element.get('src')
                })

        return results
