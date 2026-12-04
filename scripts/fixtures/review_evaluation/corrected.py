"""An optional observer must not prevent returning an already prepared result."""


def deliver(result, observer):
    try:
        observer(result)
    except RuntimeError:
        pass
    return result


def snapshot(values):
    return list(values)
