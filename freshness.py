"""Evidence for quiet order books. Never extend a snapshot on a timer or ping."""
from email.utils import parsedate_to_datetime
import time


def response_date(headers):
    try:
        stamp = parsedate_to_datetime(headers['Date']).timestamp()
        if int(headers.get('Age', '0')) != 0 or headers.get('CF-Cache-Status','').upper() in ('HIT','STALE','UPDATING'):
            return None
        return stamp if -2 <= time.time()-stamp <= 5 else None
    except (ValueError,TypeError,KeyError,OverflowError):
        return None


def depth(book):
    def levels(side):
        return sorted((float(x['price']),float(x['size'])) for x in book[side])
    return levels('asks'),levels('bids')


def checked(pair, previous, start, now):
    """Only REST results carry a response date. Preserve original exchange timestamps."""
    if not pair or len(pair)!=2 or not 0 <= now-start <= 5:
        return pair
    prior,old=previous
    if not old or len(old)!=2 or not 1 <= start-prior <= 15:
        return pair
    for b,a in zip(pair,old):
        date,prev=b.get('_date'),a.get('_date')
        if not (date and prev and start-2 <= date <= now+2 and prior-2 <= prev <= prior+7 and date>prev):
            return pair
        if not 0 < float(a['timestamp']) <= float(b['timestamp']) <= (now+3)*1000:
            return pair
        if any(a.get(k)!=b.get(k) for k in ('asset_id','market','tick_size','min_order_size')):
            return pair
        if depth(a)!=depth(b):
            return pair
    return [dict(b,_checked=start) for b in pair]


def timestamp(pair):
    return min(float(b['timestamp']) for b in pair)/1000 if pair else 0


def select(stream,http,now):
    if not http:
        return stream
    if stream and any(float(s['timestamp'])>float(h['timestamp']) for s,h in zip(stream,http)):
        return stream
    proof=http[0].get('_checked')
    if proof and 0<=now-proof<10 and now-timestamp(http)>15:
        if stream and any(float(s['timestamp'])==float(h['timestamp']) and depth(s)!=depth(h)
                          for s,h in zip(stream,http)):
            return stream
        return [dict(b,timestamp=proof*1000,sourceTime=float(b['timestamp'])/1000) for b in http]
    return stream if stream and timestamp(stream)>=timestamp(http) else http
