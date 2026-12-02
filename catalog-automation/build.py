from pathlib import Path
import os,zlib
from categories import product_order
import json,sys,collections,math,io
from PIL import Image,ImageOps
from reportlab.lib.utils import ImageReader
sys.path.insert(0,str(Path(__file__).resolve().parent))
from generate_catalog import Catalog,ASSETS,PHOTOS,money,label,DARK,PALE,HOT,MID,INK,MUTED,LINE
from reportlab.pdfgen import canvas
from reportlab import rl_config
rl_config.useA85=False
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
from xml.sax.saxutils import escape
R=Path(__file__).resolve().parent
FRAME_STROKE='#E6C6D1'
FRAME_SHADOW='#F1E8EB'
NEWS_LIMIT=6
SOURCE=Path(__import__('os').environ.get('CATALOG_WORKDIR',str(R/'work'))) 
P=json.loads((SOURCE/'products.json').read_text());PH={x['id']:x['path'] for x in json.loads((SOURCE/'photo-quality.json').read_text())}
ORDER=['Combos','Rostro','Preparación y fijación','Ojos y cejas','Labios','Skincare','Brochas y esponjas','Cuidado corporal','Cabello','Uñas','Accesorios']
ORDER=[c for c in ORDER if any(p['category']==c for p in P)]+sorted({p['category'] for p in P}-set(ORDER))
_families=collections.OrderedDict()
for p in sorted(P,key=lambda x:(ORDER.index(x['category']),product_order(x))):
 _families.setdefault((p['category'],p['name'].upper(),p['brand'].upper()),[]).append(p)
source_order={p['sku']:i for i,p in enumerate(P)}
def addition_order(product):
 # ByFly utiliza SKU consecutivos; el número es más estable que el orden
 # visual de la hoja si alguien ordena o filtra sus filas. Si no hay sufijo
 # numérico, se usa la posición original de la fila como respaldo.
 match=__import__('re').search(r'(\d+)$',product['sku'])
 return int(match.group(1)) if match else source_order[product['sku']]
# En la hoja, algunos tonos del mismo producto están escritos con nombres distintos ("GLOSS X FRESA",
# "GLOSS X COCO") y comparten la misma foto. Antes cada uno ocupaba su propia página con la foto repetida.
# Se unen en una sola ficha cuando coinciden la categoría, la marca y la foto de portada, y sus nombres
# empiezan con las mismas palabras. El título es la parte común y el resto del nombre se muestra como tono.
# Si los nombres no tienen palabras en común, no se unen (se conservan como estaban).
def _cover_photo(family):
 return (family[0].get('family_images') or [None])[0]
def _common_words(names):
 words=[n.upper().split() for n in names];common=0
 for parts in zip(*words):
  if len(set(parts))!=1:break
  common+=1
 return common
_TONE_WORDS={'TONO','TONOS','COLOR','COLORES','REF','REFERENCIA','N°','NO','NRO','NUM','#','-','DE','EN'}
def merge_same_photo(families):
 groups=collections.OrderedDict()
 for key,family in families.items():
  photo=_cover_photo(family)
  groups.setdefault((key[0],key[2],photo) if photo else ('solo',)+key,[]).append(family)
 merged=collections.OrderedDict()
 for gkey,fams in groups.items():
  names=list(dict.fromkeys(f[0]['name'].strip() for f in fams))
  n=_common_words(names) if len(fams)>1 else 0
  # "SOMBRA TONO 1" / "SOMBRA TONO 2": la palabra "TONO" va con el tono, no en el título.
  while n>1 and fams[0][0]['name'].split()[n-1].upper().strip('.:') in _TONE_WORDS:n-=1
  if len(fams)==1 or n==0:
   for f in fams:merged[(gkey,f[0]['name'].upper())]=f
   continue
  title=' '.join(fams[0][0]['name'].split()[:n])
  family=[]
  for f in fams:
   for q in f:
    rest=label(' '.join(q['name'].split()[n:]).strip());tone=(q.get('tone') or '').strip()
    if rest and tone and rest.upper()!=tone.upper() and rest.upper() not in tone.upper():q['_tone']=rest+' · '+tone
    else:q['_tone']=tone or rest
    q['_display_name']=title
    family.append(q)
  merged[gkey]=family
 return merged
_families=merge_same_photo(_families)
def shown_name(p):return p.get('_display_name') or p['name']
def shown_tone(q,family):
 tone=q.get('_tone',q['tone']) or ('Sin tono indicado' if len(family)>1 else 'Única')
 return tone[:-2] if tone.endswith('.0') else tone
# ---------------------------------------------------------------------------------------------------------
# Una sola página por producto. Se prueban tamaños de tabla de más cómodo a más compacto y se usa el primero
# en el que todo cabe: (columnas, alto de fila, letra del tono[, letra del precio]). La primera opción es el
# diseño de siempre y solo se usa en familias pequeñas, así esas fichas no cambian.
# Si el producto tiene fotos distintas por tono, primero se muestran esas fotos (con el nombre del tono) y
# debajo la lista completa de tonos. Si ni lo más compacto cabe, se usa la foto única; y solo como último
# recurso se reparte en páginas de continuación, como antes (se avisa en el registro).
TABLE_SAME=[(1,21,15),(1,18,13),(2,18,12),(2,15,10.5),(2,13,9),(3,13,8.5),(4,12,7.5)]
TABLE_DIFF=[(1,40,15,14),(1,32,12,11),(2,30,11,9.5),(2,25,9.5,8.5),(3,24,8.5,7.5),(4,20,7.5,6.5)]
MIN_TABLE_FONT=6.5
PAGE_W,PAGE_H=560,700
CONTENT_X,CONTENT_W=28,PAGE_W-56
MIN_THUMB=52
SMALL_THUMB=40
READABLE_FONT=9
THUMB_GAP=8
def title_height(p):
 para=Paragraph(escape(str(label(shown_name(p)))).replace('\n','<br/>'),ParagraphStyle('t',fontName='Karma-Medium',fontSize=24,leading=24*1.12))
 return para.wrap(CONTENT_W,PAGE_H)[1]
def tone_gallery(f):
 groups=collections.OrderedDict()
 for q in f:
  path=PH.get(q.get('tone_image') or '')
  if path:groups.setdefault(path,[]).append(q)
 return list(groups.items()) if len(groups)>=2 else []
def thumb_label_height(s):return 13 if s>=70 else 11
def best_grid(m,W,H,gap=THUMB_GAP):
 best=None
 for cols in range(1,min(m,10)+1):
  rows=math.ceil(m/cols)
  sw=(W-(cols-1)*gap)/cols
  s=min(sw,250)
  for _ in range(2):
   s=min(s,(H-rows*thumb_label_height(s)-(rows-1)*gap)/rows)
  if s<=0:continue
  if best is None or s>best['s']+0.5:best={'cols':cols,'rows':rows,'s':s}
 return best
def price_line(q):
 return 'Detal '+(money(q['retail']) if q['retail'] else 'Consultar')+' · Mayor '+(money(q['wholesale']) if q['wholesale'] else 'Consultar')
def cell_metrics(cols,fs):
 # Ancho de cada columna y espacio disponible para el nombre del tono (se descuenta el estado y el SKU invisible).
 cw=(CONTENT_W-(cols-1)*16)/cols;status_fs=min(11,fs+1);hidden=4 if cols>2 else 6
 sku_w=pdfmetrics.stringWidth('SKU-00000','Arsenal-Regular',hidden)+8
 tone_w=cw-pdfmetrics.stringWidth('Disponible','Arsenal-Bold',status_fs)-sku_w-6
 return cw,status_fs,hidden,tone_w
def table_is_legible(f,cfg,same):
 # En varias columnas, cada tono debe caer completo en su celda con letra de al menos 6,5 pt; si no, se prueba
 # la siguiente opción. Así nunca se monta un nombre sobre el estado.
 cols=cfg[0]
 if cols==1:return True
 cw,_,_,tone_w=cell_metrics(cols,cfg[2])
 if any(pdfmetrics.stringWidth(shown_tone(q,f),'Arsenal-Regular',MIN_TABLE_FONT)>tone_w for q in f):return False
 if not same and any(pdfmetrics.stringWidth(price_line(q),'Arsenal-Bold',MIN_TABLE_FONT)>cw for q in f):return False
 return True
def layout_plan(f,allow_gallery=True):
 n=len(f);same=len({(q['retail'],q['wholesale']) for q in f})==1
 gallery_top=PAGE_H-85-13-title_height(f[0])-12
 photos=tone_gallery(f) if allow_gallery else []
 configs=TABLE_SAME if same else TABLE_DIFF
 # Con fotos de tonos se prioriza que la lista se lea bien (letra de 9 pt o más) antes que el tamaño de las
 # miniaturas: primero miniaturas normales, luego más pequeñas, y solo al final letra más pequeña.
 if photos:passes=[(READABLE_FONT,MIN_THUMB),(READABLE_FONT,SMALL_THUMB),(0,SMALL_THUMB)]
 else:passes=[(0,None)]
 for min_font,min_thumb in passes:
  plan=_try_configs(f,configs,same,n,gallery_top,photos,min_font,min_thumb)
  if plan:return plan
 if photos:return layout_plan(f,allow_gallery=False)
 return None
def _try_configs(f,configs,same,n,gallery_top,photos,min_font,min_thumb):
 for i,cfg in enumerate(configs):
  if cfg[2]<min_font:continue
  if i==0 and n>(8 if same else 6):continue
  cols=cfg[0]
  if cols>1 and n<=cols:continue
  if not table_is_legible(f,cfg,same):continue
  rows=math.ceil(n/cols);table_h=24+rows*cfg[1];price_h=62 if same else 15
  base=73 if i==0 else 52
  gy=base+table_h+price_h+21;gh=gallery_top-gy
  plan={'same':same,'config':cfg,'level':i,'rows':rows,'gy':gy,'gh':gh,'photos':photos,'grid':None}
  if photos:
   grid=best_grid(len(photos),CONTENT_W-20,gh-20)
   if grid and grid['s']>=min_thumb:plan['grid']=grid;return plan
  elif gh>=(150 if i==0 else 110):return plan
 return None
F=[];_recent_families=[];FALLBACKS=[]
for family in _families.values():
 plan=layout_plan(family)
 if plan:
  if tone_gallery(family) and not plan['photos']:FALLBACKS.append(('sin miniaturas de tonos',family[0]['sku'],len(family)))
  for q in family:q['_layout']=plan
  chunks=[family]
 else:
  FALLBACKS.append(('en varias páginas',family[0]['sku'],len(family)))
  chunks=[family[i:i+6] for i in range(0,len(family),6)]
  for part in chunks:
   part_plan=layout_plan(part,allow_gallery=False)
   if part is chunks[0] and part_plan is None:raise ValueError(('La ficha no cabe ni en varias páginas',family[0]['sku']))
   for q in part:q['_layout']=part_plan
 for part_index,chunk in enumerate(chunks):
  for q in chunk:
   q['_family_part']=part_index+1
   q['_family_parts']=len(chunks)
   q['_family_continuation']=part_index>0
  F.append(chunk)
 # La hoja se procesa respetando el orden de sus filas. Las últimas familias
 # añadidas al final de la hoja se muestran primero en Novedades, incluso si
 # la columna "Nuevo" no está marcada.
 last_added=max(addition_order(q) for q in family)
 _recent_families.append((last_added,family))
NEW=[family for _,family in sorted(_recent_families,key=lambda item:item[0],reverse=True)[:NEWS_LIMIT]]
NEWS_SKUS={q['sku'] for family in NEW for q in family}
class Edition(Catalog):
 def __init__(self,path):
  self.desktop=False;self.w,self.h=(560,700)
  self.c=canvas.Canvas(str(path),pagesize=(self.w,self.h),pageCompression=1)
  self.c.setTitle('ByFly Makeup | Catálogo digital');self.c.setAuthor('ByFly Makeup')
  self.c.setViewerPreference('FitWindow','true')
  # setPageLayout() escribe /SinglePage como nombre PDF. Asignar el texto directamente
  # (Catalog.PageLayout='SinglePage') genera "/PageLayout SinglePage", sin barra: MuPDF y poppler lo
  # toleran, pero Adobe y varios visores móviles consideran el archivo dañado.
  self.c.setPageSize((self.w,self.h));self.c._doc.Catalog.setPageLayout('SinglePage')
  self.page=0;self.products=P;self.photos=PH;self.groups=F;self.reader_cache={};self.qa=[];self.date=__import__('datetime').datetime.now(__import__('zoneinfo').ZoneInfo('America/Bogota')).strftime('%d/%m/%Y')
  self.newpages=max(1,math.ceil(len(NEW)/6));self.first=1+self.newpages+3+1
  self.starts={cat:next(i+self.first for i,f in enumerate(F) if f[0]['category']==cat) for cat in ORDER}
 def start(self,key=None,title=None):
  self.page+=1;self.c.setFillColor(HexColor('#FFFDFC'));self.c.rect(0,0,self.w,self.h,fill=1,stroke=0)
  if key:
   self.c.bookmarkPage(key)
   if title:self.c.addOutlineEntry(title,key,0,False)
 def footer(self):
  w=self.w;self.rule(33,28,w-56)
  self.text(28,17,'BYFLY MAKEUP · '+self.date,8,color=MUTED)
  self.text(w-28,17,str(self.page).zfill(2),9,'Arsenal-Bold',DARK,'right')
  self.text(w-160,17,'Índice',9,color=DARK);self.c.linkRect('','index',(w-166,8,w-119,29),thickness=0)
  self.text(w-108,17,'Novedades',9,color=DARK);self.c.linkRect('','news',(w-112,8,w-48,29),thickness=0)
  self.c.showPage()
 def img(self,path,x,y,w,h,cover=False,r=0,max_px=1200):
  if not path:return
  # Marco uniforme para todas las fotografías: sombra muy suave, fondo blanco,
  # borde rosa empolvado y esquinas redondeadas. La foto se mantiene en modo
  # contain (sin recorte ni deformación) y con margen interior.
  self.c.saveState()
  radius=min(11,max(2,min(w,h)*0.09))
  self.c.setFillColor(HexColor(FRAME_SHADOW))
  self.c.roundRect(x+1.4,y-1.4,w,h,radius,fill=1,stroke=0)
  self.c.setFillColor(HexColor('#FFFFFF'))
  self.c.setStrokeColor(HexColor(FRAME_STROKE))
  self.c.setLineWidth(0.85)
  self.c.roundRect(x,y,w,h,radius,fill=1,stroke=1)
  pad=min(5,max(1.5,min(w,h)*0.045))
  ix,iy,iw,ih=x+pad,y+pad,w-2*pad,h-2*pad
  if iw<=0 or ih<=0:
   self.c.restoreState();return
  key=path if max_px==1200 else (path,max_px)
  if key not in self.reader_cache:
   source=Image.open(path)
   # Mobile-friendly PDF: 1200 px is sufficient for the 560 pt page layout,
   # while quality 82 noticeably reduces transfer size on slower mobile networks.
   # Las miniaturas de tonos usan menos píxeles (max_px) para no inflar el PDF.
   if source.mode not in ('RGB','L'):source=source.convert('RGB')
   buf=io.BytesIO();source.thumbnail((max_px,max_px),Image.Resampling.LANCZOS);source.save(buf,format='JPEG',quality=82,optimize=True,subsampling=2);buf.seek(0)
   reader=ImageReader(buf);self.reader_cache[key]=(reader,source.size)
  reader,(iw0,ih0)=self.reader_cache[key];scale=min(iw/iw0,ih/ih0);dw,dh=iw0*scale,ih0*scale
  draw_x,draw_y=ix+(iw-dw)/2,iy+(ih-dh)/2
  clip=self.c.beginPath();clip.roundRect(ix,iy,iw,ih,max(1,radius-pad))
  self.c.clipPath(clip,stroke=0)
  self.c.drawImage(reader,draw_x,draw_y,dw,dh,mask='auto')
  self.c.restoreState()
 def brand(self,x,y,w=116):
  # Native PDF colorization: keep the official PNG alpha mask unchanged.
  path=str(ASSETS/'logo-pdf.png');self.c.drawImage(path,x,y,w,w*1776/4858,mask='auto')
  if not getattr(self,'logo_colored',False):
   from reportlab.pdfbase.pdfdoc import PDFImageXObject
   size=Image.open(path).size;rgb=bytes.fromhex(DARK.lstrip('#'))
   for obj in self.c._doc.idToObject.values():
    if isinstance(obj,PDFImageXObject) and obj.colorSpace=='DeviceRGB' and (obj.width,obj.height)==size and getattr(obj,'smask',None):
     obj.streamContent=zlib.compress(rgb*(obj.width*obj.height));obj._filters=('FlateDecode',)
   self.logo_colored=True
 def hidden_sku(self,x,y,sku,size=8):
  # Modo de texto 3 = invisible (como la capa de texto de un PDF escaneado). La cliente no lo ve, pero la
  # verificación automática y el buscador del lector (Ctrl+F "SKU-00123") lo siguen encontrando.
  # saveState/restoreState y el regreso al modo 0 evitan que el resto del texto de la página quede invisible.
  self.c.saveState()
  t=self.c.beginText(x,y);t.setTextRenderMode(3);t.setFont('Arsenal-Regular',size);t.textOut(sku);t.setTextRenderMode(0)
  self.c.drawText(t);self.c.restoreState()
 def emoji(self,name,x,y,size=23):
  self.c.drawImage(str(ASSETS/('emoji-'+name+'.png')),x,y,size,size,mask='auto')
 def head(self,title,subtitle=''):
  self.brand(28,self.h-63,120);self.text(self.w-28,self.h-38,title.upper(),10,'Arsenal-Bold',DARK,'right')
  if subtitle:self.text(28,self.h-85,subtitle,11,color=MUTED)
 def small(self,x,y,w,text,dest=None,url=None):
  self.box(x,y,w,28,DARK,r=7);self.text(x+w/2,y+9,text,10,'Arsenal-Bold','#FFFFFF','center')
  if dest:self.c.linkRect('',dest,(x,y,x+w,y+28),thickness=0)
  if url:self.c.linkURL(url,(x,y,x+w,y+28),thickness=0)
 def cover(self):
  self.start('cover','Portada');w,h=self.w,self.h
  self.box(0,0,w,h,PALE,r=0);self.brand(w/2-110,h-115,220)
  self.text(w/2,h-145,'CATÁLOGO · DETAL + MAYORISTA',11,'Arsenal-Bold',DARK,'center')
  if os.environ.get('CATALOG_PREVIEW'):self.text(w/2,h-166,'VISTA PREVIA DE DISEÑO · selección de productos',9,color=MUTED,align='center')
  self.text(w/2,h-221,'Ser tú.',58,'Karma-Medium',DARK,'center')
  self.text(w/2,h-253,'Aprender y mejorar para transformarte a ti misma.',16,'Karma-Regular',DARK,'center')
  picks=[]
  for needle in ['BASE ANI-K','GLOSS MIMOSA XL','RUBOR AURA']:
   f=next((f for f in F if any(needle==q['name'] for q in f) and f[0]['family_images']),None)
   if f:picks.append(PH[f[0]['family_images'][0]])
  for i,path in enumerate(picks):self.img(path,28+i*173,163,159,238,r=12)
  self.text(w/2,129,'Belleza para cada versión de ti.',17,'Karma-Regular',DARK,'center')
  self.small(95,68,180,'Explorar la colección','index');self.small(289,68,175,'Ver novedades','news')
  self.footer()
 def news(self):
  for block in range(self.newpages):
   self.start('news' if block==0 else f'news{block}', 'Novedades' if block==0 else None);self.head('Novedades',f'Los productos añadidos más recientemente · {block+1}/{self.newpages}')
   self.text(28,self.h-126,'Lo nuevo, para ti.',30,'Karma-Medium',DARK)
   count=len(NEW[block*6:(block+1)*6]);
   if not count:
    self.para(28,480,'Pronto encontrarás novedades aquí. Explora la colección desde el índice.',self.w-56,20);self.footer();continue
   cols=min(count,3 if self.desktop else 2);rows=math.ceil(count/cols);gap=15;cw=(self.w-56-gap*(cols-1))/cols
   top=self.h-152;ch=(top-88-gap*(rows-1))/rows
   for i,f in enumerate(NEW[block*6:(block+1)*6]):
    col=i%cols;row=i//cols;x=28+col*(cw+gap);y=top-(row+1)*ch-row*gap;p=f[0]
    self.box(x,y,cw,ch,'#FEEBEE',r=10)
    paths=self.group_photos(f)
    photo_h=ch-62
    if paths:self.img(paths[0],x+6,y+58,cw-12,photo_h-6,r=7)
    self.text(x+9,y+43,p['brand'],9,'Arsenal-Bold',DARK)
    self.para(x+9,y+33,label(shown_name(p)),cw-18,10,'Arsenal-Regular',INK,12)
    self.c.linkRect('','product-'+p['sku'],(x,y,x+cw,y+ch),thickness=0)
   self.text(28,53,'Toca una imagen para ir a su ficha.',10,color=MUTED)
   if block+1<self.newpages:self.small(self.w-122,75,94,'Más novedades',f'news{block+1}')
   self.footer()
 def info(self):
  self.start('how','Cómo comprar');self.head('Cómo comprar')
  self.text(28,self.h-125,'Elige. Anota. Escríbenos.',30,'Karma-Medium',DARK)
  cards=[('01 · Explora','Encuentra tus favoritos en el índice o las novedades. Los precios detal y mayorista están visibles para todos.'),('02 · Selecciona','Elige el producto, el tono y la cantidad. Los productos sin existencias aparecen como AGOTADO.'),('03 · Escríbenos','Envíanos tu lista por WhatsApp. Te ayudamos a confirmar disponibilidad y completar tu compra.')]
  top=520
  for title,body in cards:
   self.box(28,top-112,self.w-56,112,'#FFF3F6',stroke=LINE,r=10)
   self.text(44,top-28,title,19,'Karma-Medium',DARK)
   self.para(44,top-44,body,self.w-88,14,leading=19)
   top-=128
  self.small(28,77,124,'Dónde comprar','contact');self.footer()
 def policies(self):
  self.start('policies','Antes de comprar');self.head('Antes de comprar')
  self.text(28,575,'Condiciones de compra',30,'Karma-Medium',DARK)
  self.para(28,544,'Antes de pagar, confirma las condiciones de envío, medios de pago y reclamaciones con ByFly.',self.w-56,14,leading=19)
  items=[('truck','Envíos','Confirma cobertura, costo y plazo de entrega para tu destino.',80),('money','Pagos','Consulta los medios de pago habilitados y solicita la confirmación de tu pedido.',80),('returns','Cambios y reclamaciones','Consulta el procedimiento y las condiciones aplicables a tu compra.',80),('shopping','Compra mayorista','Compra mayorista a partir de $130.000. Tienes un mes para hacer compras desde una sola unidad.',100)]
  top=480
  for icon,title,body,height in items:
   bottom=top-height;self.box(28,bottom,self.w-56,height,'#FFF3F6',stroke=LINE,r=10)
   self.emoji(icon,42,top-35,23);self.text(77,top-28,title,17,'Arsenal-Bold',DARK)
   self.para(77,top-41,body,self.w-123,14,leading=19);top=bottom-12
  self.small(28,70,120,'Escríbenos','contact');self.footer()
 def index(self):
  self.start('index','Índice');self.head('La colección',f'{len(P)} referencias únicas · Precios en pesos colombianos')
  self.text(28,self.h-126,'Encuentra tus favoritos.',29,'Karma-Medium',DARK)
  cols=2 if self.desktop else 1;rh=71 if self.desktop else min(43,430/max(1,len(ORDER)));cw=(self.w-56-20*(cols-1))/cols
  for i,cat in enumerate(ORDER):
   col=i//6 if self.desktop else 0;row=i%6 if self.desktop else i;x=28+col*(cw+20);y=self.h-170-row*rh
   self.text(x,y,cat,18 if self.desktop else 16,'Karma-Medium',DARK)
   self.text(x+cw-6,y,str(self.starts[cat]),13,'Arsenal-Bold',DARK,'right');self.rule(y-12,x,cw)
   self.c.linkRect('','category-'+cat,(x,y-12,x+cw,y+23),thickness=0)
  self.footer()
 def product_continuation(self,f):
  """Render variant overflow without duplicating the family's product photo."""
  p=f[0];w,h=self.w,self.h;self.start('product-'+p['sku'])
  self.head(p['category'])
  x=28;tw=w-56
  self.text(x,h-106,p['brand'] or 'BYFLY MAKEUP',10,'Arsenal-Bold',DARK)
  tb=self.para(x,h-119,label(shown_name(p)),tw,24,'Karma-Medium',INK,27)
  note_y=tb-13
  part=p.get('_family_part',2);parts=p.get('_family_parts',2)
  self.text(x,note_y,f'Continuación de referencias {part} de {parts} · La imagen aparece en la primera ficha.',10,color=MUTED)
  y=note_y-27
  same=len(set((q['retail'],q['wholesale']) for q in f))==1
  if same:
   self.text(x,y,'PRECIO DETAL',9,'Arsenal-Bold',MUTED)
   self.text(x+tw/2,y,'PRECIO MAYORISTA',9,'Arsenal-Bold',MUTED)
   self.text(x,y-24,money(p['retail']) if p['retail']>0 else 'Consultar',21,'Arsenal-Bold',DARK)
   self.text(x+tw/2,y-24,money(p['wholesale']) if p['wholesale']>0 else 'Consultar',21,'Arsenal-Bold',DARK)
   y-=53
  else:
   self.text(x,y,'PRECIOS POR VARIANTE · COP',9,'Arsenal-Bold',DARK)
   y-=20
  self.text(x,y,'TONO / VARIANTE',9,'Arsenal-Bold',MUTED)
  self.text(w-28,y,'ESTADO',9,'Arsenal-Bold',MUTED,'right')
  y-=18
  for q in f:
   row_h=39 if same else 43
   bottom=y-row_h+4
   self.box(x,bottom,tw,row_h,'#FFF8FA',stroke=LINE,r=7)
   tone=shown_tone(q,f)
   maxwidth=tw-140
   fs=min(12,maxwidth/max(pdfmetrics.stringWidth(tone,'Arsenal-Regular',1),1))
   self.text(x+10,bottom+row_h-15,tone,fs,'Arsenal-Regular',INK)
   self.hidden_sku(x+10+pdfmetrics.stringWidth(tone,'Arsenal-Regular',fs)+10,bottom+row_h-15,q['sku'])
   self.text(w-38,bottom+row_h-15,'Disponible' if q['available'] else 'AGOTADO',10,'Arsenal-Bold',DARK if q['available'] else MUTED,'right')
   if not same:
    price_line='Detal '+(money(q['retail']) if q['retail']>0 else 'Consultar')+' · Mayorista '+(money(q['wholesale']) if q['wholesale']>0 else 'Consultar')
    self.text(x+10,bottom+8,price_line,9,'Arsenal-Regular',DARK)
   y=bottom-5
  if y<128:raise ValueError(f'Continuación de referencias invade CTA en página {self.page}: {y}')
  available=any(q['available'] for q in f)
  self.button(34,88,472,42,'Consultar por WhatsApp' if available else 'Preguntar por disponibilidad',url=self.whatsapp({**p,'name':shown_name(p)},shown_tone(p,f) if len(f)==1 else None),dark=available)
  self.text(270,69,'Precio y disponibilidad sujetos a confirmación al hacer el pedido.',10,color=MUTED,align='center')
  self.qa.append({'page':self.page,'skus':[q['sku'] for q in f],'category':p['category'],'image':False,'images_drawn':0,'continuation':True,'family_part':part,'family_parts':parts,'lowest_y':y,'image_height':0})
  self.footer()
 def fit_text(self,text,width,size,font='Arsenal-Regular',minimum=6):
  return max(minimum,min(size,width/max(pdfmetrics.stringWidth(text,font,1),1)))
 def tone_grid(self,f,plan,gx,gy,gw,gh):
  grid=plan['grid'];photos=plan['photos'];cols,rows,s=grid['cols'],grid['rows'],grid['s']
  lab=thumb_label_height(s);fs=9.5 if s>=70 else 8
  total_h=rows*(s+lab)+(rows-1)*THUMB_GAP
  top=gy+gh-(gh-total_h)/2
  for i,(path,tones) in enumerate(photos):
   row,col=divmod(i,cols)
   in_row=min(cols,len(photos)-row*cols)
   row_w=in_row*s+(in_row-1)*THUMB_GAP
   tx=gx+(gw-row_w)/2+col*(s+THUMB_GAP)
   ty=top-row*(s+lab+THUMB_GAP)-s
   self.img(path,tx,ty,s,s,r=8,max_px=int(min(1200,max(320,s*2.2))))
   name=' / '.join(shown_tone(q,f) for q in tones)
   available=any(q['available'] for q in tones)
   if not available:name+=' · agotado'
   size=self.fit_text(name,s,fs)
   while size<=6 and pdfmetrics.stringWidth(name,'Arsenal-Regular',6)>s and len(name)>4:name=name[:-2].rstrip()+'…'
   self.text(tx+s/2,ty-lab+3,name,size,'Arsenal-Regular',INK if available else MUTED,'center')
 def tone_rows(self,f,plan,x,y,tw):
  same=plan['same'];cfg=plan['config'];cols=cfg[0];rowh=cfg[1];fs=cfg[2];rows=plan['rows']
  if plan['level']==0 or cols==1 and same:
   # Diseño de siempre (una columna).
   for q in f:
    tone=shown_tone(q,f)
    tx=x;maxwidth=tw*.71
    size=min(fs,maxwidth/max(pdfmetrics.stringWidth(tone,'Arsenal-Regular',1),1))
    self.text(tx,y,tone,size,color=INK)
    # El SKU va invisible justo después del tono, en la misma línea, para que se lea como "tono SKU-00123".
    self.hidden_sku(tx+pdfmetrics.stringWidth(tone,'Arsenal-Regular',size)+10,y,q['sku'])
    self.text(x+tw,y,'Disponible' if q['available'] else 'AGOTADO',12 if fs>=15 else 11,'Arsenal-Bold',DARK if q['available'] else MUTED,'right')
    if not same:
     if plan['level']==0:
      self.text(x,y-18,'Detal '+(money(q['retail']) if q['retail'] else 'Consultar'),14,'Arsenal-Bold',DARK)
      self.text(x+tw*.5,y-18,'Mayor '+(money(q['wholesale']) if q['wholesale'] else 'Consultar'),14,'Arsenal-Bold',DARK)
     else:
      self.text(x,y-rowh*.47,'Detal '+(money(q['retail']) if q['retail'] else 'Consultar')+' · Mayor '+(money(q['wholesale']) if q['wholesale'] else 'Consultar'),cfg[3],'Arsenal-Bold',DARK)
    y-=rowh
   return y
  gap=16;cw,status_fs,hidden,tone_w=cell_metrics(cols,fs)
  for i,q in enumerate(f):
   col,row=divmod(i,rows)
   cx=x+col*(cw+gap);cy=y-row*rowh
   status='Disponible' if q['available'] else 'AGOTADO'
   tone=shown_tone(q,f)
   size=self.fit_text(tone,tone_w,fs,minimum=MIN_TABLE_FONT)
   self.text(cx,cy,tone,size,color=INK)
   self.hidden_sku(cx+pdfmetrics.stringWidth(tone,'Arsenal-Regular',size)+5,cy,q['sku'],hidden)
   self.text(cx+cw,cy,status,status_fs,'Arsenal-Bold',DARK if q['available'] else MUTED,'right')
   if not same:
    line=price_line(q)
    self.text(cx,cy-rowh*.47,line,self.fit_text(line,cw,cfg[3],'Arsenal-Bold',MIN_TABLE_FONT),'Arsenal-Bold',DARK)
  return y-rows*rowh
 def product(self,f):
  p=f[0]
  if p.get('_family_continuation',False):return self.product_continuation(f)
  w,h=self.w,self.h;self.start('product-'+p['sku'])
  if self.page==self.starts[p['category']]:self.c.bookmarkPage('category-'+p['category']);self.c.addOutlineEntry(p['category'],'category-'+p['category'],0,False)
  self.head(p['category'])
  plan=p['_layout']
  x,top,tw=28,h-85,w-56
  self.text(x,top,p['brand'] or 'BYFLY MAKEUP',10,'Arsenal-Bold',DARK)
  tags=[]
  if any(q['new'] or q['sku'] in NEWS_SKUS for q in f):tags.append('NOVEDAD')
  if p['imported']:tags.append('IMPORTADO')
  if tags:self.text(w-28,h-76,' · '.join(tags),9,'Arsenal-Bold',DARK,'right')
  size=24
  tb=self.para(x,top-13,label(shown_name(p)),tw,size,'Karma-Medium',INK,size*1.12)
  same=plan['same']
  gallery_top=tb-12;gy=plan['gy'];gx,gw,gh=28,w-56,gallery_top-gy;info_top=gy-17
  if abs(gh-plan['gh'])>0.5:raise ValueError(('Plan de página no coincide',p['sku'],gh,plan['gh']))
  if gh<(SMALL_THUMB if plan['grid'] else 110 if plan['level'] else 150):raise ValueError(('Photo space',p['sku'],gh))
  self.box(gx,gy,gw,gh,'#FEEBEE',r=12)
  paths=self.group_photos(f)
  if plan['grid']:
   self.tone_grid(f,plan,gx,gy,gw,gh);drawn=len(plan['photos'])
  elif not paths:
   self.img(str(ASSETS/'isotipo.png'),gx+gw/2-35,gy+gh/2,70,70)
   self.text(gx+gw/2,gy+gh/2-27,'Fotografía pendiente',13,color=MUTED,align='center');drawn=0
  else:
   # Keep product fully visible: contain, never crop or fabricate packaging.
   self.img(paths[0],gx+7,gy+7,gw-14,gh-14,r=8);drawn=1
  if not any(q['available'] for q in f):
   self.box(gx+12,gy+gh-32,83,21,DARK,r=6);self.text(gx+53,gy+gh-25,'AGOTADO',10,'Arsenal-Bold','#FFFFFF','center')
  y=info_top
  if same:
   half=tw/2
   for offset,t,price in [(0,'DETAL',p['retail']),(half,'MAYORISTA',p['wholesale'])]:
    self.text(x+offset,y,t,9,'Arsenal-Bold',MUTED);self.text(x+offset,y-26,money(price) if price>0 else 'Consultar',24,'Arsenal-Bold',DARK)
   y-=55
  else:self.text(x,y,'PRECIOS POR VARIANTE · COP',9,'Arsenal-Bold',DARK);y-=18
  cols=plan['config'][0]
  if cols==1:
   for xx,title in [(0,'TONO / VARIANTE'),(tw,'ESTADO')]:self.text(x+xx,y,title,10,'Arsenal-Bold',MUTED,'right' if xx==tw else 'left')
  else:
   cw=(tw-(cols-1)*16)/cols
   for c in range(cols):
    if c*plan['rows']>=len(f):break
    self.text(x+c*(cw+16),y,'TONO / VARIANTE',9,'Arsenal-Bold',MUTED);self.text(x+c*(cw+16)+cw,y,'ESTADO',9,'Arsenal-Bold',MUTED,'right')
  y-=20
  y=self.tone_rows(f,plan,x,y,tw)
  if y<54:raise ValueError(('Table overflow',p['sku'],y))
  if plan['grid']:self.text(gx,49,'Fotos de referencia por tono; confirma la disponibilidad en la lista.',9,color=MUTED)
  elif len(f)>1:self.text(gx,49,'Imagen de referencia de la familia; verifica el tono en la lista.',9,color=MUTED)
  self.qa.append({'page':self.page,'skus':[q['sku'] for q in f],'category':p['category'],'image':bool(drawn),'images_drawn':drawn,'continuation':False,'family_part':p.get('_family_part',1),'family_parts':p.get('_family_parts',1),'lowest_y':y,'image_height':gh,'layout_level':plan['level'],'columns':cols,'tone_photos':len(plan['photos']) if plan['grid'] else 0})
  self.footer()
 def closing(self):
  self.start('contact','Contacto');w,h=self.w,self.h;self.brand(w/2-110,h-145,220)
  self.text(w/2,487,'Tus favoritos, en un pedido.',29,'Karma-Medium',DARK,'center')
  self.para(54,452,'Envía tu lista con productos, tonos y cantidades. Te ayudamos a confirmar disponibilidad y a completar tu compra fácilmente.',w-108,17,leading=23)
  self.box(120,215,320,115,'#FFF3F6',stroke=LINE,r=12)
  self.text(140,304,'Escríbenos',18,'Karma-Medium',DARK)
  self.text(140,280,'WhatsApp · 314 739 7938',14,color=INK)
  self.small(140,232,152,'Abrir WhatsApp',url=self.whatsapp())
  self.box(120,78,320,115,'#FFF3F6',stroke=LINE,r=12)
  self.text(140,167,'Dónde comprar',18,'Karma-Medium',DARK)
  self.text(140,143,'byfly.com.co',16,'Arsenal-Bold',DARK)
  self.small(140,95,152,'Visitar página web',url='https://byfly.com.co/')
  self.footer()
 def build(self):
  self.cover();self.news();self.info();self.policies();self.index()
  for f in F:self.product(f)
  self.closing();self.c.save()

if __name__=='__main__':
 c=Edition(SOURCE/'ByFly_Catalogo.pdf');c.build()
 (SOURCE/'layout.json').write_text(json.dumps(c.qa,ensure_ascii=False))
 news_payload=[{'sku':family[0]['sku'],'name':family[0]['name'],'brand':family[0]['brand'],
                'last_added_sku':max(family,key=addition_order)['sku'],
                'skus':[q['sku'] for q in family]} for family in NEW]
 (SOURCE/'news.json').write_text(json.dumps(news_payload,ensure_ascii=False))
 for reason,sku,n in FALLBACKS:print(f'AVISO: la familia de {sku} ({n} tonos) quedó {reason} porque no cabe en una página.',flush=True)
 print(json.dumps({'pages':c.page,'references':len(P),'news_families':len(NEW),'latest_news_skus':[x['last_added_sku'] for x in news_payload], 'bytes':(SOURCE/'ByFly_Catalogo.pdf').stat().st_size}))
