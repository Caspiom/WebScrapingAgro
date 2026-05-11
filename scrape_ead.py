#!/usr/bin/env python3
"""
Scraper de vídeos EAD - Plataforma Fusion (pomartec.app.br)
Faz login, navega até Config > Suporte > Treinamentos > EAD,
extrai todos os vídeos com seus títulos e faz o download.

Variáveis de ambiente necessárias:
  FUSION_USER  - usuário de login
  FUSION_PASS  - senha de login
"""

import os
import re
import sys
import json
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# Carrega .env se existir
_env_file = Path(__file__).parent / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

BASE_URL = "https://frutascone.pomartec.app.br/sistema/"
OUTPUT_DIR = Path("videos_ead")
LINKS_FILE = Path("video_links.json")


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name[:120]


def extract_video_src(iframe_src: str) -> str:
    """Retorna a URL do iframe como está — yt-dlp sabe lidar com YouTube/Vimeo/etc."""
    return iframe_src


def scrape_ead():
    user = os.environ.get("FUSION_USER")
    password = os.environ.get("FUSION_PASS")
    if not user or not password:
        sys.exit("Defina as variáveis de ambiente FUSION_USER e FUSION_PASS antes de rodar.")

    OUTPUT_DIR.mkdir(exist_ok=True)
    videos = []  # lista de dicts: {category, title, url, order}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # visível para depuração
        ctx = browser.new_context(viewport={"width": 1400, "height": 900})
        page = ctx.new_page()

        # ── 1. Login ──────────────────────────────────────────────────────────
        print("Acessando a plataforma...")
        page.goto(BASE_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        # Modal "usuário conectado em outra sessão" — clica em Ok se aparecer
        def dismiss_session_modal():
            try:
                ok_btn = page.locator("button:has-text('Ok'), button:has-text('OK'), a:has-text('Ok'), a:has-text('OK')")
                if ok_btn.count() > 0:
                    print("Modal de sessão detectado. Clicando em Ok...")
                    ok_btn.first.click()
                    page.wait_for_timeout(1500)
            except Exception:
                pass

        dismiss_session_modal()

        # Salva screenshot do estado atual para depuração
        page.screenshot(path="debug_login.png")
        print("Screenshot salvo: debug_login.png")

        # Preenche login — seletores reais do ScriptCase
        print("Preenchendo formulário de login...")
        page.fill("#id_sc_field_login", user, timeout=5000)
        page.fill("#id_sc_field_pswd", password, timeout=5000)

        # Clica no botão "Acessar" via JS (ScriptCase usa AJAX, não navegação normal)
        page.evaluate("scBtnFn_sys_format_ok()")
        print("Botão Acessar clicado via JS...")

        # Aguarda sair da página de login (URL muda ou modal aparece)
        for _ in range(20):
            page.wait_for_timeout(500)
            dismiss_session_modal()
            if "/login/" not in page.url:
                break
        print(f"URL após login: {page.url}")

        # Salva HTML e screenshot pós-login para inspecionar estrutura real
        with open("debug_pos_login.html", "w", encoding="utf-8") as f:
            f.write(page.content())
        page.screenshot(path="debug_pos_login.png", full_page=True)
        print(f"Pós-login — URL: {page.url}")
        print("Screenshot e HTML pós-login salvos.")
        print("Login realizado.")

        # ── 2. Navegar até EAD ────────────────────────────────────────────────
        def click_menu(label: str, timeout: int = 10000):
            """Tenta clicar num item de menu por várias estratégias."""
            selectors = [
                f"text={label}",
                f"a:has-text('{label}')",
                f"li:has-text('{label}')",
                f"span:has-text('{label}')",
                f"div:has-text('{label}')",
                f"[title='{label}']",
            ]
            for sel in selectors:
                try:
                    loc = page.locator(sel).first
                    if loc.count() > 0:
                        loc.click(timeout=timeout)
                        page.wait_for_timeout(800)
                        return True
                except Exception:
                    continue
            # Fallback: JS click no primeiro elemento que contenha o texto
            found = page.evaluate(f"""
                () => {{
                    const els = [...document.querySelectorAll('a,li,span,div,button')];
                    const el = els.find(e => e.textContent.trim() === '{label}' || e.textContent.includes('{label}'));
                    if (el) {{ el.click(); return true; }}
                    return false;
                }}
            """)
            page.wait_for_timeout(800)
            return found

        # ── 2. Navegar até EAD via menu iframe ───────────────────────────────────
        def click_in_frame(frame, label: str):
            """Clica num item de menu dentro do frame por texto."""
            for sel in [f"a:has-text('{label}')", f"li:has-text('{label}')", f"span:has-text('{label}')"]:
                try:
                    loc = frame.locator(sel).first
                    if loc.count() > 0:
                        loc.click(timeout=5000)
                        page.wait_for_timeout(1000)
                        return True
                except Exception:
                    continue
            return frame.evaluate(f"""
                () => {{
                    const el = [...document.querySelectorAll('a,li,span,div')].find(
                        e => e.childNodes.length && e.textContent.trim() === '{label}'
                    );
                    if (el) {{ el.click(); return true; }}
                    return false;
                }}
            """)

        def find_frame_with_selector(selector: str, timeout_ms: int = 20000):
            """Aguarda qualquer frame ter o seletor visível e retorna (frame, element)."""
            import time
            deadline = time.time() + timeout_ms / 1000
            while time.time() < deadline:
                for fr in page.frames:
                    try:
                        el = fr.query_selector(selector)
                        if el and el.is_visible():
                            return fr, el
                    except Exception:
                        pass
                page.wait_for_timeout(300)
            return None, None

        def click_visible_text(label: str, timeout_ms: int = 20000):
            """Aguarda um elemento com o texto ficar visível em qualquer frame e clica."""
            frame, el = find_frame_with_selector(f"text='{label}'", timeout_ms)
            if el:
                el.click()
                page.wait_for_timeout(1500)
                print(f"  ✓ Clicou '{label}' em frame={frame.name!r}")
                return True
            # fallback: tenta em todos os frames por JS
            for fr in page.frames:
                try:
                    found = fr.evaluate(f"""() => {{
                        const el = [...document.querySelectorAll('a,li,span,td,div')]
                            .find(e => e.offsetParent !== null && e.textContent.trim() === '{label}');
                        if (el) {{ el.click(); return true; }}
                        return false;
                    }}""")
                    if found:
                        page.wait_for_timeout(1500)
                        print(f"  ✓ Clicou '{label}' via JS em frame={fr.name!r}")
                        return True
                except Exception:
                    pass
            print(f"  ✗ Não encontrou '{label}' visível em nenhum frame")
            return False

        # ── Abre Config e navega até EAD ─────────────────────────────────────
        print("Abrindo Config...")
        page.evaluate("openMenuItem('menu_item_11')")

        # Aguarda o sidebar do Config ficar visível (Configurações, MKT, Suporte...)
        print("Aguardando sidebar Config ficar visível...")
        frame_suporte, _ = find_frame_with_selector("text='Suporte'", timeout_ms=25000)
        if frame_suporte:
            print(f"Sidebar encontrada em frame={frame_suporte.name!r} url={frame_suporte.url!r}")
            with open("debug_menu_config.html", "w", encoding="utf-8") as f:
                f.write(frame_suporte.content())
        else:
            print("AVISO: sidebar não encontrada, tentando mesmo assim...")

        page.screenshot(path="debug_config_loaded.png")

        print("Clicando Suporte...")
        click_visible_text("Suporte")
        page.screenshot(path="debug_suporte.png")

        print("Clicando Treinamentos...")
        click_visible_text("Treinamentos")
        page.screenshot(path="debug_treinamentos.png")

        print("Clicando EAD...")
        click_visible_text("EAD")
        page.wait_for_timeout(4000)
        page.screenshot(path="debug_ead.png")

        print(f"Frames após navegação: {[(fr.name, fr.url) for fr in page.frames]}")
        with open("ead_page.html", "w", encoding="utf-8") as f:
            f.write(page.content())
        print("Navegação concluída.")

        # ── 3. Localiza frame com conteúdo EAD ───────────────────────────────
        print("Localizando frame com 'Vídeos de Treinamento'...")
        # Varre todos os frames e salva HTML de cada um para diagnóstico
        for i, fr in enumerate(page.frames):
            try:
                html_fr = fr.content()
                with open(f"debug_frame_{i}_{fr.name or 'main'}.html", "w", encoding="utf-8") as f:
                    f.write(html_fr)
                print(f"  Frame {i}: name={fr.name!r} url={fr.url!r} size={len(html_fr)}")
            except Exception as e:
                print(f"  Frame {i}: name={fr.name!r} ERRO={e}")

        # Procura o frame que tem o conteúdo EAD (busca por texto chave)
        content_frame = None
        for fr in page.frames:
            try:
                html_fr = fr.content()
                if "Vídeos de Treinamento" in html_fr or "Novidades" in html_fr or "Apresentação" in html_fr:
                    content_frame = fr
                    print(f"Frame EAD encontrado: name={fr.name!r} url={fr.url!r}")
                    break
            except Exception:
                pass

        if not content_frame:
            content_frame = page.main_frame
            print("Usando frame principal.")

        with open("ead_content.html", "w", encoding="utf-8") as f:
            f.write(content_frame.content())
        print("HTML do conteúdo EAD salvo em ead_content.html")

        # ── 4. Parsear todos os vídeos do HTML estático ──────────────────────
        from bs4 import BeautifulSoup as BS

        html_ead = content_frame.content()
        soup = BS(html_ead, "html.parser")

        # Mapeia id -> URL do MP4
        source_map = {}
        for div in soup.find_all("div", class_="tab-pane"):
            vid_id = div.get("id", "")
            src_tag = div.find("source")
            if vid_id and src_tag and src_tag.get("src"):
                source_map[vid_id] = src_tag["src"]

        print(f"Fontes de vídeo encontradas no HTML: {len(source_map)}")

        # Extrai vídeos ordenados por categoria e posição no acordeão
        video_order = 0
        for accordion in soup.select(".accordion-item"):
            cat_el = accordion.select_one("button.accordion-button b")
            category = cat_el.get_text(strip=True) if cat_el else "Geral"
            for link in accordion.select("a.list-group-item"):
                title = link.get_text(strip=True)
                vid_id = link.get("href", "").lstrip("#")
                url = source_map.get(vid_id, "")
                if url:
                    video_order += 1
                    videos.append({
                        "order": video_order,
                        "category": category,
                        "title": title,
                        "url": url,
                    })

        print(f"Vídeos extraídos: {video_order}")

        # Captura cookies da sessão para download autenticado
        session_cookies = {c["name"]: c["value"] for c in ctx.cookies()}
        browser.close()

    print(f"\nTotal de vídeos encontrados: {len(videos)}")
    if not videos:
        print("Nenhum vídeo encontrado. Verifique ead_content.html e os arquivos debug_frame_*.html")
        return None

    with open(LINKS_FILE, "w", encoding="utf-8") as f:
        json.dump(videos, f, ensure_ascii=False, indent=2)
    print(f"Links salvos em {LINKS_FILE}")
    return videos, session_cookies


def download_videos(videos: list, cookies: dict):
    if not videos:
        return

    import requests

    session = requests.Session()
    session.cookies.update(cookies)
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Referer": BASE_URL,
    })

    print(f"\nIniciando download de {len(videos)} vídeos...\n")
    for v in videos:
        order = v["order"]
        title = sanitize_filename(v["title"])
        category = sanitize_filename(v["category"])
        cat_dir = OUTPUT_DIR / category
        cat_dir.mkdir(exist_ok=True)

        out_path = cat_dir / f"{order:03d}_{title}.mp4"
        if out_path.exists():
            print(f"[{order:03d}] JÁ EXISTE: {out_path.name}")
            continue

        url = v["url"]
        print(f"[{order:03d}] {category} / {title}")
        print(f"       {url}")
        try:
            resp = session.get(url, stream=True, timeout=60)
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            with open(out_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    f.write(chunk)
                    downloaded += len(chunk)
            size_mb = downloaded / 1_048_576
            print(f"       ✓ {size_mb:.1f} MB salvo em {out_path.name}")
        except Exception as e:
            print(f"       ✗ ERRO: {e}")
        print()

        cmd = [
            "yt-dlp",
            "--no-playlist",
            "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "--merge-output-format", "mp4",
            "-o", str(out_path) + ".%(ext)s",
            url,
        ]
        result = subprocess.run(cmd, capture_output=False, text=True)
        if result.returncode != 0:
            print(f"     ERRO no download. Tentando com cookies do Chrome...")
            cmd_cookies = cmd[:-1] + ["--cookies-from-browser", "chromium"] + [url]
            subprocess.run(cmd_cookies, capture_output=False, text=True)

        print()

    print(f"\nDownloads concluídos! Arquivos em: {OUTPUT_DIR.resolve()}")


if __name__ == "__main__":
    result = scrape_ead()
    if result:
        videos, cookies = result
        download_videos(videos, cookies)
