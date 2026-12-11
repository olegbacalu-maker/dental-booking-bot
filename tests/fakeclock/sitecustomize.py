"""Поддельные часы сервера прогона (половина `harness.Clock`, `tests.md`); папка целиком на пути импорта сервера."""
import datetime as _dt
import os
import sys

_FILE = os.environ.get("FAKECLOCK_FILE", "")
_last = [_dt.timedelta(0)]


def _shift() -> _dt.timedelta:
    """Сдвиг из файла. Нечитаемый или пустой — ПРЕЖНИЙ, а не ноль: харнесс
    переписывает файл заменой, и чтение в это мгновение иначе на один
    вызов вернуло бы сервер в настоящее время."""
    try:
        with open(_FILE, encoding="utf-8") as f:
            _last[0] = _dt.timedelta(seconds=float(f.read()))
    except (OSError, ValueError):
        pass
    return _last[0]


# конструкторы отдают НАСТОЯЩИЕ datetime/date, а isinstance отвечает за базовый тип метаклассом
class _Meta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, cls._real)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, cls._real)


class FakeDatetime(_dt.datetime, metaclass=_Meta):
    _real = _dt.datetime

    def __new__(cls, *a, **kw):
        return _dt.datetime(*a, **kw)

    @classmethod
    def now(cls, tz=None):
        # сдвиг к UTC, пояс потом: сложение aware-даты идёт по стенным часам и через переход ошиблось бы на час
        t = _dt.datetime.now(_dt.timezone.utc) + _shift()
        return t.astimezone(tz) if tz is not None else t.astimezone().replace(tzinfo=None)

    @classmethod
    def today(cls):
        return cls.now()

    @classmethod
    def utcnow(cls):
        return (_dt.datetime.now(_dt.timezone.utc) + _shift()).replace(tzinfo=None)


class FakeDate(_dt.date, metaclass=_Meta):
    _real = _dt.date

    def __new__(cls, *a, **kw):
        return _dt.date(*a, **kw)

    @classmethod
    def today(cls):
        return FakeDatetime.now().date()


def _patch(module) -> None:
    g = module.__dict__
    for key, val in list(g.items()):
        if val is _dt.datetime:
            g[key] = FakeDatetime
        elif val is _dt.date:
            g[key] = FakeDate


class _Finder:
    """Искатель на `sys.meta_path` только для программы: спеку находит
    следующий по списку искатель, здесь к загрузчику приделывается подмена
    ПОСЛЕ исполнения тела модуля."""

    def find_spec(self, name, path, target=None):
        if name != "app" and not name.startswith("app."):
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is not None:
                break
        else:
            return None
        loader = spec.loader
        if loader is not None and hasattr(loader, "exec_module"):
            run = loader.exec_module

            def exec_module(module, _run=run):
                _run(module)
                _patch(module)

            loader.exec_module = exec_module
        return spec


if _FILE:
    sys.meta_path.insert(0, _Finder())
    # отметка для харнесса; только ASCII: stderr сервера — в кодировке консоли, а лог читается как UTF-8
    sys.stderr.write(f"[fakeclock] pid {os.getpid()}: shift {_shift().total_seconds():+.0f} s,"
                     f" now {FakeDatetime.now(_dt.timezone.utc):%Y-%m-%d %H:%M:%S} UTC\n")
    sys.stderr.flush()
