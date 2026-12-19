"""Allow only the published desktop packages and compute runtime."""
from http.client import HTTPConnection, HTTPException as TransportError
from urllib.parse import urlsplit
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

router = APIRouter()
PACKAGES = frozenset(('RingAvity-win32-x64.zip','RingAvity-darwin-arm64.zip','RingAvity-linux-x64.tar.gz',
                     'ringavity-runtime-docker-1.0.0-cu124.tar.zst'))

@router.api_route('/api/v1/downloads/{name}', methods=['GET','HEAD'])
def download(request: Request, name: str):
    if name not in PACKAGES:
        raise HTTPException(404)
    headers = {'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'}
    if request.url.hostname not in ('ringavity.org', 'www.ringavity.org'):
        return RedirectResponse('https://ringavity.org/api/v1/downloads/'+name,302,headers=headers)
    connection = HTTPConnection('127.0.0.1',18766,timeout=14)
    try:
        connection.request('HEAD','/'+name)
        response = connection.getresponse()
        location = response.getheader('Location','')
        dest = urlsplit(location)
        if (response.status == 302 and dest.scheme == 'https' and not dest.username
            and dest.port in (None,443) and (dest.hostname or '').endswith(('.aliyunfile.com','.aliyunpds.com'))):
            return RedirectResponse(location,302,headers=headers)
    except (OSError, TransportError, ValueError):
        pass
    finally:
        connection.close()
    raise HTTPException(503, 'Download temporarily unavailable', headers={**headers,'Retry-After':'30'})
