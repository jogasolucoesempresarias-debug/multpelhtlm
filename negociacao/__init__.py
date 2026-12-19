"""Módulo Negociação — o comprador registra a negociação com o fornecedor e o gestor acompanha.

Módulo OPCIONAL, ligado por instância como o Agente de IA: `MODULOS=...,negociacao`.
Desligado, as rotas respondem 404 (não existem), a página do Compras sai sem o script e
nenhuma requisição chega aqui. O `server.py` registra o blueprint e anexa a guarda de login +
área Compras; este pacote não importa o `server` (mesma regra do `estoque/`).
"""
from .routes import bp, ligado  # noqa: F401
from .publico import bp_publico  # noqa: F401
from . import portal_fornecedor  # noqa: F401,E402  (cotações e pedidos no Portal do Fornecedor)
