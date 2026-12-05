"""Evidence-first extraction. No scalar coercion or inferred electrical semantics."""
import re
from pathlib import Path
from .common import APIError

TOPIC = re.compile(r'\b(?:voltage|current|frequency|clock|memory|flash|sram|ram|temperature|resolution|bandwidth|gain|noise|accuracy|supply|power|package|channels?|sampling|sample rate|conversion|input|output|interface|ethernet|data rate|transfer rates?|poe|humidity|ports?|operating|quiescent|standby|shutdown|offset|slew|capacitance|resistance)\b', re.I)
VALUE = re.compile(r'(?<![A-Za-z])[±+−-]?\d+(?:\.\d+)?\s*(?:(?:to|[-–~])\s*[±+−-]?\d+(?:\.\d+)?\s*)?(?:[pnumkMGµμ]?V|[pnumkµμ]?A|[kMG]?Hz|[mµμ]?s|[mµμ]?W|[kKM]?bytes?|[kKM]?bits?|[kKM]?B|[°⁰]\s*[CF]|bits?|dB|ppm|%|[kM]?SPS|[kM]?bps|[pnumµμ]?F|Ω)(?![A-Za-z])', re.I)
PACKAGE = re.compile(r'\b(?:LQFP|QFN|SOIC|MSOP|TSSOP|BGA|WLCSP|UFBGA|VFQFPN|UFQFPN|SOT)[- ]?\d*\b', re.I)
EXCLUDE = re.compile(r'\b(?:figure\s+\d+|table\s+\d+|table of contents|list of tables|revision history|document revision|copyright|ordering information)\b',re.I)
MODEL = re.compile(r'\b(?:STM32[A-Z0-9xX-]+|GD32[A-Z0-9xX-]+|ESP(?:32|82|86)[A-Z0-9_-]*|AD(?:[A-Z]{0,4})\d[A-Z0-9/-]*|MCP\d[A-Z0-9/-]*|MIC\d[A-Z0-9/-]*|PIC\d[A-Z0-9/-]*|(?:PDS?|HV|USB|USX|ZL|CN|MX)[-]?\d[A-Z0-9/-]*)\b',re.I)


def page_lines(page):
    """Keep each actual PDF line and its coordinates, rather than inventing table cells."""
    result=[]
    for block in page.get_text('dict',flags=__import__('pymupdf').TEXTFLAGS_DICT & ~__import__('pymupdf').TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines',[]):
            s=''.join(span['text'] for span in line['spans']).strip()
            if s: result.append((s,list(line['bbox'])))
    return result


def table_excerpts(lines, page_no):
    structured = standard_table_excerpts(lines, page_no)
    if structured is not None:
        return structured
    # Group co-linear PDF text fragments. Only operate below a visible numeric table header.
    rows=[]
    for text,box in sorted(lines,key=lambda x:(round(x[1][1]/3),x[1][0])):
        if rows and abs(rows[-1][0][1][1]-box[1])<3:
            rows[-1].append((text,box))
        else: rows.append([(text,box)])
    header=None;header_cells=[];found=[]
    for row_index,cells in enumerate(rows):
        cells.sort(key=lambda x:x[1][0]);raw=' | '.join(t for t,_ in cells)
        if sum(bool(re.fullmatch(r'(?:Min|Typ|Max|Minimum|Typical|Maximum|Unit|Units|Rating|Ratings|Feature|Description)\.?',t.strip(),re.I)) for t,_ in cells)>=2:
            header=raw;header_cells=cells.copy();header_context='\n'.join(' | '.join(t for t,_ in rr) for rr in rows[max(0,row_index-3):row_index+1]);continue
        if header is None or len(cells)<2 or len(raw)>2000:continue
        label=cells[0][0]
        if re.match(r'^\d',label):continue
        if not TOPIC.search(raw) and not re.fullmatch(r'(?:V|I|f|T)[A-Za-z0-9_ ]{1,15}',label):continue
        if not any(re.match(r'^[≤≥<>±+−–-]?\s*\d',t) for t,_ in cells[1:]):continue
        if EXCLUDE.search(raw):continue
        box=[min(b[0] for _,b in cells),min(b[1] for _,b in cells),max(b[2] for _,b in cells),max(b[3] for _,b in cells)]
        found.append({'label':label[:250],'value_text':raw,'unit_text':None,'min_text':None,'typ_text':None,'max_text':None,'conditions_text':None,'applicability_text':None,'kind':'table_row','review_status':'pending','source':{'page':page_no,'bbox':box,'snippet':raw,'context':('Header context: '+header_context+'\nNearby rows: '+'\n'.join(' | '.join(t for t,_ in rr) for rr in rows[max(0,row_index-1):row_index+3]))[:3000],'table_headers':[{'text':t,'bbox':b} for t,b in header_cells],'table_cells':[{'text':t,'bbox':b} for t,b in cells]}})
    return found


def standard_table_excerpts(lines, page_no):
    """Retain complete logical rows of explicitly headed specification tables.

    Blank Min/Typ/Max cells stay blank. Indented grade rows and conditions
    remain attached to their parent parameter; no numeric interpretation.
    """
    rows = []
    for text, box in sorted(lines, key=lambda x:(round(x[1][1]/3),x[1][0])):
        if rows and abs(rows[-1][0][1][1]-box[1])<3:
            rows[-1].append((text,box))
        else:
            rows.append([(text,box)])
    def is_header(cells):
        labels={t.lower().strip() for t,_ in cells}
        return 'unit' in labels and bool({'min','typ','max'} & labels) and bool({'parameter','description'} & labels)
    header_index = next((i for i,r in enumerate(rows) if is_header(r)), None)
    if header_index is None:
        return None
    headers = sorted(rows[header_index], key=lambda x:x[1][0])
    names = [t.strip() for t,_ in headers]
    def context_before(index):
        # Adjacent previous-table values are not conditions for the new table.
        result=[]
        for r in rows[max(0,index-3):index]:
            text=' | '.join(t for t,_ in r)
            if len(r)>1 and any(re.search(r'\d',t) for t,_ in r):
                continue
            if re.match(r'^Table\s+\d',text,re.I) or re.search(r'\b(?:VS|VDD|VCC|TA|TJ|TAMB|VCM|VO)\s*=|unless otherwise',text,re.I) or (text.isupper() and not re.search(r'\d',text)):
                result.append(text)
        return '\n'.join(result)
    page_context = context_before(header_index)
    groups = []; current = None; active = True
    for row_index,cells in enumerate(rows[header_index+1:],header_index+1):
        if is_header(cells):
            headers=sorted(cells,key=lambda x:x[1][0])
            names=[t.strip() for t,_ in headers]
            page_context=context_before(row_index)
            current=None
            active=True
            continue
        header_words={t.strip().lower() for t,_ in cells}
        if len(header_words & {'symbol','parameter','description','conditions','unit','min','typ','max'})>=2:
            # An unsupported/multi-tier header starts a different table. Do not
            # apply the previous table's numeric columns to memory addresses.
            current=None
            active=False
            continue
        if not active:
            continue
        values = {n:[] for n in names}
        for text,box in cells:
            if box[0] < headers[0][1][0]-10:
                continue
            col = max((i for i,(_,hb) in enumerate(headers) if box[0]>=hb[0]-4), default=0)
            # Numeric headings can be centred over right-aligned values.
            numeric_cols=[i for i,(n,_) in enumerate(headers) if n.lower() in ('min','typ','max','unit')]
            first_numeric=min(headers[i][1][0] for i in numeric_cols)
            if box[0]>=first_numeric-25:
                centre=(box[0]+box[2])/2
                col=min(numeric_cols,key=lambda i:abs(centre-(headers[i][1][0]+headers[i][1][2])/2))
            else:
                text_cols=[i for i in range(len(headers)) if i not in numeric_cols]
                centre=(box[0]+box[2])/2
                col=min(text_cols,key=lambda i:abs(centre-(headers[i][1][0]+headers[i][1][2])/2))
            values[names[col]].append(text)
        fields = {k:' '.join(v) for k,v in values.items()}
        label = fields.get('Parameter','').strip()
        has_value = any(re.search(r'\d',fields.get(n,'')) for n in ['Min','Typ','Max'])
        if label.lower() in ('parameter','symbol','description','conditions','unit'):
            current=None
            continue
        if not label and current is None and has_value and fields.get('Description'):
            label=fields['Description']
        if label.lower() in ('parameter','symbol','description','conditions','unit'):
            current=None
            continue
        if label and (label.isupper() or EXCLUDE.search(label)) and not has_value:
            current = None
            continue
        if label and not re.match(r'^[A-Z]\s+Grade\b',label,re.I):
            current = {'label':label,'rows':[],'cells':[], 'headers':headers.copy(), 'context':page_context, 'names':names.copy()}
            groups.append(current)
        if current is None:
            continue
        # Footers outside table columns are not parameter continuations.
        if not has_value and any('Page ' in t or 'Rev.' in t for t,_ in cells):
            current = None
            continue
        current['rows'].append(fields)
        current['cells'].extend(cells)
    found = []
    for group in groups:
        if not any(re.search(r'\d',r.get(n,'')) for r in group['rows'] for n in ['Min','Typ','Max']):
            continue
        cells = group['cells']
        raw = '\n'.join(' | '.join(f'{k}: {v}' for k,v in r.items() if v) for r in group['rows'])
        snippet = '\n'.join(t for t,_ in cells)
        context = group['context']+'\n'+' | '.join(group['names'])
        found.append({'label':group['label'][:240],
            'value_text':(context+'\n'+raw)[:4000], 'kind':'table_row', 'review_status':'pending',
            'source':{'page':page_no,'bbox':[min(b[0] for _,b in cells),min(b[1] for _,b in cells),max(b[2] for _,b in cells),max(b[3] for _,b in cells)],
                      'snippet':snippet,'context':context,
                      'table_headers':[{'text':t,'bbox':b} for t,b in group['headers']],
                      'table_cells':[{'text':t,'bbox':b} for t,b in cells]}})
    return found


def extract_pdf(path, original_filename=None, catalog=None, identity_only=False):
    import pymupdf
    specs=[]; skipped=[]; text_pages=0; seen=set(); total_chars=0
    with pymupdf.open(path) as doc:
        if doc.needs_pass: raise APIError('Password-protected PDF; provide an unlocked copy')
        if len(doc)>2500: raise APIError('PDF exceeds 2500-page processing budget')
        identity_text='\n'.join(doc[i].get_text() for i in range(min(3,len(doc))))
        manufacturer = 'Unverified manufacturer'
        if catalog is not None:
            matched = catalog.manufacturer(identity_text)
            if matched:
                manufacturer = matched['name']
        candidates=list(dict.fromkeys(m.group(0) for m in MODEL.finditer(identity_text)))
        # This is a document-level draft, not an assertion of a single orderable part.
        model=candidates[0] if candidates else Path(original_filename or path).stem[:100]
        def field(label):
            match = re.search(r'^[ \t]*(?:' + label + r')[ \t]*[:：][ \t]*([^\r\n]+)', identity_text, re.I | re.M)
            return match.group(1).strip()[:100] if match else None
        manufacturer_field = field('manufacturer|vendor|brand')
        if manufacturer_field:
            matched = catalog.manufacturer(manufacturer_field) if catalog is not None else None
            manufacturer = matched['name'] if matched else manufacturer_field
        model = field(r'model|model number|part number|part no\.?|mpn|ordering code|order code|device name|product name|型号|料号') or model
        category = field('category|component type')
        if category and catalog is not None:
            matched = catalog.category(category)
            if matched:
                category = matched['name']
        if not category:
            # Leave category empty; the reviewer selects it from the DB dictionary.
            category = None
        package = field('package')
        if identity_only:
            return {
                'model': model,
                'manufacturer': manufacturer,
                'category': category,
                'package': package,
                'parameters': [],
                'specifications': [],
                'document_identity': {
                    'kind': 'document_family',
                    'model_candidates': candidates[:100],
                    'verified': False,
                },
                'coverage': {
                    'total_pages': len(doc),
                    'text_pages_scanned': 0,
                    'pages_without_usable_text': [],
                    'all_pages_scanned': False,
                },
                'warnings': [
                    'Identity is a document/family draft; confirm manufacturer and applicable part numbers before publication.'
                ],
            }
        for pi,page in enumerate(doc):
            lines=page_lines(page)
            chars=sum(len(s) for s,_ in lines); total_chars+=chars
            if total_chars>20000000: raise APIError('PDF exceeds text processing budget')
            if chars<40: skipped.append(pi+1);continue
            text_pages+=1
            if any(re.fullmatch(r'(?:table of )?contents|list of (?:tables|figures)',t.strip(),re.I) for t,_ in lines[:12]) or sum('....' in t for t,_ in lines)>=5:continue
            from .feature_specs import feature_excerpts
            specs.extend(feature_excerpts(page,pi+1))
            specs.extend(table_excerpts(lines,pi+1))
            # Feature prose: preserve continuation lines until the next bullet/paragraph boundary.
            for j,(line,box) in enumerate(lines):
                if not TOPIC.search(line) and not PACKAGE.search(line):continue
                if EXCLUDE.search(line) or len(line)>450:continue
                chosen=[(line,box)]
                for nxt,nb in lines[j+1:j+3]:
                    if nb[1]<chosen[-1][1][1] or nb[1]-chosen[-1][1][3]>12 or abs(nb[0]-box[0])>45:break
                    if re.match(r'^[•●▪]',nxt):break
                    if TOPIC.search(nxt) and VALUE.search(nxt):break
                    if VALUE.search('\n'.join(x[0] for x in chosen)):break
                    chosen.append((nxt,nb))
                raw='\n'.join(x[0] for x in chosen)
                if not VALUE.search(raw) and not PACKAGE.search(raw):continue
                if not re.search(r'\d',raw):continue
                # Do not accept lone graph labels / generic axis units.
                explicit = re.fullmatch(r'\s*([A-Za-z][A-Za-z ()/._-]{1,70})\s*[:：]\s*(.+)', raw)
                if not explicit and (len(raw)<12 or len(re.findall(r'[A-Za-z]{3,}',raw))<2):continue
                key=(pi+1,raw)
                if key in seen:continue
                seen.add(key)
                bbox=[min(b[0] for _,b in chosen),min(b[1] for _,b in chosen),max(b[2] for _,b in chosen),max(b[3] for _,b in chosen)]
                specs.append({'label':line[:250],'value_text':raw,'unit_text':None,'min_text':None,'typ_text':None,'max_text':None,'conditions_text':None,'applicability_text':None,'kind':'verbatim_excerpt','review_status':'pending','source':{'page':pi+1,'bbox':bbox,'snippet':raw,'context':'\n'.join(s for s,_ in lines[max(0,j-2):j+4])[:3000]}})
                if explicit:
                    specs[-1]['label'] = explicit.group(1).strip()
                    specs[-1]['value_text'] = explicit.group(2).strip()
        page_count=len(doc)
    # Drop exact duplicate evidence only; preserve different pages, units and conditions.
    unique={}
    for spec in specs:
        if spec['label'].strip().lower() in {'parameter','symbol','description','conditions','test conditions','min','typ','max','unit','units'}:
            continue
        unique.setdefault((spec['source']['page'],spec['value_text']),spec)
    specs=list(unique.values())
    if not specs:raise APIError('No evidence-backed specification excerpts found; OCR or manual review required')
    if len(specs)>5000:raise APIError('More than 5000 specification excerpts; split document into sections')
    return {'model':model,'manufacturer':manufacturer,'category':category,'package':package,'parameters':[], 'specifications':specs,'document_identity':{'kind':'document_family','model_candidates':candidates[:100],'verified':False},'coverage':{'total_pages':page_count,'text_pages_scanned':text_pages,'pages_without_usable_text':skipped,'all_pages_scanned':True},'warnings':['Verbatim candidates require review; no scalar values or variant assignments inferred.','Identity is a document/family draft; confirm manufacturer and applicable part numbers before publication.']}


def normalize_specifications(records):
    if not isinstance(records,list) or len(records)>5000:raise APIError('specifications must be a list of at most 5000 records')
    out=[]
    for r in records:
        if not isinstance(r,dict):raise APIError('Invalid specification')
        clean={}
        for key,limit in [('label',250),('value_text',4000),('unit_text',100),('min_text',500),('typ_text',500),('max_text',500),('conditions_text',2000),('applicability_text',1000)]:
            value=r.get(key)
            if value is not None and (not isinstance(value,str) or len(value)>limit):raise APIError('Invalid specification '+key)
            clean[key]=value
        if not clean['label'] or not clean['value_text']:raise APIError('Specification needs label and verbatim value_text')
        source=r.get('source',{})
        if not isinstance(source,dict):raise APIError('Invalid specification source')
        page=source.get('page')
        if isinstance(page,bool) or not isinstance(page,int) or page<1:raise APIError('Specification source needs a positive page')
        snippet=source.get('snippet')
        if not isinstance(snippet,str) or not snippet or len(snippet)>4000:raise APIError('Specification needs source evidence')
        box=source.get('bbox')
        if box is not None:
            import math
            if not isinstance(box,list) or len(box)!=4 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in box):raise APIError('Invalid evidence bbox')
        context=source.get('context','')
        if not isinstance(context,str) or len(context)>3000:raise APIError('Invalid evidence context')
        clean.update(kind='table_row' if r.get('kind')=='table_row' else 'verbatim_excerpt',review_status='pending',source={'page':page,'snippet':snippet,'bbox':box,'context':context})
        origin=source.get('task_id')
        if origin is not None:
            if isinstance(origin,bool) or not isinstance(origin,int) or origin<1:raise APIError('Invalid source task_id')
            clean['source']['task_id']=origin
        for key in ('table_headers','table_cells'):
            cells=source.get(key,[])
            if not isinstance(cells,list) or len(cells)>100:raise APIError('Invalid table evidence')
            for cell in cells:
                if not isinstance(cell,dict) or not isinstance(cell.get('text'),str) or len(cell['text'])>2000:raise APIError('Invalid table cell')
                b=cell.get('bbox')
                import math
                if not isinstance(b,list) or len(b)!=4 or any(isinstance(x,bool) or not isinstance(x,(float,int)) or not math.isfinite(x) for x in b):raise APIError('Invalid cell coordinates')
            clean['source'][key]=cells
        out.append(clean)
    return out
