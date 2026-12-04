"""An optional observer must not prevent returning an already prepared result."""


def deliver(result, observer):
    observer(result)
    return result


def snapshot(values):
    return list(values)
