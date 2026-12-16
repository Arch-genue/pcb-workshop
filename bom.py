"""Read EasyEDA PCB BOM tables. No unit guessing or designator inference."""
import csv
import io
import re
from collections import defaultdict

ALIASES={
    'ref':('Designator','Designators','Ref','Reference','RefDes','Позиция','Обозначение','Поз. обозначение','位号'),
    'value':('Value','Номинал','Значение','参数值','值'),
    'name':('Name','Наименование','名称'),
    'comment':('Comment','Комментарий','备注'),
    'footprint':('Footprint','Package','Корпус','Посадочное место','封装'),
    'manufacturer':('Manufacturer','Производитель','制造商'),
    'mpn':('Manufacturer Part','Manufacturer Part Number','MPN','Артикул производителя','制造商编号'),
    'supplier':('Supplier','Поставщик','供应商'),
    'sku':('Supplier Part','Supplier Part Number','LCSC Part #','LCSC','Артикул поставщика','供应商编号'),
    'datasheet':('Datasheet','Data Sheet','数据手册'),
    'description':('Description','Описание','描述'),
    'dnp':('DNP','DNI','Do not populate','Не устанавливать'),
    'include':('Add into BOM','Include in BOM','Добавить в BOM')
}


def clean(value):
    text=str(value).strip() if value is not None else ''
    return '' if text.startswith('={') or text in ('-', 'N/A') else text


def normalize(row):
    fields={str(k).strip().lower():clean(v) for k,v in row.items()}
    result={}
    for key,names in ALIASES.items():
        for name in (key,*names):
            value=fields.get(name.lower())
            if value:
                result[key]=value
                break
    return result


def read_csv(data):
    if len(data)>8_000_000:raise ValueError('BOM больше 8 МБ')
    if data.startswith((b'\xff\xfe',b'\xfe\xff')):text=data.decode('utf-16')
    else:
        try:text=data.decode('utf-8-sig')
        except UnicodeDecodeError:text=data.decode('cp1251')
    text=text.strip()
    if not text:raise ValueError('Пустая BOM')
    for delimiter in ('\t',';',','):
        reader=csv.reader(io.StringIO(text),delimiter=delimiter)
        header=next(reader,[])
        if 'ref' in normalize(dict.fromkeys(header,'x')):break
    else:raise ValueError('Нет колонки Designator / Обозначение')
    parts={}
    for values in reader:
        if not any(values):continue
        row=dict(zip(header,values))
        refs=normalize(row).get('ref','')
        for ref in re.split(r'[,;\s]+',refs):
            if not ref:continue
            if ref in parts:raise ValueError(f'Повтор в BOM — {ref}')
            parts[ref]=row
    if not parts:raise ValueError('Нет обозначений в BOM')
    return parts


def part(raw,row=None):
    properties=raw.get('properties') or {}
    fields=normalize(properties)
    fields.update(normalize(raw))
    source=normalize(row or {})
    fields.update(source)
    fields.pop('ref',None)
    fields['excluded']=fields.get('include','').casefold() in ('0','false','no','нет','否') or fields.get('dnp','').casefold() in ('1','true','yes','да','是','dnp','dni')
    fields['extra']={**properties,**(row or {})}
    return fields


def title(item):
    return next((item[k] for k in ('value','comment','mpn','name','sku') if item.get(k)),'Без номинала')


def group_key(ref,item):
    # Unknown packages or nominal values must never silently become interchangeable.
    key=tuple(item.get(k,'') for k in ('value','comment','footprint','manufacturer','mpn','supplier','sku','excluded'))
    specs={'tolerance','voltage rating','rated voltage','voltage','power(watts)','power',
           'voltage-supply(max)','temperature coefficient','dielectric','type',
           'допуск','напряжение','рабочее напряжение','мощность','диэлектрик'}
    ratings=tuple(sorted((k.strip().casefold(),clean(v)) for k,v in item.get('extra',{}).items()
                         if k.strip().casefold() in specs and clean(v)))
    name=item.get('name','') if not any(item.get(k) for k in ('value','comment','mpn','sku')) else ''
    unique=ref if not item.get('footprint') or title(item)=='Без номинала' else ''
    return key+(ratings,name,unique)


def conflicts(parts):
    values=defaultdict(set)
    for item in parts.values():
        if item.get('mpn') and item.get('value') and not item['excluded']:
            values[item['mpn']].add(item['value'])
    return {mpn for mpn,items in values.items() if len(items)>1}
