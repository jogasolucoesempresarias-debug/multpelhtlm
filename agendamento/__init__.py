"""Módulo Agendamento de recebimento — o fornecedor marca o horário, a portaria registra o dia.

Módulo OPCIONAL, ligado por instância: `MODULOS=...,agendamento`. Aparece na TELA INICIAL como um
módulo próprio (área `agendamento` no cadastro do usuário), ao lado do Comercial e da Gestão de
Estoque. Desligado, as rotas respondem 404 e nada dele aparece no portal, no cabeçalho ou no Admin.
O `server.py` registra o blueprint e anexa a guarda de login + área; este pacote não importa o
`server` (mesma regra do `estoque/` e da `negociacao/`).
"""
from .routes import bp, ligado  # noqa: F401
from .externo import bp_externo  # noqa: F401  (link do fornecedor; também pendura as entregas no portal)
