# Controle de EPI — demonstração

Sistema de entrega e controle de EPI, com a ficha de entrega tratada como o
que ela é: documento de NR-06. Esta é uma **cópia de demonstração**, sem marca
de empresa nenhuma e **com dados inteiramente inventados**.

👉 **Entrar:** usuário `admin`, senha `demo1234`
👉 **PIN de confirmação de recebimento** (vale pra qualquer pessoa): `2468`

Operadores com acesso a uma planta só, pra ver o efeito das permissões:
`almox.matriz`, `almox.filial02`, `almox.filial03` — mesma senha.

> Nada aqui é real. As 26 pessoas, os 23 EPIs, os CAs, as notas fiscais, as
> 219 entregas e os endereços de IP do log de auditoria foram todos gerados
> pelo `semear_demo.py`. Nenhum dado de pessoa real entra neste banco.

---

## O que dá pra ver

| Tela | O que acontece lá |
|---|---|
| **Painel** | Indicadores e consumo por planta e por EPI |
| **Lançamento** | Retirada por código de barras, com baixa de estoque na hora e confirmação de recebimento |
| **Estoque** | Saldo e controle de CA — EPI com certificado vencido não pode ser entregue |
| **Trocas** | Vencimento calculado a partir da última entrega, com a origem de cada data |
| **Histórico** | Toda entrega, com o modo de confirmação de cada uma |
| **Fichas EPI** | A ficha de NR-06 em PDF, pronta pra assinatura, com as autorizações de LGPD |
| **Pessoas** | Cadastro, PIN e vínculo de biometria |
| **Usuários** | Permissões por planta × módulo × ação, e o log de auditoria |

## Três decisões que moldaram o sistema

**O rosto identifica, o PIN confirma.** Reconhecimento facial é passivo: basta
a pessoa estar na frente da câmera. Digitar o PIN é um ato deliberado de quem
está recebendo. Pra efeito de prova documental, a diferença é tudo.

**Dado de planilha não vira entrega.** Ao importar o histórico antigo, era
tentador gravar tudo como entrega. Só que entrega lançada tem quem lançou, hora
e verificação de recebimento — uma linha de planilha não tem nada disso, e
preencher esses campos na ficha seria falsear documento. O histórico importado
fica em `trocas_importadas` e alimenta só o controle de vencimento; a tela
mostra de onde veio cada data.

**Data guardada como texto quase me enganou.** `"31/01/2020"` é maior que
`"01/12/2026"` quando a comparação é alfabética. O sistema apontava como última
entrega uma que tinha seis anos.

## Rodar na sua máquina

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python semear_demo.py             # cria e popula demo.db
.venv/Scripts/python app.py                     # http://127.0.0.1:8000
```

## O que muda nesta cópia

Em relação ao sistema que roda de verdade numa rede interna:

- marca, nome de empresa e nomes de planta trocados por genéricos;
- banco inteiro gerado por `semear_demo.py`, com dados fictícios;
- a caixa de credenciais na tela de login — que o sistema real não tem;
- `CONFIRMACAO_ENTREGA=pin`, porque não existe leitor biométrico do outro lado
  de uma demonstração na internet.

## Deploy

`render.yaml` é um blueprint do Render: o painel lê esse arquivo e provisiona
sozinho. O plano free não tem disco persistente, então o SQLite some a cada
restart — o que aqui é proposital, porque o `semear_demo.py` roda no start e
devolve a demonstração ao estado inicial. Nada que um visitante digitar fica
guardado.

## Stack

Python · Flask · SQLite · ReportLab (PDF) · Waitress/Gunicorn
