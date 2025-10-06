"""
resumidor_links.py
Uso: python resumidor_links.py
Funciona en VS Code / Kali Linux.
"""

import os
import time
import tempfile
import requests
import fitz  # PyMuPDF
from bs4 import BeautifulSoup
from tqdm import tqdm
from dotenv import load_dotenv
import pandas as pd
from openai import OpenAI

# Cargar archivo .env
load_dotenv()

# Leer la API key
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise RuntimeError("No se encontró OPENAI_API_KEY. Ponla en .env o en las variables de entorno.")

client = OpenAI(api_key=OPENAI_API_KEY)

# Parámetros configurables
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
SUMMARY_STYLE = "breve"  # "breve", "medio" o "detallado"
CHUNK_MAX_CHARS = 12000
SLEEP_BETWEEN_REQUESTS = 1.0
SAVE_EVERY = 10  # guarda el progreso cada 10 artículos
PDF_NAME = "Articulos_y_Enlaces_Hiper.pdf"

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

# ----------------------------------------
def extract_links_from_pdf(pdf_path):
    """Extrae los enlaces (URIs) del PDF."""
    doc = fitz.open(pdf_path)
    links = []
    for page in doc:
        for l in page.get_links():
            uri = l.get("uri")
            if uri:
                links.append(uri)
    # eliminar duplicados manteniendo el orden
    seen = set()
    unique = []
    for u in links:
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return unique

def fetch_url_content(url):
    """Descarga el contenido de una URL."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        r.raise_for_status()
        return r.content, r.headers.get("Content-Type", ""), r.url
    except Exception as e:
        return None, None, str(e)

def extract_text_from_html(html_bytes):
    """Extrae texto desde HTML."""
    try:
        soup = BeautifulSoup(html_bytes, "lxml")
        title = soup.title.string.strip() if soup.title else ""
        main = soup.find("article") or soup.find("main")
        text = (main.get_text(separator="\n") if main else soup.get_text(separator="\n"))
        text = "\n".join([line.strip() for line in text.splitlines() if line.strip()])
        return title, text
    except Exception:
        return "", ""

def extract_text_from_pdf_bytes(pdf_bytes):
    """Extrae texto desde un PDF descargado."""
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(pdf_bytes)
            tmp = f.name
        doc = fitz.open(tmp)
        text = "\n".join(page.get_text("text") for page in doc)
        os.unlink(tmp)
        return text
    except Exception:
        return ""

def chunk_text(text, max_chars=CHUNK_MAX_CHARS):
    """Divide el texto en fragmentos si es muy largo."""
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        yield text[start:end]
        start = end

def summarize_with_openai(text, title="", url=""):
    """Usa OpenAI para resumir texto largo."""
    chunks = list(chunk_text(text))
    summaries = []
    for i, chunk in enumerate(chunks, 1):
        prompt = f"""
Resume este texto en español de forma {SUMMARY_STYLE}.
Título: {title}
URL: {url}

Texto ({i}/{len(chunks)}):
{chunk}
"""
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": "Eres un asistente que resume artículos."},
                    {"role": "user", "content": prompt}
                ]
            )
            summaries.append(response.choices[0].message.content.strip())
            time.sleep(SLEEP_BETWEEN_REQUESTS)
        except Exception as e:
            summaries.append(f"[Error al resumir: {e}]")
    return "\n\n".join(summaries)

def process_pdf(pdf_path, output_xlsx="resumenes.xlsx"):
    """Flujo principal: lee PDF, descarga links, resume, guarda resultados."""
    links = extract_links_from_pdf(pdf_path)
    print(f"Se encontraron {len(links)} enlaces en {pdf_path}.")
    rows = []

    for idx, url in enumerate(tqdm(links, desc="Procesando enlaces")):
        title, resumen, nota = "", "", ""
        content, ctype, final_url = fetch_url_content(url)

        if not content:
            nota = f"Error al abrir URL: {final_url}"
        else:
            if "pdf" in (ctype or ""):
                text = extract_text_from_pdf_bytes(content)
            else:
                title, text = extract_text_from_html(content)

            if text and len(text) > 50:
                resumen = summarize_with_openai(text, title, url)
            else:
                nota = "No se extrajo texto suficiente."

        rows.append({"Título": title, "Enlace": url, "Resumen": resumen, "Notas": nota})

        # guarda cada cierto número de enlaces
        if (idx + 1) % SAVE_EVERY == 0:
            pd.DataFrame(rows).to_excel(output_xlsx, index=False)

    # guardar todo al final
    pd.DataFrame(rows).to_excel(output_xlsx, index=False)
    print(f"Resúmenes guardados en {output_xlsx}")

if __name__ == "__main__":
    pdf_path = "Articulos_y_Enlaces_Hiper.pdf"
    process_pdf(pdf_path)
