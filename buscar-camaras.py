"""Busca en los canales de YouTube de cada cámara (catalogo.js) las transmisiones en vivo y actualiza camaras.json.

Los dueños reinician sus transmisiones y cada reinicio tiene un ID de YouTube nuevo: con un ID fijo, la cámara
se pierde. Esto lo corre GitHub Actions (.github/workflows/buscar-camaras.yml) y la página lee el JSON.
Solo usa la biblioteca estándar de Python.

Uso:  python buscar-camaras.py [camaras.json]
"""
import json
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone

CATALOGO = 'catalogo.js'


def leer_catalogo():
    """Cada cámara se reconoce por su canal y por palabras del título (sin tildes ni mayúsculas). Una cámara nueva
    se agrega solo en catalogo.js."""
    with open(CATALOGO, encoding='utf-8') as f:
        texto = f.read()
    lista = re.sub(r',(\s*[\]}])', r'\1', texto[texto.index('['):texto.rindex(']') + 1])    # el navegador acepta una coma de más
    return json.loads(lista)


CABECERAS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
    'Accept-Language': 'es-419,es;q=0.9',
    'Cookie': 'CONSENT=YES+1; SOCS=CAI',
}


def bajar(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=CABECERAS), timeout=10) as r:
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


def videos_del_canal(canal):
    """[(id, título, en_vivo)] de la pestaña En vivo y la portada del canal, los más nuevos primero."""
    videos, vistos = [], set()
    for pagina in ('streams', 'featured'):
        try:
            html = bajar(f'https://www.youtube.com/channel/{canal}/{pagina}')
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
        print(f'{canal} /{pagina}: {len(lista)} videos, {sum(v[2] for v in lista)} en vivo')
        for v in lista:
            if v[0] not in vistos:
                vistos.add(v[0])
                videos.append(v)
        if any(v[2] for v in videos):       # ya están los vivos: una consulta menos
            break
    return videos


def main():
    ruta = sys.argv[1] if len(sys.argv) > 1 else 'camaras.json'
    try:
        with open(ruta, encoding='utf-8') as f:
            anterior = json.load(f)
    except (OSError, ValueError):
        anterior = {}
    ids = dict(anterior.get('ids', {}))

    camaras = leer_catalogo()
    encontradas, sin_leer = {}, set()
    for canal in dict.fromkeys(c['canal'] for c in camaras):
        videos = videos_del_canal(canal)
        if not videos:                      # YouTube no contestó por este canal: sus cámaras quedan como estaban
            sin_leer.add(canal)
        vivos = [(vid, normal(t), t) for vid, t, vivo in videos if vivo]
        usados = set()
        for cam in (c for c in camaras if c['canal'] == canal):
            clave = cam['clave']
            todas = [normal(p) for p in cam.get('palabras', [])]
            palabras, sin = [p for p in todas if p[0] != '-'], [p[1:] for p in todas if p[0] == '-']   # "-cam 2": que NO diga cam 2
            # el ID de antes, si sigue en vivo; si no, el primero cuyo título coincide. Sin palabras: canal de una sola cámara
            posibles = [v for v in vivos if v[0] not in usados and (not palabras or any(p in v[1] for p in palabras))
                        and not any(p in v[1] for p in sin)]
            posibles.sort(key=lambda v: v[0] != ids.get(clave))
            if posibles:
                vid, _, titulo = posibles[0]
                usados.add(vid)
                encontradas[clave] = vid
                print(f'  {clave}: {vid}  ({titulo})')
        time.sleep(1)

    for cam in camaras:
        clave = cam['clave']
        if clave in encontradas:
            ids[clave] = encontradas[clave]
        else:
            ids.setdefault(clave, cam['id'])
            print(f'{clave}: no está en vivo ahora, se deja el último ID ({ids[clave]})')
    ids = {c['clave']: ids[c['clave']] for c in camaras}      # las que se sacaron del catálogo, afuera

    if not encontradas:
        print('No se encontró ninguna transmisión (¿YouTube bloqueó la consulta?): no se cambia nada.')
        return

    antes = anterior.get('en_vivo', [])
    siguen = {c['clave'] for c in camaras if c['canal'] in sin_leer and c['clave'] in antes}
    nuevo = {
        'ids': ids,
        'en_vivo': sorted(siguen | set(encontradas)),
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
