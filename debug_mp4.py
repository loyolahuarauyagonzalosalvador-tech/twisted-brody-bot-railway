
import requests
import re

url = "https://www.mp4upload.com/embed-o9bguq9od9z8.html"
# Usando User-Agent de Chrome moderno
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}

try:
    print(f"Fetching {url}...")
    resp = requests.get(url, headers=headers)
    print(f"Status: {resp.status_code}")
    
    text = resp.text
    
    # Intento 1: Buscar botón de descarga
    if "download" in text.lower():
        print("Found 'download' keyword in text.")
        
    # Intento 2: Buscar patterns comunes de mp4upload (scripts, forms)
    # MP4Upload suele tener un botón que hace POST o un link directo oculto
    
    # Buscar mp4
    matches = re.findall(r'src="([^"]+\.mp4)"', text)
    for m in matches:
        print(f"Found MP4 src: {m}")
        
    matches2 = re.findall(r'file\s*:\s*"([^"]+\.mp4)"', text)
    for m in matches2:
        print(f"Found Player File: {m}")

    # Chequear forms
    with open("mp4_dump.html", "w", encoding="utf-8") as f:
        f.write(text)
    print("Dumped to mp4_dump.html")

except Exception as e:
    print(f"Error: {e}")
