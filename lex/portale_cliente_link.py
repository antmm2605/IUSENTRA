"""Collegamenti al pannello studio del Portale Clienti."""

from urllib.parse import urlencode


def url_portale_cliente(cliente_id: str, pratica_id: str = "") -> str:
    parametri = {"id_cliente": cliente_id}
    if pratica_id:
        parametri["id_pratica_portale"] = pratica_id
    return "/app/portale-clienti?" + urlencode(parametri)
