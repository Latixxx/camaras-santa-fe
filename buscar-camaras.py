"""Busca en el canal de I-Net Servicios de Red las transmisiones en vivo de cada cámara y actualiza camaras.json.

I-Net reinicia sus transmisiones y cada reinicio tiene un ID de YouTube nuevo: con un ID fijo, la cámara
se pierde. Esto lo corre GitHub Actions cada 10 minutos (.github/workflows/buscar-camaras.yml) y la
página lee el JSON. Solo usa la biblioteca estándar de Python.

Uso:  python buscar-camaras.py [camaras.json]
"""
import json
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timezone

CANAL = 'UCnfZpiyy_ZZgltQ8Ew9BMEQ'   # youtube.com/@i-net

# Cada cámara se reconoce por palabras del título de la transmisión (sin tildes ni mayúsculas).
# Para sumar una cámara nueva de I-Net: agregar una línea acá y otra en la lista CAMARAS de camaras.html.
CAMARAS = {
    'aristobulo': ['aristobulo'],
    'belgrano':   ['vecinal belgrano', 'boneo'],
    'troncos':    ['los troncos', 'gorriti'],
}

CABECERAS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
    'Accept-Language': 'es-419,es;q=0.9',
    'Cookie': 'CONSENT=YES+1; SOCS=CAI',
}


def bajar(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=CABECERAS), timeout=30) as r:
        return r.read().decode('utf-8', 'replace')


def normal(texto):
    t = unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', t)


def _recorrer(o, salida):
    """Junta (id, título, en_vivo) de los videos de la página del canal (formato nuevo y viejo de YouTube)."""
    if isinstance(o, dict):
        if 'lockupViewModel' in o:
            v = o['lockupViewModel']
            vid = v.get('contentId')
            titulo = v.get('metadata', {}).get('lockupMetadataViewModel', {}).get('title', {}).get('content', '')
            if vid:
                salida.append((vid, titulo, 'BADGE_STYLE_LIVE' in json.dumps(v)))
        elif 'videoRenderer' in o:
            v = o['videoRenderer']
            titulo = ''.join(r.get('text', '') for r in v.get('title', {}).get('runs', []))
            s = json.dumps(v)
            if v.get('videoId'):
                salida.append((v['videoId'], titulo, '"style": "LIVE"' in s or 'LIVE_NOW' in s))
        for x in o.values():
            _recorrer(x, salida)
    elif isinstance(o, list):
        for x in o:
            _recorrer(x, salida)


def videos_del_canal():
    """[(id, título, en_vivo)] de la pestaña En vivo y la portada del canal, los más nuevos primero."""
    videos, vistos = [], set()
    for pagina in ('streams', 'featured'):
        try:
            html = bajar(f'https://www.youtube.com/channel/{CANAL}/{pagina}')
        except Exception as e:  # noqa: BLE001
            print(f'no se pudo leer /{pagina}: {e}')
            continue
        m = re.search(r'ytInitialData"?\]?\s*=\s*', html)
        try:
            datos, _ = json.JSONDecoder().raw_decode(html, m.end()) if m else (None, 0)
        except ValueError:
            datos = None
        if not datos:
            print(f'/{pagina}: YouTube no devolvió la lista ({len(html)} bytes)')
            continue
        lista = []
        _recorrer(datos, lista)
        print(f'/{pagina}: {len(lista)} videos, {sum(v[2] for v in lista)} en vivo')
        for v in lista:
            if v[0] not in vistos:
                vistos.add(v[0])
                videos.append(v)
    return videos


def main():
    ruta = sys.argv[1] if len(sys.argv) > 1 else 'camaras.json'
    try:
        with open(ruta, encoding='utf-8') as f:
            anterior = json.load(f)
    except (OSError, ValueError):
        anterior = {}
    ids = dict(anterior.get('ids', {}))

    encontradas = {}
    for vid, titulo_original, vivo in videos_del_canal():
        if not vivo:
            continue
        titulo = normal(titulo_original)
        for clave, palabras in CAMARAS.items():
            if clave not in encontradas and any(p in titulo for p in palabras):
                encontradas[clave] = vid
                print(f'{clave}: {vid}  ({titulo_original})')
                break

    for clave in CAMARAS:
        if clave in encontradas:
            ids[clave] = encontradas[clave]
        else:
            print(f'{clave}: no está en vivo ahora, se deja el último ID ({ids.get(clave)})')

    if not encontradas:
        print('No se encontró ninguna transmisión (¿YouTube bloqueó la consulta?): no se cambia nada.')
        return

    nuevo = {
        'ids': ids,
        'en_vivo': sorted(encontradas),
        'revisado': datetime.now(timezone.utc).strftime('%Y-%m-%d'),  # un cambio por día como máximo: mantiene vivo el cron
    }
    if nuevo != anterior:
        with open(ruta, 'w', encoding='utf-8') as f:
            json.dump(nuevo, f, ensure_ascii=False, indent=2)
            f.write('\n')
        print('camaras.json actualizado')
    else:
        print('sin cambios')


if __name__ == '__main__':
    main()
