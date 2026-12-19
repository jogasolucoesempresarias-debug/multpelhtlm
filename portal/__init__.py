"""Portal do Fornecedor — `/fornecedor/` (PLANO-COTACOES §3).

Peça COMPARTILHADA pelos módulos opcionais que falam com o fornecedor (Negociação: cotações e
pedidos; Agendamento: horários, depois). Ligado quando um deles está ligado. Não importa o `server`
nem os módulos: eles é que penduram aqui o que o vendedor vê (`routes.registrar_secao`).
"""
from .routes import bp, ligado  # noqa: F401
