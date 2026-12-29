"""Каркас прогона: порт сервера вне динамических — на той машине, где прогон идёт."""
from harness import PORT_HI, PORT_LO, Result, dynamic_ports, free_port, port_hi, release_port


def suite_ports(res: Result) -> None:
    """Номер, который система раздаёт исходящим соединениям, под сервер не берётся."""
    res.check("динамические с 32768 — диапазон кончается под ними", port_hi("32768\t60999\n"), 32768)
    res.check("динамические выше нашего верха или Windows — верх прежний", [port_hi("49152 65535"), port_hi("")], [47000, 47000])
    low = int((dynamic_ports() or "49152").split()[0])
    res.ok("диапазон этой машины ниже её динамических портов", PORT_LO < PORT_HI <= low, f"{PORT_LO}–{PORT_HI}, динамические с {low}")
    port = free_port()
    release_port(port)
    res.ok("выданный порт — из диапазона", PORT_LO <= port < PORT_HI, str(port))


SUITES = [("Каркас: порт сервера ниже динамических", suite_ports)]
