"""Generate a sitemap from the public, unfiltered Mozello catalogue."""
from html.parser import HTMLParser
from pathlib import Path
import os, re, time, urllib.request, urllib.error, xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit, quote, urlunsplit

HOST = 'www.habaitvehamatana.co.il'
CATALOG = 'https://' + HOST + '/page-1/'
PRODUCT = re.compile(r'^/page-1/(?:params/category/[0-9]+/)?item/[^?#]+$')
NS = 'http://www.sitemaps.org/schemas/sitemap/0.9'

def normalize(href, base=CATALOG):
    p = urlsplit(urljoin(base, href.strip()))
    if p.scheme != 'https' or p.netloc != HOST or not PRODUCT.fullmatch(p.path):
        return None
    if re.search(r'%(?![0-9a-fA-F]{2})|[\\\x00-\x1f]', p.path):
        raise ValueError('Invalid path')
    path = quote(p.path, safe='/%-._~')
    return urlunsplit(('https', HOST, path, '', ''))

class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.canonical, self.indexable, self.heading = set(), set(), True, False
        self.more = False

    def handle_starttag(self, tag, attrs):
        a = {k:(v or '').strip() for k,v in attrs}
        rel = a.get('rel','').lower().split()
        href = a.get('href','')
        if tag == 'a' and href:
            link = normalize(href)
            if link:
                self.links.add(link)
        if tag in ('a','link') and 'next' in rel:
            self.more = True
        if tag == 'link' and 'canonical' in rel and href:
            self.canonical.add(href)
        if tag == 'meta' and a.get('name','').lower() in ('robots','googlebot'):
            self.indexable &= not blocked(a.get('content',''))
        if tag == 'h1':
            self.heading = True

def blocked(value):
    return bool(re.search(r'\b(noindex|none)\b',value,re.I))

class StoreOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl != CATALOG and not normalize(newurl):
            raise ValueError('Unexpected redirect from store')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

client = urllib.request.build_opener(StoreOnly)
def read(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={'User-Agent':'Habaitvehamatana-Sitemap/1.0'})
            with client.open(req, timeout=15) as response:
                if response.status != 200 or response.headers.get_content_type() != 'text/html':
                    raise ValueError('Unexpected response at '+url)
                raw = response.read(5000001)
                if len(raw)>5000000 or b'</html>' not in raw.lower():
                    raise ValueError('Incomplete or oversized page at '+url)
                page = Page()
                page.feed(raw.decode('utf-8-sig'))
                page.close()
                page.indexable &= not blocked(','.join(response.headers.get_all('X-Robots-Tag',[])))
                return response.url, page
        except urllib.error.HTTPError as e:
            if e.code not in (429,500,502,503,504) or attempt == 2:
                raise
        except (TimeoutError,urllib.error.URLError):
            if attempt == 2:
                raise
        time.sleep(5*(attempt+1))

def collect(fetch=read, delay=0.5):
    url, catalog = fetch(CATALOG)
    links = catalog.links
    if url != CATALOG or catalog.more or not 90 <= len(links) <= 500:
        raise ValueError('Check for pagination or an unexpected catalogue size: '+str(len(links)))
    result = set()
    for link in sorted(links):
        if delay:
            time.sleep(delay)
        actual,page = fetch(link)
        if not page.heading or not normalize(actual) or len(page.canonical)>1:
            raise ValueError('Unexpected product page: '+link)
        if not page.indexable:
            print('Excluded noindex',link)
            continue
        target = normalize(next(iter(page.canonical),actual),actual)
        if not target or target not in links:
            raise ValueError('Review canonical URL for '+link)
        if target != link:
            print('Excluded alternate',link)
            continue
        result.add(target)
    if len(result) < max(90,0.9*len(links)):
        raise ValueError('Too few indexable product URLs')
    print('Catalogue links:',len(links),'Sitemap URLs:',len(result))
    return result

def publish(urls, out, token=''):
    if token and not re.fullmatch('[a-zA-Z0-9_-]{8,256}',token):
        raise ValueError('Use only the content value from Google verification')
    out.mkdir(exist_ok=True)
    root=ET.Element('urlset',xmlns=NS)
    for loc in sorted(urls):
        if normalize(loc)!=loc or len(loc)>=2048:
            raise ValueError('Invalid product URL')
        ET.SubElement(ET.SubElement(root,'url'),'loc').text=loc
    ET.indent(root)
    xml=ET.tostring(root, encoding='utf-8', xml_declaration=True)
    if [e.text for e in ET.fromstring(xml).iter('{'+NS+'}loc')]!=sorted(urls):
        raise ValueError('Failed XML validation')
    (out/'sitemap-products.xml').write_bytes(xml+b'\n')
    (out/'sitemap-products.txt').write_bytes(('\n'.join(sorted(urls)) + '\n').encode('utf-8'))
    meta = f'<meta name="google-site-verification" content="{token}">' if token else ''
    html = ('<!doctype html><html dir="rtl" lang="he"><meta charset="utf-8">'
            '<meta name="robots" content="noindex,follow">'+meta+
            '<title>מפת מוצרים | הבית והמתנה</title><h1>מפת המוצרים של הבית והמתנה</h1>'
            f'<a href="sitemap-products.xml">מפת XML של {len(urls)} עמודי מוצר</a></html>')
    (out/'index.html').write_text(html,encoding='utf-8')

if __name__=='__main__':
    publish(collect(),Path('public'),os.environ.get('GSC_TOKEN','').strip())
