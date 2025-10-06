import os
import csv
import logging
from flask import Flask, jsonify, request, render_template, send_from_directory
import unicodedata
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
import hashlib
import json
import time
try:
    from openai import OpenAI
except Exception:
    OpenAI = None

# Ruta por defecto al CSV local (puedes cambiarla)
CSV_PATH = os.path.join(os.path.dirname(__file__), 'SB_publication_PMC.csv')
CACHE_DIR = os.path.join(os.path.dirname(__file__), 'summary_cache')
# Time-to-live para cache en segundos (por defecto 7 días)
CACHE_TTL = int(os.getenv('SUMMARY_CACHE_TTL', 7 * 24 * 3600))
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
OPENAI_MODEL = os.getenv('OPENAI_MODEL', 'gpt-4o-mini')
_openai_client = None
if OPENAI_API_KEY and OpenAI is not None:
    try:
        _openai_client = OpenAI(api_key=OPENAI_API_KEY)
    except Exception:
        _openai_client = None
# Archivo para registrar uso de OpenAI (JSONL)
OPENAI_USAGE_FILE = os.path.join(os.path.dirname(__file__), 'openai_usage.jsonl')
# Precio estimado por 1000 tokens en USD (configurable por env)
PRICE_PER_1K = float(os.getenv('OPENAI_PRICE_PER_1K', '0.002'))

def _record_openai_usage(model: str, url: str, total_tokens: int, prompt_words: int, approx_words: int):
    try:
        rec = {
            'ts': int(time.time()),
            'model': model,
            'url': url,
            'total_tokens': int(total_tokens) if total_tokens is not None else None,
            'prompt_words': int(prompt_words) if prompt_words is not None else None,
            'approx_words': int(approx_words),
            'estimated_cost_usd': (float(total_tokens or 0) / 1000.0) * PRICE_PER_1K
        }
        with open(OPENAI_USAGE_FILE + '.tmp', 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        # append atomically: rename tmp to file if file doesn't exist, else append
        if not os.path.exists(OPENAI_USAGE_FILE):
            try:
                os.replace(OPENAI_USAGE_FILE + '.tmp', OPENAI_USAGE_FILE)
            except Exception:
                # fallback: append contents
                with open(OPENAI_USAGE_FILE + '.a', 'ab') as fa:
                    with open(OPENAI_USAGE_FILE + '.tmp', 'rb') as ft:
                        fa.write(ft.read())
                try:
                    os.remove(OPENAI_USAGE_FILE + '.tmp')
                except Exception:
                    pass
        else:
            # append
            with open(OPENAI_USAGE_FILE, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            try:
                os.remove(OPENAI_USAGE_FILE + '.tmp')
            except Exception:
                pass
    except Exception as e:
        logger.warning(f"_record_openai_usage error: {e}")

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


# pequeña utilidad para detectar delimitador (coma o punto y coma)
def detect_delimiter(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            sample = f.read(2048)
            if sample.count(';') > sample.count(','):
                return ';'
    except Exception:
        pass
    return ','


# helpers para cache
def _cache_key_for_url(url: str) -> str:
    return hashlib.sha1(url.encode('utf-8')).hexdigest()

def load_summary_cache(url: str):
    try:
        if not os.path.isdir(CACHE_DIR):
            return None
        key = _cache_key_for_url(url)
        p = os.path.join(CACHE_DIR, key + '.json')
        if not os.path.isfile(p):
            return None
        with open(p, 'r', encoding='utf-8') as f:
            data = json.load(f)
        # validar TTL
        ts = data.get('ts', 0)
        if time.time() - ts > CACHE_TTL:
            try:
                os.remove(p)
            except Exception:
                pass
            return None
        return data.get('summary')
    except Exception as e:
        logger.warning(f"load_summary_cache error: {e}")
        return None

def save_summary_cache(url: str, summary: str):
    try:
        if not os.path.isdir(CACHE_DIR):
            os.makedirs(CACHE_DIR, exist_ok=True)
        key = _cache_key_for_url(url)
        p = os.path.join(CACHE_DIR, key + '.json')
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'ts': int(time.time()), 'summary': summary}, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception as e:
        logger.warning(f"save_summary_cache error: {e}")


# En app.py, mejorar la función find_best_match
def find_best_match(keywords):
    if not os.path.isfile(CSV_PATH):
        return None
    
    delimiter = detect_delimiter(CSV_PATH)
    best_match = None
    best_score = 0
    
    try:
        with open(CSV_PATH, encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter=delimiter)
            
            for row in reader:
                # Normalizar títulos
                title = (row.get('Title') or row.get('nombre') or 
                        row.get('title') or '').strip()
                link = (row.get('Link') or row.get('link') or 
                       row.get('enlace') or '').strip()
                
                if not title or not link:
                    continue
                
                # Calcular puntuación mejorada
                title_lower = title.lower()
                score = 0
                
                for keyword in keywords:
                    keyword_clean = keyword.lower().strip()
                    if not keyword_clean:
                        continue
                    
                    # Puntuación por coincidencia exacta
                    if keyword_clean in title_lower:
                        score += 3
                    
                    # Puntuación por palabras individuales
                    title_words = title_lower.split()
                    keyword_words = keyword_clean.split()
                    
                    for kw in keyword_words:
                        if kw in title_words:
                            score += 1
                        elif any(kw in word for word in title_words):
                            score += 0.5
                
                # Mejorar matching considerando el orden
                if score > best_score:
                    best_score = score
                    best_match = {
                        'titulo': title,
                        'enlaces': [link],
                        'texto': title,  # Por ahora solo tenemos el título
                        'score': score
                    }
                    
    except Exception as e:
        logger.error(f"Error processing CSV: {e}")
        return None
    
    return best_match



def count_common_titles(csv_path=None, top_n=10):
    """Cuenta qué títulos son los más comunes en el CSV y regresa una lista (titulo, cuenta).
    Si csv_path es None usa la constante CSV_PATH si está definida.
    """
    path = csv_path or globals().get('CSV_PATH') or 'SB_publication_PMC.csv'
    if not os.path.isfile(path):
        return []
    delimiter = detect_delimiter(path)
    counts_norm = {}
    originals = {}  # map norm -> {original_title: count}

    def normalize_title(s):
        s = (s or '').strip().lower()
        # quitar acentos
        s = unicodedata.normalize('NFKD', s)
        s = ''.join(ch for ch in s if not unicodedata.combining(ch))
        # eliminar caracteres no alfanuméricos (conservar espacios)
        s = re.sub(r'[^a-z0-9\s]', '', s)
        s = re.sub(r'\s+', ' ', s).strip()
        return s

    try:
        with open(path, encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter=delimiter)
            # buscar la columna de título más probable
            title_field = None
            if reader.fieldnames:
                for candidate in ['titulo', 'Titulo', 'title', 'Title', 'nombre']:
                    if candidate in reader.fieldnames:
                        title_field = candidate
                        break

            # si no hay headers asumimos primera columna
            for row in reader:
                if title_field:
                    title = (row.get(title_field) or '').strip()
                else:
                    # obtener primer valor del diccionario
                    title = ''
                    for v in row.values():
                        title = (v or '').strip()
                        break

                if not title:
                    continue

                norm = normalize_title(title)
                if not norm:
                    continue

                counts_norm[norm] = counts_norm.get(norm, 0) + 1
                originals.setdefault(norm, {})
                originals[norm][title] = originals[norm].get(title, 0) + 1
                # buscar un link asociado en columnas comunes
                link = ''
                for cand in ['link', 'Link', 'enlace', 'url', 'Url']:
                    if row.get(cand):
                        link = (row.get(cand) or '').strip()
                        if link:
                            break
                if link:
                    # almacenar sample link si no existe
                    if 'sample_link' not in originals[norm]:
                        originals[norm]['sample_link'] = link

        # ordenar por conteo descendente y elegir un representative original
        items = sorted(counts_norm.items(), key=lambda x: x[1], reverse=True)
        result = []
        for norm, cnt in items[:top_n]:
            # elegir el título original más frecuente para mostrar
            origs = originals.get(norm, {})
            if origs:
                choices = {k: v for k, v in origs.items() if k != 'sample_link'}
                if choices:
                    rep = max(choices.items(), key=lambda x: x[1])[0]
                else:
                    rep = norm
            else:
                rep = norm
            sample_link = ''
            if originals.get(norm) and originals[norm].get('sample_link'):
                sample_link = originals[norm].get('sample_link')
            result.append({'title': rep, 'count': cnt, 'link': sample_link})
        return result
    except Exception as e:
        logger.error(f"Error counting titles: {e}")
        return []


def create_app():
    app = Flask(__name__, static_folder='.', static_url_path='')

    def fetch_url_text(url, timeout=15):
        # reintentos simples para robustez
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https'):
            return ''
        attempts = 3
        wait = 1
        for attempt in range(attempts):
            try:
                r = requests.get(url, timeout=timeout, headers={'User-Agent': 'Mozilla/5.0'})
                r.raise_for_status()
                content_type = r.headers.get('Content-Type', '')
                # parsear html
                soup = BeautifulSoup(r.content, 'lxml')
                main = soup.find('article') or soup.find('main')
                text = main.get_text(separator='\n') if main else soup.get_text(separator='\n')
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                return '\n\n'.join(lines)
            except Exception as e:
                logger.warning(f"fetch_url_text attempt {attempt+1} error for {url}: {e}")
                time.sleep(wait)
                wait *= 2
        return ''

    def summarize_text(text, approx_words=400):
        # Versión sencilla y robusta: tomar el primer párrafo largo (o el primero)
        if not text:
            return ''
        paras = [p.strip() for p in text.split('\n\n') if p.strip()]
        first_para = ''
        for p in paras:
            if len(p.split()) >= 50:
                first_para = p
                break
        if not first_para:
            # si no hay párrafo largo, usar el texto completo (o el primer párrafo)
            first_para = paras[0] if paras else text

        words = first_para.split()
        if len(words) <= approx_words:
            summary = ' '.join(words)
        else:
            summary = ' '.join(words[:approx_words]) + '...'
        return summary

    def abstractive_summary(text, approx_words=400, title=None):
        """Usa OpenAI (si está disponible) para generar un resumen más natural.
        Si no hay cliente, devuelve None.
        """
        if not _openai_client:
            return None
        # limitar tamaño enviado al modelo
        max_chars = 12000
        payload = text[:max_chars]
        prompt = f"Resume en español en aproximadamente {approx_words} palabras."
        if title:
            prompt += f" Título: {title}."
        prompt += "\n\nTexto:\n" + payload
        try:
            resp = _openai_client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": "Eres un útil asistente que resume artículos científicos en español."},
                    {"role": "user", "content": prompt}
                ]
            )
            out = resp.choices[0].message.content.strip()
            # intentar obtener token usage si existe
            total_tokens = None
            try:
                total_tokens = getattr(resp, 'usage', None) and resp.usage.get('total_tokens')
            except Exception:
                total_tokens = None
            # truncar a approx_words por si acaso
            words = out.split()
            if len(words) > approx_words:
                out = ' '.join(words[:approx_words]) + '...'
            # registrar uso (si tenemos info)
            try:
                _record_openai_usage(OPENAI_MODEL, title or '', total_tokens, len(prompt.split()), approx_words)
            except Exception:
                pass
            return out
        except Exception as e:
            logger.warning(f"OpenAI summary failed: {e}")
            return None


    @app.route('/api/articles')
    def api_articles():
        if not os.path.isfile(CSV_PATH):
            return jsonify({"error": "CSV file not found"}), 404
        
        articles = []
        delimiter = detect_delimiter(CSV_PATH)
        try:
            with open(CSV_PATH, mode='r', encoding='utf-8') as f:
                reader = csv.DictReader(f, delimiter=delimiter)
                for row in reader:
                    # Normalize data, handle missing columns gracefully
                    title = (row.get('Title') or row.get('titulo') or 
                             row.get('nombre') or '').strip()
                    author = (row.get('Author') or row.get('autor') or '').strip()
                    year = (row.get('Year') or row.get('año') or '').strip()
                    link = (row.get('Link') or row.get('link') or 
                            row.get('enlace') or '').strip()
                    
                    if title and link: # Require at least a title and a link
                        articles.append({
                            "title": title,
                            "author": author,
                            "year": year,
                            "link": link
                        })
            return jsonify(articles)
        except Exception as e:
            logger.error(f"Error reading CSV for /api/articles: {e}")
            return jsonify({"error": "Failed to process CSV file"}), 500

    @app.route('/api/most-common-titles')
    def api_most_common_titles():
        try:
            top = int(request.args.get('top', 10))
        except Exception:
            top = 10
        items = count_common_titles(None, top)
        # Si piden incluir resúmenes, los generamos aquí (limitado para evitar bloqueos)
        include = str(request.args.get('include_summaries', '0')).lower() in ('1', 'true', 'yes')
        mode = str(request.args.get('mode', 'extractive')).lower()
        if include and items:
            # limitar el número de fetches para seguridad (por ejemplo 8)
            max_fetch = min(len(items), max(1, min(top, 8)))
            for idx, it in enumerate(items):
                if idx >= max_fetch:
                    it['summary'] = ''
                    continue
                link = (it.get('link') or '').strip()
                if not link:
                    it['summary'] = ''
                    continue
                try:
                    # comprobar cache primero
                    cached = load_summary_cache(link)
                    if cached:
                        it['summary'] = cached
                    else:
                        text = fetch_url_text(link, timeout=8)
                        if text:
                            s = ''
                            # intentar abstractive si pidieron y está disponible
                            if mode == 'abstractive':
                                s = abstractive_summary(text, approx_words=400, title=it.get('title'))
                            # fallback a extractivo si abstractive no disponible o falló
                            if not s:
                                s = summarize_text(text, approx_words=400)
                            it['summary'] = s
                            # guardar en cache (si no vacío)
                            if s:
                                save_summary_cache(link, s)
                        else:
                            it['summary'] = ''
                except Exception as e:
                    logger.warning(f"Error fetching/summarizing {link}: {e}")
                    it['summary'] = ''

        return jsonify(items)

    @app.route('/api/summary')
    def api_summary():
        url = request.args.get('url', '').strip()
        if not url:
            return jsonify({'error': 'url parameter required'}), 400
            # comprobar cache
        cached = load_summary_cache(url)
        if cached:
            return jsonify({'summary': cached, 'source': url})
        text = fetch_url_text(url)
        if not text:
            return jsonify({'error': 'no text extracted from url or fetch failed'}), 500
        mode = str(request.args.get('mode', 'extractive')).lower()
        summary = None
        if mode == 'abstractive':
            summary = abstractive_summary(text, approx_words=400)
        if not summary:
            summary = summarize_text(text, approx_words=400)
        # guardar en cache
        try:
            if summary:
                save_summary_cache(url, summary)
        except Exception:
            pass
        return jsonify({'summary': summary, 'source': url})

    def find_research_gap(text, title=None):
        """Usa OpenAI para identificar el vacío de investigación."""
        if not _openai_client:
            return None
        
        max_chars = 15000 # Aumentamos un poco para tener más contexto
        payload = text[:max_chars]
        
        prompt = (
            "Analiza el siguiente texto de un artículo científico y extrae el 'vacío de investigación' (research gap), "
            "las limitaciones mencionadas por los autores, o las sugerencias explícitas para futuras investigaciones. "
            "Sintetiza tu hallazgo en un párrafo conciso en español. Si no encuentras una mención clara, indícalo. "
            f"El título del artículo es: '{title or 'No disponible'}'.\n\n"
            "Texto a analizar:\n"
            f"{payload}"
        )
        
        try:
            resp = _openai_client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": "Eres un experto analista de literatura científica que identifica oportunidades de investigación."},
                    {"role": "user", "content": prompt}
                ]
            )
            return resp.choices[0].message.content.strip()
        except Exception as e:
            logger.warning(f"OpenAI research gap analysis failed: {e}")
            return None

    @app.route('/api/research-gap')
    def api_research_gap():
        url = request.args.get('url', '').strip()
        if not url:
            return jsonify({'error': 'url parameter is required'}), 400
        
        text = fetch_url_text(url)
        if not text:
            return jsonify({'error': 'Could not fetch or extract text from the URL.'}), 500
        
        # Para obtener el título, podríamos re-analizar el HTML, pero es ineficiente.
        # Por ahora, lo omitimos o lo pasamos como parámetro si es fácil.
        gap_summary = find_research_gap(text)
        
        return jsonify({'research_gap': gap_summary, 'source': url})

    @app.route('/api/openai-usage')
    def api_openai_usage():
        # devuelve resumen agregado y últimos registros
        max_lines = int(request.args.get('lines', 50))
        if not os.path.isfile(OPENAI_USAGE_FILE):
            return jsonify({'total_estimated_usd': 0.0, 'records': []})
        total = 0.0
        records = []
        try:
            with open(OPENAI_USAGE_FILE, 'r', encoding='utf-8') as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        records.append(rec)
                        total += float(rec.get('estimated_cost_usd', 0.0))
                    except Exception:
                        continue
            # devolver últimos max_lines
            return jsonify({'total_estimated_usd': total, 'records': records[-max_lines:]})
        except Exception as e:
            return jsonify({'error': str(e)}), 500

    # Mantener rutas estáticas existentes (index.html en la carpeta)
    @app.route('/')
    def index():
        return send_from_directory('.', 'index.html')

    @app.route('/buscar', methods=['POST'])
    def buscar_articulo():
        data = request.get_json()
        if not data or 'palabras_clave' not in data:
            return jsonify({'error': 'Faltan palabras clave'}), 400

        keywords = data['palabras_clave']
        
        # 1. Encontrar el mejor artículo en el CSV
        best_match = find_best_match(keywords)

        if not best_match:
            return jsonify({'articulo': None})

        # 2. Si se encuentra un artículo, obtener el link y generar un resumen
        link = best_match.get('enlaces', [None])[0]
        if link:
            # Primero, intentar cargar el resumen desde la caché para ahorrar tiempo y API calls
            summary = load_summary_cache(link)
            if not summary:
                # Si no está en caché, obtener el texto del enlace
                text_content = fetch_url_text(link, timeout=10)
                if text_content:
                    # Usar el resumidor de OpenAI si está disponible, si no, el local
                    summary = abstractive_summary(text_content, title=best_match.get('titulo')) or summarize_text(text_content)
                    if summary:
                        # Guardar el nuevo resumen en la caché para futuras búsquedas
                        save_summary_cache(link, summary)
            # Añadir el resumen al diccionario del artículo que se devolverá
            best_match['texto'] = summary or "No se pudo generar un resumen para este artículo."

        return jsonify({'articulo': best_match})


    return app


if __name__ == '__main__':
    app = create_app()
    app.run(host='127.0.0.1', port=5000, debug=True)