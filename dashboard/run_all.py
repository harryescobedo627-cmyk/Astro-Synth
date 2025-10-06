"""run_all.py
Script de comprobación rápida para el dashboard.

Qué hace:
- importa la app (create_app, count_common_titles)
- arranca un servidor Flask temporal en 127.0.0.1:5001 en un hilo
- valida que el CSV exista y que count_common_titles funcione
- hace peticiones a endpoints: /api/most-common-titles y /api/summary (example.com)
- imprime un resumen de resultados y apaga el servidor

Uso:
    python run_all.py

Nota: este script asume que las dependencias están instaladas en el intérprete que ejecute el script (Flask, requests, bs4...). Si alguna import falla, mostrará la excepción.
"""

import os
import sys
import time
import threading
import traceback

from urllib.parse import quote_plus

PORT = 5001
HOST = '127.0.0.1'

def main():
    print('Iniciando comprobaciones rápidas...')
    try:
        # intentamos importar la app
        sys.path.insert(0, os.path.dirname(__file__))
        import app as appmod
    except Exception as e:
        print('\nERROR: No se pudo importar `app.py`\n')
        traceback.print_exc()
        return 1

    # comprobar CSV
    csv_path = getattr(appmod, 'CSV_PATH', os.path.join(os.path.dirname(__file__), 'SB_publication_PMC.csv'))
    print(f'CSV_PATH = {csv_path}')
    if not os.path.isfile(csv_path):
        print('ERROR: No se encontró el CSV en la ruta esperada.')
        return 2
    else:
        print('CSV encontrado. Tamaño:', os.path.getsize(csv_path), 'bytes')

    # probar count_common_titles (llamada directa)
    try:
        print('\nProbando count_common_titles (top 5)...')
        res = appmod.count_common_titles(None, 5)
        print('Resultado (top 5):')
        for i, it in enumerate(res):
            print(f" {i+1}. {it.get('count')}x — {it.get('title')} (link: {it.get('link')})")
    except Exception as e:
        print('ERROR al ejecutar count_common_titles:')
        traceback.print_exc()
        return 3

    # arrancar servidor en background
    try:
        from werkzeug.serving import make_server
    except Exception:
        print('\nERROR: werkzeug no disponible. Asegúrate de tener Flask instalado y ejecuta `pip install -r requirements.txt`.')
        traceback.print_exc()
        return 4

    flask_app = appmod.create_app()
    server = make_server(HOST, PORT, flask_app)
    thread = threading.Thread(target=server.serve_forever)
    thread.daemon = True
    print(f'Arrancando server de prueba en http://{HOST}:{PORT} ...')
    thread.start()
    time.sleep(1)

    import requests

    results = []

    # test 1: /api/most-common-titles
    try:
        url = f'http://{HOST}:{PORT}/api/most-common-titles'
        print('\nLlamando', url)
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        data = r.json()
        results.append(('most_common', True, f'Got {len(data)} items'))
        print('OK: /api/most-common-titles respondió con', len(data), 'items')
    except Exception as e:
        results.append(('most_common', False, str(e)))
        print('ERROR en /api/most-common-titles:')
        traceback.print_exc()

    # test 2: /api/most-common-titles?include_summaries=1 (limitado)
    try:
        url2 = f'http://{HOST}:{PORT}/api/most-common-titles?include_summaries=1&top=3'
        print('\nLlamando', url2)
        r2 = requests.get(url2, timeout=30)
        r2.raise_for_status()
        d2 = r2.json()
        results.append(('most_common_with_summaries', True, f'Got {len(d2)} items'))
        print('OK: /api/most-common-titles?include_summaries=1 respondió con', len(d2), 'items')
        for i, it in enumerate(d2):
            s = it.get('summary')
            print(f" Item {i+1}: title={it.get('title')}, count={it.get('count')}, link={it.get('link')}, summary_len={len(s) if s else 0}")
    except Exception as e:
        results.append(('most_common_with_summaries', False, str(e)))
        print('ERROR en /api/most-common-titles?include_summaries=1:')
        traceback.print_exc()

    # test 3: /api/summary on example.com
    try:
        sample_url = 'https://example.com'
        url3 = f'http://{HOST}:{PORT}/api/summary?url={quote_plus(sample_url)}'
        print('\nLlamando', url3)
        r3 = requests.get(url3, timeout=20)
        r3.raise_for_status()
        d3 = r3.json()
        results.append(('summary_example', True, f"summary_len={len(d3.get('summary',''))}"))
        print('OK: /api/summary responded, summary length:', len(d3.get('summary','')))
    except Exception as e:
        results.append(('summary_example', False, str(e)))
        print('ERROR en /api/summary:')
        traceback.print_exc()

    # test 4: /api/openai-usage (if exists)
    try:
        url4 = f'http://{HOST}:{PORT}/api/openai-usage?lines=5'
        print('\nLlamando', url4)
        r4 = requests.get(url4, timeout=10)
        if r4.status_code == 200:
            try:
                d4 = r4.json()
                results.append(('openai_usage', True, f"total_estimated={d4.get('total_estimated_usd')}"))
                print('OK: /api/openai-usage returned total_estimated_usd=', d4.get('total_estimated_usd'))
            except Exception:
                results.append(('openai_usage', False, 'invalid json'))
                print('OK but invalid json from /api/openai-usage')
        else:
            results.append(('openai_usage', False, f'status {r4.status_code}'))
            print('No disponible /api/openai-usage (status:', r4.status_code, ')')
    except Exception as e:
        results.append(('openai_usage', False, str(e)))
        print('ERROR en /api/openai-usage (puede ser normal si no hay registros):')
        traceback.print_exc()

    # resumen
    print('\n--- RESUMEN DE CHECKS ---')
    ok = True
    for name, passed, info in results:
        print(f'{name}:', 'OK' if passed else 'FAIL', '-', info)
        if not passed:
            ok = False

    # apagar server
    try:
        print('\nDeteniendo server de prueba...')
        server.shutdown()
        thread.join(timeout=5)
    except Exception:
        pass

    if ok:
        print('\nTODAS las comprobaciones pasaron (o al menos las llamadas principales funcionaron).')
        return 0
    else:
        print('\nAlgunas comprobaciones fallaron. Revisa los mensajes arriba.')
        return 5


if __name__ == '__main__':
    rc = main()
    sys.exit(rc)
