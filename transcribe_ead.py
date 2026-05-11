#!/usr/bin/env python3
"""
Transcreve todos os vídeos EAD com Whisper (GPU) e gera:
  - <video>.txt  — transcrição individual ao lado do .mp4
  - transcricoes/<Categoria>.md — agrupado por categoria
  - transcricoes/TUDO.md — arquivo único para NotebookLM / Claude
"""

import whisper
import torch
from pathlib import Path
import time
import sys

VIDEO_DIR = Path("videos_ead")
OUT_DIR   = Path("transcricoes")
MODEL     = "medium"   # troca por "large-v3" para máxima qualidade (mais lento)
LANGUAGE  = "pt"

def format_time(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

def main():
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Carregando modelo Whisper '{MODEL}' no {device.upper()}...")
    model = whisper.load_model(MODEL, device=device)
    print(f"Modelo carregado.\n")

    OUT_DIR.mkdir(exist_ok=True)

    # Coleta todos os MP4 sem transcrição ainda
    mp4_files = sorted(VIDEO_DIR.rglob("*.mp4"))
    pendentes = [f for f in mp4_files if not f.with_suffix(".txt").exists()]

    print(f"Total de vídeos : {len(mp4_files)}")
    print(f"Já transcritos  : {len(mp4_files) - len(pendentes)}")
    print(f"Para transcrever: {len(pendentes)}\n")

    if not pendentes:
        print("Todos os vídeos já foram transcritos. Gerando arquivos consolidados...")
    else:
        total_start = time.time()
        for i, mp4 in enumerate(pendentes, 1):
            txt_path = mp4.with_suffix(".txt")
            rel = mp4.relative_to(VIDEO_DIR)
            print(f"[{i}/{len(pendentes)}] {rel}")

            t0 = time.time()
            result = model.transcribe(
                str(mp4),
                language=LANGUAGE,
                task="transcribe",
                verbose=False,
            )
            elapsed = time.time() - t0

            text = result["text"].strip()
            txt_path.write_text(text, encoding="utf-8")

            duration = result.get("segments", [{}])[-1].get("end", 0) if result.get("segments") else 0
            print(f"   ✓ {format_time(elapsed)} para transcrever {format_time(duration)} de vídeo")
            print(f"   → {txt_path.name}\n")

        total = time.time() - total_start
        print(f"\nTranscrição concluída em {format_time(total)}.\n")

    # ── Gera arquivos consolidados por categoria ──────────────────────────────
    print("Gerando arquivos consolidados...")

    # Agrupa por categoria (subpasta)
    categorias: dict[str, list[Path]] = {}
    for txt in sorted(VIDEO_DIR.rglob("*.txt")):
        cat = txt.parent.name
        categorias.setdefault(cat, []).append(txt)

    tudo_lines = ["# Transcrições EAD — Fusion ERP\n"]

    for cat, txts in sorted(categorias.items()):
        cat_md = OUT_DIR / f"{cat}.md"
        lines = [f"# {cat}\n"]
        tudo_lines.append(f"\n---\n\n# {cat}\n")

        for txt in sorted(txts):
            titulo = txt.stem  # ex: "003_Ciclo Safra"
            # Remove prefixo numérico para título limpo
            titulo_limpo = titulo.split("_", 1)[-1] if "_" in titulo else titulo
            conteudo = txt.read_text(encoding="utf-8").strip()

            bloco = f"\n## {titulo_limpo}\n\n{conteudo}\n"
            lines.append(bloco)
            tudo_lines.append(bloco)

        cat_md.write_text("\n".join(lines), encoding="utf-8")
        print(f"  {cat_md.name} — {len(txts)} vídeo(s)")

    tudo_path = OUT_DIR / "TUDO.md"
    tudo_path.write_text("\n".join(tudo_lines), encoding="utf-8")
    size_kb = tudo_path.stat().st_size // 1024
    print(f"\n✓ Arquivo único: {tudo_path}  ({size_kb} KB)")
    print(f"✓ Arquivos por categoria em: {OUT_DIR}/")
    print("\nPróximos passos:")
    print("  1. Abra notebooklm.google.com")
    print("  2. Crie um notebook novo")
    print("  3. Faça upload dos arquivos .md de 'transcricoes/'")
    print("  4. Use o Q&A para aprender qualquer módulo do sistema")

if __name__ == "__main__":
    main()
