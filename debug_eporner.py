import requests
import re

url = "https://es.eporner.com/dload/s74a1Vz0QP8/720/13642083-720p.mp4"
cleaned_url = re.sub(r'https?://(es|de|fr|it)\.eporner\.com', 'https://www.eporner.com', url)

print(f"Original: {url}")
print(f"Cleaned: {cleaned_url}")

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'}

try:
    print("Testing HEAD request...")
    resp = requests.head(cleaned_url, headers=headers, allow_redirects=True, timeout=10)
    print(f"Status: {resp.status_code}")
    print(f"Headers: {resp.headers}")
    
    if resp.status_code != 200:
        print("HEAD failed, trying GET (stream first 1KB)...")
        with requests.get(cleaned_url, headers=headers, stream=True, timeout=10) as r:
            print(f"GET Status: {r.status_code}")
            print(f"GET Headers: {r.headers}")
            if r.status_code == 200:
                chunk = next(r.iter_content(1024))
                print(f"First 100 bytes: {chunk[:100]}")
except Exception as e:
    print(f"Error: {e}")
