"""Regras PURAS do módulo Negociação (sem banco, sem Flask) — tudo que se testa sem servidor."""

PAPEIS = ("gestor", "comprador", "leitura")


def papel(role, gestor_compras, codcomprador):
    """Quem a pessoa é dentro da Negociação.

    - **gestor**: acompanha todos os compradores e libera. Admin é sempre gestor; os demais,
      pela marca "Gestor de compras" do cadastro.
    - **comprador**: tem comprador vinculado no cadastro (o mesmo `codcomprador` que o Compras já
      usa como filtro inicial). Vê e mexe só nas negociações dele.
    - **leitura**: tem a área Compras, mas nem é gestor nem comprador — vê, não registra.
    """
    if role == "admin" or gestor_compras:
        return "gestor"
    if codcomprador:
        return "comprador"
    return "leitura"
