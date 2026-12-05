"""Presentation controls for private, already authorized result sets."""
from urllib.parse import urlencode

SIZES = (10, 20, 50, 100)


def page_size(params):
    value = str(params.get('filas', 10))
    if value not in {str(n) for n in SIZES}:
        raise ValueError
    return int(value)


def navigation(page, params, key, path):
    def href(**changes):
        return path + '?' + urlencode({k:v for k,v in {**params, **changes}.items() if v not in ('', None)})
    last = page.paginator.num_pages
    return dict(first=href(**{key:1}), last=href(**{key:last}), current=page.number,
                count=page.paginator.count, start=page.start_index(), end=page.end_index(),
                previous=href(**{key:page.number-1}) if page.has_previous() else None,
                next=href(**{key:page.number+1}) if page.has_next() else None,
                numbers=[(n,href(**{key:n}) if isinstance(n,int) else None)
                         for n in page.paginator.get_elided_page_range(page.number,on_each_side=1,on_ends=1)],
                sizes=[(n,href(**{key:1,'filas':n})) for n in SIZES], size=page.paginator.per_page)
