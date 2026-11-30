try:
    from streamlit import cache_resource as _cache_resource
except ImportError:

    def _cache_resource(func=None, **_kwargs):
        if func is None:
            return lambda wrapped: wrapped
        return func


def cache_resource(*args, **kwargs):
    return _cache_resource(*args, **kwargs)
