#!/usr/bin/env python3
"""
Analisa o arquivo ead_page.html gerado pelo scrape_ead.py
e lista todos os iframes, links de vídeo e estrutura de categorias encontrados.
"""

from bs4 import BeautifulSoup
import re
from pathlib import Path

html_file = Path("ead_page.html")
if not html_file.exists():
    print("Execute scrape_ead.py primeiro para gerar o ead_page.html")
    exit(1)

soup = BeautifulSoup(html_file.read_text(encoding="utf-8"), "html.parser")

print("=" * 60)
print("IFRAMES encontrados:")
print("=" * 60)
for i, iframe in enumerate(soup.find_all("iframe"), 1):
    print(f"[{i}] src={iframe.get('src', 'N/A')}")
    print(f"     title={iframe.get('title', '')}")

print()
print("=" * 60)
print("Links com 'video', 'youtube', 'vimeo' na URL:")
print("=" * 60)
for a in soup.find_all("a", href=True):
    href = a["href"]
    if any(x in href.lower() for x in ["video", "youtube", "vimeo", "youtu.be", ".mp4", ".m3u8"]):
        print(f"  {a.get_text(strip=True)[:60]!r:60s}  →  {href}")

print()
print("=" * 60)
print("Elementos com src contendo 'video', 'youtube' ou 'vimeo':")
print("=" * 60)
for tag in soup.find_all(src=True):
    src = tag.get("src", "")
    if any(x in src.lower() for x in ["youtube", "vimeo", "video", ".mp4", ".m3u8", "youtu.be"]):
        print(f"  <{tag.name}> src={src}")

print()
print("=" * 60)
print("Primeiros 30 elementos com class contendo 'video', 'ead', 'category', 'accordion':")
print("=" * 60)
keywords = ["video", "ead", "category", "accordion", "collapse", "panel", "treinamento"]
seen = set()
for tag in soup.find_all(class_=True):
    classes = " ".join(tag.get("class", []))
    if any(k in classes.lower() for k in keywords):
        key = f"<{tag.name} class='{classes}'>"
        if key not in seen:
            seen.add(key)
            text_preview = tag.get_text(separator=" ", strip=True)[:80]
            print(f"  {key}")
            print(f"     text: {text_preview!r}")
        if len(seen) >= 30:
            break
