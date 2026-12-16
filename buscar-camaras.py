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


def ids_del_canal():
    """IDs del canal en orden (los más nuevos primero): transmisiones y portada."""
    vistos = []
    for pagina in ('streams', 'featured'):
        try:
            html = bajar(f'https://www.youtube.com/channel/{CANAL}/{pagina}')
        except Exception as e:  # noqa: BLE001
            print(f'no se pudo leer /{pagina}: {e}')
            continue
        for vid in re.findall(r'"videoId":"([\w-]{11})"', html):
            if vid not in vistos:
                vistos.append(vid)
    return vistos


def datos_video(vid):
    html = bajar(f'https://www.youtube.com/watch?v={vid}')
    vivo = re.search(r'"isLiveNow":(true|false)', html)
    embebible = re.search(r'"playableInEmbed":(true|false)', html)
    titulo = re.search(r'"videoDetails":\{.*?"title":"((?:[^"\\]|\\.)*)"', html)
    return {
        'vivo': bool(vivo and vivo.group(1) == 'true'),
        'embebible': not embebible or embebible.group(1) == 'true',
        'titulo': json.loads(f'"{titulo.group(1)}"') if titulo else '',
    }


def main():
    ruta = sys.argv[1] if len(sys.argv) > 1 else 'camaras.json'
    try:
        with open(ruta, encoding='utf-8') as f:
            anterior = json.load(f)
    except (OSError, ValueError):
        anterior = {}
    ids = dict(anterior.get('ids', {}))

    encontradas = {}
    for vid in ids_del_canal()[:40]:
        if len(encontradas) == len(CAMARAS):
            break
        try:
            d = datos_video(vid)
        except Exception as e:  # noqa: BLE001
            print(f'{vid}: no se pudo leer ({e})')
            continue
        if not (d['vivo'] and d['embebible']):
            continue
        titulo = normal(d['titulo'])
        for clave, palabras in CAMARAS.items():
            if clave not in encontradas and any(p in titulo for p in palabras):
                encontradas[clave] = vid
                print(f'{clave}: {vid}  ({d["titulo"]})')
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
