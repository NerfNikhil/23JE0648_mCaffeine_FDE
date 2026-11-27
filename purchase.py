"""Digital PO extraction and server-side validation."""
import re
import subprocess
from datetime import datetime, date
from decimal import Decimal, InvalidOperation

FIELDS = ('number', 'date', 'vendor', 'total')
COLUMNS = ('sku', 'description', 'quantity', 'price', 'amount')
MONEY = r'(?:(?:₹|Rs\.?|INR)\s*)?[\d,]+(?:\.\d{1,2})?'

def decimal(s):
    s = re.sub(r'^(?:₹|Rs\.?|INR)\s*', '', str(s).strip(), flags=re.I)
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?', s) or len(s) > 18:
        raise ValueError
    return Decimal(s.replace(',', ''))

def blank():
    return dict.fromkeys(FIELDS, '') | {'lines': []}

def extract(pdf):
    result = subprocess.run(['pdftotext', '-f', '1', '-l', '100', '-layout', '-', '-'],
                            input=pdf, capture_output=True, timeout=12)
    if result.returncode:
        raise ValueError('This PDF cannot be opened. Upload an unlocked PDF.')
    text = result.stdout.decode('utf-8', 'replace')
    def lookup(pattern):
        match = re.search(pattern, text, re.I | re.M)
        return match.group(1).strip() if match else ''
    number = lookup(r'(?:Purchase Order No\.?|PO Number|Order No\.?|P\.O\.\s*#)\s*:\s*([^\s]+)')
    vendor = lookup(r'^Vendor\s*:[ \t]*(.+?)(?:\s{2,}|$)')
    if not (number or vendor):
        return blank(), 'manual'
    rawdate = lookup(r'(?:PO Date|Order Date)\s*:\s*([\w./ -]+)')
    day = ''
    for fmt in ('%d-%m-%Y','%d/%m/%Y','%d.%m.%Y','%d %b %Y'):
        try:
            day = datetime.strptime(rawdate, fmt).date().isoformat()
            break
        except ValueError:
            continue
    total = lookup(r'(?:PO TOTAL|Grand Total)\s*:\s*(' + MONEY + ')')
    rows = []
    in_table = False
    for line in text.splitlines():
        if re.search(r'\bSKU\s+Description', line, re.I):
            in_table = True
            continue
        if re.search(r'(?:PO TOTAL|Grand Total|^Terms:)', line, re.I):
            in_table = False
        if not in_table or not line.strip():
            continue
        parts = re.split(r'\s{2,}', line.strip())
        if len(parts) == 5:
            rows.append(dict(zip(COLUMNS, parts)))
        elif len(parts) == 1 and rows and line.startswith(' '):
            rows[-1]['description'] += ' ' + parts[0]
        else:
            # An ambiguous row requires explicit manual review of the entire table.
            rows = []
            break
    return {'number':number.upper(), 'vendor':vendor, 'date':day, 'total':total,'lines':rows}, 'text_layer'

def validate(data):
    errors = {}
    for key in FIELDS:
        if not data[key]:
            errors[key] = 'Required.'
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',data['date']):
            raise ValueError
        date.fromisoformat(data['date'])
    except ValueError:
        errors['date'] = 'Enter a valid date.'
    def positive(value, key):
        try:
            n = decimal(value)
            if n <= 0:
                raise ValueError
            return n
        except (ValueError, InvalidOperation):
            errors[key] = 'Enter a positive number with up to two decimal places.'
    total = positive(data['total'], 'total')
    amounts = []
    for i, row in enumerate(data['lines']):
        prefix = f'{i}.'
        for key in ('sku','description'):
            if not row[key]:
                errors[prefix+key] = 'Required.'
        qty, price, amount = [positive(row[k], prefix+k) for k in ('quantity','price','amount')]
        if amount is not None:
            amounts.append(amount)
        if all(v is not None for v in (qty,price,amount)) and abs(qty*price-amount)>1:
            errors[prefix+'amount'] = 'Quantity × unit price differs from the line amount by more than ₹1.'
    if amounts and len(amounts)==len(data['lines']) and total is not None and abs(sum(amounts)-total)>1:
        errors['total'] = f'Line items add up to ₹{sum(amounts):,.2f}. Correct the difference before submitting.'
    return errors

def stored(data):
    """Serialize valid currency as integer paise, keeping unfinished draft inputs editable."""
    import json
    def paise(value):
        try:
            return int(decimal(value)*100)
        except ValueError:
            return value
    return json.dumps(data | {'total':paise(data['total']), 'lines':[
        row | {k:paise(row[k]) for k in ('price','amount')} for row in data['lines']
    ]})

def restored(raw):
    import json
    data = json.loads(raw)
    def rupees(value):
        return f'{Decimal(value)/100:.2f}' if isinstance(value,int) else value
    data['total'] = rupees(data['total'])
    for row in data['lines']:
        for k in ('price','amount'):
            row[k] = rupees(row[k])
    return data
