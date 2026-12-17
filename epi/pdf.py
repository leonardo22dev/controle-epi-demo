"""Geração da Ficha de Controle e Recibo de Entrega de EPI (NR-06) em PDF —
porte quase literal de `_gerar_pdf_ficha` do sistema desktop (sistema_epi.py),
mesma biblioteca (reportlab) e mesmo layout: logo, título, dados do
funcionário, tabela de entregas, texto de declaração NR-06 e linhas de
assinatura.

Usada pelo blueprint de fichas (epi/blueprints/fichas.py), tanto pra ficha
individual quanto pra geração em lote.
"""
import base64
import io
import os
from datetime import datetime

from PIL import Image as PILImage

from .utils import carimbo_enxuto
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Image as RLImage
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# Caminho absoluto do logo — ao contrário do desktop (que usava o caminho
# relativo "logo_empresa.png", dependente do cwd do processo), aqui resolvemos
# a partir da localização deste arquivo, então funciona independente de qual
# for o diretório de trabalho do processo Flask (dev server, waitress, etc.).
#
# Usa "logo_empresa_pdf.png" (preto), não o "logo_empresa.png" original (cinza
# claro/branco) usado na sidebar e no login — aquele é pensado pra ficar sobre
# fundo colorido/escuro; no PDF (fundo branco) ficaria quase invisível. É o
# mesmo desenho, só recolorido (mesmo canal alpha, RGB trocado pra preto).
CAMINHO_LOGO = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "epi", "static", "img", "logo_empresa_pdf.png"
)


def _flowable_assinatura(imagem_data_url):
    """Converte a assinatura capturada no celular (data URL "data:image/png;
    base64,..." de um <canvas>) num Flowable de imagem do reportlab, mantendo
    a proporção original (a altura calculada aqui, não um "kind" do
    reportlab, cuja semântica exata não é garantia suficiente pra não
    espichar/achatar o traço). Sem assinatura (ou em caso de imagem
    corrompida), cai de volta na linha em branco de sempre."""
    if not imagem_data_url:
        return "_" * 40
    try:
        _, dados_b64 = imagem_data_url.split(",", 1)
        dados = base64.b64decode(dados_b64)
        buffer = io.BytesIO(dados)
        imagem = PILImage.open(buffer)
        # .size le so o cabecalho: o PIL decodifica os pixels de forma
        # preguicosa. Sem este .load(), um PNG truncado/corrompido passava
        # batido por este try/except e so estourava la na frente, dentro do
        # doc.build() -- e ai derrubava a geracao da ficha INTEIRA, em vez de
        # cair na linha em branco como o docstring promete.
        imagem.load()
        largura_px, altura_px = imagem.size
        buffer.seek(0)

        largura_alvo = 6 * cm
        altura_alvo = largura_alvo * (altura_px / largura_px)
        altura_maxima = 2.2 * cm
        if altura_alvo > altura_maxima:
            altura_alvo = altura_maxima
            largura_alvo = altura_alvo * (largura_px / altura_px)

        return RLImage(buffer, width=largura_alvo, height=altura_alvo)
    except Exception:
        return "_" * 40


def _rodape(canvas, doc):
    """Carimbo na margem de baixo: data de emissão à esquerda, página à
    direita. Fica no canvas, fora do fluxo dos elementos, então não consome
    altura útil da página.

    A numeração importa porque a ficha virou documento de várias páginas: uma
    folha assinada sem "página 2 de 3" não prova que as outras acompanhavam.
    O total sai de doc.page no final da construção — por isso o texto é
    montado em duas passadas pelo reportlab (ver multiBuild não é necessário:
    usamos o total só depois, no rodapé da última passada de cada página).
    """
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.grey)
    y = 0.7 * cm
    canvas.drawString(1.2 * cm, y, f"Ficha emitida em {datetime.now().strftime('%d/%m/%Y')}")
    canvas.drawRightString(A4[0] - 1.2 * cm, y, f"Página {doc.page}")
    canvas.restoreState()


def gerar_pdf_ficha(nome, funcao, setor, data_admissao, entregas, caminho_pdf, periodo_txt="", assinatura_funcionario=None):
    """Gera o PDF da ficha em `caminho_pdf`. `entregas` é uma sequência de
    linhas acessadas POR NOME de coluna (sqlite3.Row), não por posição —
    antes era desempacotamento posicional, o que fazia qualquer coluna nova
    no SELECT de _buscar_entregas quebrar a ficha inteira em silêncio.
    Colunas usadas: data, epi_nome, ca, qtd_entregue, tamanho, planta,
    confirmado_por, lancado_por, lancado_em. `assinatura_funcionario`,
    quando informada, é a assinatura coletada no cadastro do funcionário
    (ver epi/blueprints/funcionarios.py: assinatura()) — substitui a linha em
    branco de sempre."""
    styles = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle('titulo', parent=styles['Heading1'], alignment=TA_CENTER, fontSize=14)
    estilo_sub = ParagraphStyle('sub', parent=styles['Normal'], alignment=TA_CENTER, fontSize=9, textColor=colors.grey)

    # Margens de 1.2cm (eram 1.5): ganha 0.6cm de altura e 0.6cm de largura
    # por página. A largura extra vai toda pra coluna de descrição do EPI, que
    # é a que mais quebrava linha — e linha quebrada dobra a altura da LINHA
    # INTEIRA da tabela, não só daquela célula.
    doc = SimpleDocTemplate(caminho_pdf, pagesize=A4, title="Ficha de EPI - %s" % nome,
                             topMargin=1.2 * cm, bottomMargin=1.4 * cm,
                             leftMargin=1.2 * cm, rightMargin=1.2 * cm)
    elementos = []

    # Logo ao LADO do título, não empilhado em cima dele: o logo tinha 2.5cm
    # de altura só pra si, e agora divide essa faixa com o título, que não
    # chega a usá-la toda. Economiza cerca de 2cm no topo de cada ficha.
    cabecalho_titulo = [
        Paragraph("FICHA DE CONTROLE E RECIBO DE ENTREGA DE EPI", estilo_titulo),
        Paragraph("Norma Regulamentadora NR-06 - Equipamento de Proteção Individual", estilo_sub),
    ]
    # 2.5cm de lado (era 1.7): o logo é um PNG quadrado de 2000x2000 com o
    # desenho indo até a borda, então largura e altura andam sempre juntas —
    # mexer numa só achataria a marca. A faixa do cabeçalho passa a ter a
    # altura do logo, e não a do título (bem mais baixo), então cada ficha
    # cresce cerca de 0.8cm no topo; a tabela de entregas continua cabendo,
    # porque a declaração e as assinaturas é que empurram a quebra de página.
    logo = ""
    if os.path.exists(CAMINHO_LOGO):
        try:
            logo = RLImage(CAMINHO_LOGO, width=2.5 * cm, height=2.5 * cm)
        except Exception:
            logo = ""

    # A coluna do logo acompanha (2.9cm), mantendo a mesma folga de 0.4cm
    # entre o logo e o título que havia antes; o que ela ganha sai da coluna
    # do título, pra soma continuar nos 18.6cm de largura útil da página.
    t_cabecalho = Table([[logo, cabecalho_titulo]], colWidths=[2.9 * cm, 15.7 * cm])
    t_cabecalho.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    elementos.append(t_cabecalho)
    elementos.append(Spacer(1, 0.35 * cm))

    dados_func = [
        ["Funcionário:", nome, "Função:", funcao or "-"],
        ["Setor:", setor or "-", "Admissão:", data_admissao or "-"],
    ]
    if periodo_txt:
        dados_func.append(["Período:", periodo_txt, "", ""])

    t_dados = Table(dados_func, colWidths=[2.4 * cm, 7.0 * cm, 2.3 * cm, 6.9 * cm])
    t_dados.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTNAME', (2, 0), (2, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        # Rótulos alinhados à direita da própria coluna: ficam sempre
        # coladinhos no valor ao lado, não importa se é "Funcionário:" (longo)
        # ou "Setor:" (curto) — sem isso, rótulo curto deixava um vão enorme
        # antes do valor, já que a coluna tem largura fixa pro rótulo mais longo.
        ('ALIGN', (0, 0), (0, -1), 'RIGHT'),
        ('ALIGN', (2, 0), (2, -1), 'RIGHT'),
        ('RIGHTPADDING', (0, 0), (0, -1), 8),
        ('RIGHTPADDING', (2, 0), (2, -1), 8),
    ]))
    elementos.append(t_dados)
    elementos.append(Spacer(1, 0.3 * cm))

    # Estilo das células que podem quebrar linha. Texto solto numa célula do
    # reportlab NÃO quebra — estoura a coluna. Com as colunas de
    # rastreabilidade a tabela ficou mais apertada, então nome de EPI e login
    # passam por Paragraph pra caber em várias linhas.
    estilo_celula = ParagraphStyle(
        'celula', parent=styles['Normal'], fontSize=7.5, leading=8.5
    )
    # Cabeçalho como Paragraph (e não texto solto) pra poder quebrar em duas
    # linhas quando a coluna é estreita — texto solto numa célula do reportlab
    # não quebra, o que obrigava a coluna a ser larga o bastante pro rótulo.
    estilo_cabecalho = ParagraphStyle(
        'cabecalho', parent=styles['Normal'], fontSize=7.5, leading=8.5,
        fontName='Helvetica-Bold', textColor=colors.white,
    )

    dados_tabela = [[
        Paragraph(c, estilo_cabecalho) for c in (
            "Data da entrega", "Descrição do EPI", "C.A.", "Qtd", "Planta",
            "Lançado por", "Verificação",
        )
    ]]
    for entrega in entregas:
        tamanho = entrega["tamanho"]
        descricao = f"{entrega['epi_nome']} - Tam {tamanho}" if tamanho else entrega["epi_nome"]

        # Data e hora moram numa coluna só, a da entrega. "Lançado por" fica
        # com o login e mais nada — entrega anterior ao registro de quem
        # lançou não tem como saber: "não registrado".
        #
        # Quase sempre a entrega é lançada no mesmo dia em que acontece, e aí
        # a célula da data vira "16/11/2026 09:29" numa linha só. É disso que
        # carimbo_enxuto cuida: mesmo dia, devolve só a hora (a data foi
        # cortada por já estar na linha); dias diferentes, devolve data e
        # hora inteiras. No segundo caso a hora NÃO pode ser colada na data
        # da entrega, porque é a hora de outro dia — ela vai numa segunda
        # linha da mesma célula, identificada como "lançado", já que essa
        # divergência (lançamento feito depois, ou entrega retroagida) é
        # justamente o que interessa numa auditoria.
        data_celula = entrega["data"]
        if entrega["lancado_por"]:
            carimbo = carimbo_enxuto(entrega["lancado_em"], entrega["data"])
            mesmo_dia = bool(carimbo) and carimbo != (entrega["lancado_em"] or "").strip()
            if mesmo_dia:
                data_celula = (entrega["data"] + " " + carimbo).strip()
            elif carimbo:
                data_celula = (
                    entrega["data"]
                    + '<br/><font size="6" color="#666666">lançado ' + carimbo + "</font>"
                )
            lancamento = entrega["lancado_por"]
        else:
            lancamento = "não registrado"

        # Abreviado pelo mesmo motivo. O que cada valor significa fica na
        # legenda logo abaixo da tabela, que ocupa uma linha só na ficha
        # inteira em vez de duas em cada entrega.
        if entrega["confirmado_por"] == "digital":
            confirmacao = "Digital"
        elif entrega["confirmado_por"] == "senha":
            confirmacao = "PIN"
        elif entrega["confirmado_por"] == "rosto":
            confirmacao = "Rosto"
        else:
            confirmacao = "—"

        dados_tabela.append([
            Paragraph(data_celula, estilo_celula),
            Paragraph(descricao, estilo_celula),
            entrega["ca"] or "-",
            str(entrega["qtd_entregue"]),
            Paragraph(entrega["planta"] or "-", estilo_celula),
            Paragraph(lancamento, estilo_celula),
            Paragraph(confirmacao, estilo_celula),
        ])
    if not entregas:
        dados_tabela.append(["-", "Nenhuma entrega registrada no período.", "-", "-", "-", "-", "-"])

    # Larguras somam 18cm = largura útil da página (A4 21cm - 1.5cm de margem
    # de cada lado) — mesma largura que o parágrafo da declaração usa por
    # baixo, pra tabela e texto ficarem com as bordas alinhadas.
    # Somam 18.6cm = largura útil com as margens de 1.2cm. A descrição do EPI
    # ficou com a maior fatia porque é a célula que mais quebra linha.
    #
    # "Qtd" quebrava em duas linhas: o recuo lateral padrão do reportlab é de
    # 6pt de cada lado, e numa coluna de 0.8cm (22.7pt) sobravam só 10.7pt
    # úteis pra um rótulo que mede 12.9pt. A coluna foi pra 1.0cm e o recuo
    # caiu pra 3pt — o recuo menor devolve 6pt úteis em TODAS as colunas.
    #
    # A data da entrega agora leva a hora junto ("16/11/2026 09:29", cerca de
    # 58pt a 7.5pt), então sua coluna foi de 1.8cm pra 2.8cm (73.4pt úteis
    # descontado o recuo): cabe numa linha só, e na entrega lançada em outro
    # dia a segunda linha ("lançado 14/11/2026 17:05", corpo 6) também cabe
    # inteira, sem virar três linhas. O 1.0cm saiu de "Lançado por", que
    # ficou só com o login e não precisa mais acomodar login + carimbo —
    # em 2.3cm um login como "adriano.teixeira" continua numa linha só.
    t = Table(
        dados_tabela,
        colWidths=[2.8 * cm, 6.6 * cm, 1.3 * cm, 1.0 * cm, 2.8 * cm, 2.3 * cm, 1.8 * cm],
        repeatRows=1,
    )
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#0E1B3D")),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 7.5),
        ('LEADING', (0, 0), (-1, -1), 8.5),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
        ('ALIGN', (3, 0), (3, -1), 'CENTER'),
        ('ALIGN', (6, 0), (6, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    elementos.append(t)
    elementos.append(Spacer(1, 0.15 * cm))
    elementos.append(Paragraph(
        "Verificação = como o recebimento foi confirmado: <b>Digital</b>, impressão digital lida no ato "
        "da entrega e conferida contra a cadastrada; <b>PIN</b>, senha pessoal digitada pelo "
        "próprio colaborador; <b>Rosto</b>, conferência facial usada pelo sistema até "
        "16/11/2026; <b>—</b>, entrega registrada antes do controle de confirmação.",
        ParagraphStyle('legenda', parent=styles['Normal'], fontSize=6.5, leading=8,
                       textColor=colors.grey),
    ))
    elementos.append(Spacer(1, 0.5 * cm))

    # Texto alinhado ao modelo em papel já usado pela empresa (ficha física
    # anterior) — o nome da empresa já vem preenchido no lugar do espaço em
    # branco de "DECLARO TER RECEBIDO DE ____", já que aqui é sempre a mesma
    # empresa (não muda de ficha pra ficha, ao contrário do papel).
    declaracao_1 = (
        "Declaro ter recebido de Indústria Modelo S/A os Equipamentos de Proteção Individual - EPI descritos "
        "nesta ficha, estando ciente de que somente poderei utilizá-los a serviço da empresa, comprometendo-me, "
        "conforme a Portaria 3.214, NR-06, item 6.7, a usá-los apenas para a finalidade a que se destinam, "
        "responsabilizando-me pela sua guarda e conservação, comunicando à empresa qualquer alteração que os "
        "torne impróprios para o uso, bem como devolvê-los na hipótese de rescisão contratual e indenizá-los "
        "nos casos de extravio ou inutilização decorrente de uso inadequado."
    )
    declaracao_2 = (
        "Declaro ainda que fui orientado(a) quanto ao uso correto, conservação e finalidade do EPI recebido, "
        "bem como da obrigatoriedade e sanções disciplinares decorrentes do “não” uso dos equipamentos "
        "de proteção no desempenho das atividades."
    )
    estilo_decl = ParagraphStyle('decl', parent=styles['Normal'], fontSize=8, alignment=TA_JUSTIFY, leading=10)
    # --- AUTORIZAÇÕES (LGPD) ---
    # Descrevem o que o sistema REALMENTE faz, conferido no código: a foto de
    # referência e o descritor ficam na tabela `rostos` e são apagados no
    # desligamento (ver funcionarios.desligar); a comparação facial roda no
    # navegador da estação (face-api.js); o PIN é guardado como hash PBKDF2,
    # sem caminho de volta, e a redefinição apaga em vez de revelar. Se o
    # comportamento mudar, estes textos têm que mudar junto — uma autorização
    # que descreve um sistema diferente do real não autoriza coisa alguma.
    autorizacao_imagem = (
        "<b>1. Uso de imagem para identificação por reconhecimento facial.</b> "
        "Autorizo a Indústria Modelo S/A a captar e tratar minha imagem facial com a finalidade "
        "exclusiva de me identificar no momento da entrega de Equipamento de Proteção Individual. "
        "Estou ciente de que: (a) são armazenadas uma fotografia de referência e uma representação "
        "numérica das características do meu rosto, utilizadas somente para essa comparação; "
        "(b) a comparação é realizada no próprio sistema de gestão de EPI da empresa, e os dados não "
        "são compartilhados com terceiros nem utilizados para controle de jornada, avaliação de "
        "desempenho ou qualquer outra finalidade; (c) trata-se de dado pessoal sensível, nos termos "
        "do art. 5º, II, da Lei nº 13.709/2018, tratado mediante este consentimento específico e "
        "destacado, na forma do art. 11, I, da mesma Lei; (d) a fotografia e a representação numérica "
        "são eliminadas quando do encerramento do meu contrato de trabalho; e (e) posso revogar esta "
        "autorização a qualquer tempo junto ao setor responsável, hipótese em que minha identificação "
        "passará a ser feita por seleção manual, sem qualquer prejuízo ao recebimento dos EPIs a que "
        "tenho direito."
    )
    autorizacao_pin = (
        "<b>2. Confirmação do recebimento: impressão digital ou PIN pessoal.</b> "
        "Estou ciente de que confirmo o recebimento dos EPIs descritos nesta ficha de uma destas "
        "duas formas, conforme indicado na coluna &quot;Verificação&quot; de cada item: "
        "(a) <b>impressão digital</b> — encosto o dedo no leitor no ato da entrega e o sistema compara "
        "a leitura com a digital que cadastrei previamente, registrando o grau de semelhança obtido; "
        "autorizo esse tratamento da minha impressão digital, que é dado pessoal sensível (art. 5º, II, "
        "da Lei nº 13.709/2018), exclusivamente para essa conferência, nos mesmos termos e com as mesmas "
        "garantias do item 1, inclusive quanto à eliminação no encerramento do contrato e à possibilidade "
        "de revogação; ou (b) <b>PIN</b> — senha numérica pessoal e intransferível, de meu exclusivo "
        "conhecimento, cuja digitação equivale à minha confirmação de recebimento. "
        "Declaro ainda que: a empresa não tem acesso ao meu PIN, que é armazenado de forma cifrada, "
        "podendo apenas apagá-lo para que eu cadastre outro; comprometo-me a não compartilhar o PIN nem "
        "permitir que outra pessoa confirme o recebimento em meu nome, respondendo pelo uso indevido "
        "decorrente disso; e, em caso de esquecimento do PIN ou de bloqueio por tentativas incorretas, "
        "devo solicitar a redefinição ao setor responsável."
    )

    estilo_autorizacao = ParagraphStyle(
        'autorizacao', parent=styles['Normal'], fontSize=7.5, alignment=TA_JUSTIFY, leading=9.5
    )
    estilo_secao = ParagraphStyle(
        'secao', parent=styles['Normal'], fontSize=8, fontName='Helvetica-Bold', spaceAfter=3
    )

    bloco_final = [
        Paragraph(declaracao_1, estilo_decl),
        Spacer(1, 0.25 * cm),
        Paragraph(declaracao_2, estilo_decl),
        Spacer(1, 0.45 * cm),
        Paragraph(
            "AUTORIZAÇÕES PARA TRATAMENTO DE DADOS PESSOAIS "
            "(Lei nº 13.709/2018 - Lei Geral de Proteção de Dados)",
            estilo_secao,
        ),
        Paragraph(autorizacao_imagem, estilo_autorizacao),
        Spacer(1, 0.2 * cm),
        Paragraph(autorizacao_pin, estilo_autorizacao),
        Spacer(1, 0.9 * cm),
    ]

    # Só a assinatura do funcionário, centralizada na página — sem a coluna
    # de "Assinatura do Responsável".
    linha_assinatura = Table(
        [[_flowable_assinatura(assinatura_funcionario)],
         ["Assinatura do Funcionário"],
         ["(declaração de recebimento e autorizações acima)"]],
        colWidths=[8 * cm]
    )
    linha_assinatura.hAlign = 'CENTER'
    linha_assinatura.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (0, 0), 'BOTTOM'),
        ('FONTSIZE', (0, 0), (-1, 1), 9),
        ('FONTSIZE', (0, 2), (-1, 2), 7),
        ('TEXTCOLOR', (0, 2), (-1, 2), colors.grey),
        ('TOPPADDING', (0, 1), (-1, -1), 2),
    ]))
    # Declaração e assinatura viajam juntas: a assinatura sozinha no alto de
    # uma página, longe do texto que ela endossa, enfraquece o documento como
    # recibo. KeepTogether empurra as duas pra página seguinte se não couberem.
    bloco_final.append(linha_assinatura)
    elementos.append(KeepTogether(bloco_final))

    # A data de emissão e a numeração de página saem do FLUXO e viram carimbo
    # desenhado na margem inferior (ver _rodape). Como rodapé, não disputam
    # altura com a tabela — antes custavam cerca de 1.4cm de área útil.
    doc.build(elementos, onFirstPage=_rodape, onLaterPages=_rodape)
