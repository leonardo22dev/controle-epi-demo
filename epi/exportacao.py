"""Exportação de listagens pra Excel (.xlsx) — usado pelos módulos Trocas,
Funcionários (ativos e desligados) e Estoque. Mesma biblioteca (pandas +
openpyxl) já usada pra importação/modelo de funcionários."""
import io

import pandas as pd
from flask import send_file


def gerar_download_excel(linhas, colunas, nome_planilha, nome_arquivo):
    """`linhas`: sequência de dicts/sqlite3.Row. `colunas`: sequência de
    (chave, rótulo), na ordem desejada — rótulo vira o cabeçalho da coluna.
    Funciona mesmo com `linhas` vazio (gera a planilha só com cabeçalho)."""
    dados = [{rotulo: linha[chave] for chave, rotulo in colunas} for linha in linhas]
    df = pd.DataFrame(dados, columns=[rotulo for _, rotulo in colunas])
    buffer = io.BytesIO()
    df.to_excel(buffer, index=False, sheet_name=nome_planilha)
    buffer.seek(0)
    return send_file(
        buffer, as_attachment=True, download_name=nome_arquivo,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
