import requests
import re
import sys

print("Starting debug script...")
url = "https://www.mediafire.com/file/6qgruggywaqb81w"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}

try:
    print(f"Fetching {url}...")
    resp = requests.get(url, headers=headers)
    print(f"Status: {resp.status_code}")
    
    if resp.status_code != 200:
        print("Failed to fetch page.")
    
    # Search for download button
    text = resp.text
    if "downloadButton" in text:
        print("Found 'downloadButton' in text.")
    else:
        print("'downloadButton' NOT found in text.")
        
    match = re.search(r'href="([^"]+)"\s+id="downloadButton"', text)
    if match:
       print(f"Regex 1 Match: {match.group(1)}")
    else:
       print("Regex 1 Failed (href + id=downloadButton)")

    # Print potential hrefs
    matches = re.findall(r'href="([^"]+)"', text)
    found_any = False
    for m in matches:
        if "download" in m and "mediafire.com" in m:
            print(f"Potential Link: {m}")
            found_any = True
    
    if not found_any:
        print("No obvious download links found via simple scan.")

except Exception as e:
    print(f"Error: {e}")
