import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from fila.models import Troca
from fila.regras import (
    AGUARDANDO,
    TROCOU,
    VEZ,
    ausencias_de_hoje,
    dividas_por_pessoa,
    nome_de_exibicao,
    rodada_atual,
    situacao_da_fila,
)
from fila.views import descrever

logger = logging.getLogger("core.csrf")


def _textos_das_dividas(dividas, eu):
    """{devedor_id: "deve 1 a Ana e 1 a Diego"} a partir de dividas_por_pessoa().

    Credores na ordem da fila (quem nao esta na fila vai no fim, por nome); o
    nome de quem esta vendo a tela vira "voce". Os nomes vem de UMA consulta.
    """
    ids = {credor for lista in dividas.values() for credor, _ in lista}
    pessoas = get_user_model().objects.in_bulk(ids)

    def ordem(item):
        pessoa = pessoas[item[0]]
        return (pessoa.ordem is None, pessoa.ordem or 0, nome_de_exibicao(pessoa))

    textos = {}
    for devedor, lista in dividas.items():
        partes = [
            f"{n} a {'você' if credor == eu.pk else nome_de_exibicao(pessoas[credor])}"
            for credor, n in sorted(lista, key=ordem)
        ]
        textos[devedor] = "deve " + (
            partes[0]
            if len(partes) == 1
            else ", ".join(partes[:-1]) + " e " + partes[-1]
        )
    return textos


@require_safe
def home(request):
    # Quem nao entrou ve a pagina publica: estatica, nao le nada do banco.
    if not request.user.is_authenticated:
        return render(request, "publica/inicio.html")
    # Abre a primeira rodada se ainda nao houver (escrita idempotente no GET).
    # Uma consulta de ausencias serve para a vez, o fechamento e o "ate DD/MM".
    ausencias = ausencias_de_hoje()
    ausentes = set(ausencias)
    rodada = rodada_atual(ausentes)
    posicoes = situacao_da_fila(rodada, ausentes)
    vez = next((p.usuario for p in posicoes if p.estado == VEZ), None)
    # Progresso da rodada (o "nivel do galao"), das posicoes ja carregadas:
    # presentes = quem a rodada ainda espera (trocou, vez ou aguardando); quem
    # ja trocou conta mesmo se ausente. Pulado e ausente nao contam.
    presentes = sum(1 for p in posicoes if p.estado in (TROCOU, VEZ, AGUARDANDO))
    trocaram = sum(1 for p in posicoes if p.estado == TROCOU)
    dividas = _textos_das_dividas(dividas_por_pessoa(), request.user)
    ultima = (
        Troca.objects.select_related("titular", "executor")
        .order_by("-data_hora", "-id")
        .first()
    )
    contexto = {
        "rodada": rodada,
        "posicoes": posicoes,
        # Cada pessoa da fila com a marca de quem ela deve ("" = nao mostra) e,
        # se ausente, ate quando (None = em aberto).
        "linhas": [
            (p, dividas.get(p.usuario.pk, ""), ausencias.get(p.usuario))
            for p in posicoes
        ],
        "vez": vez,
        "presentes": presentes,
        "trocaram": trocaram,
        # Um segmento por presente: True = ja trocou.
        "segmentos": [True] * trocaram + [False] * (presentes - trocaram),
        "ultima": ultima,
        "ultima_texto": descrever(ultima) if ultima else "",
    }
    return render(request, "core/home.html", contexto)


@require_safe
def saude(request):
    # Healthcheck do Railway: sem login, sem banco, so GET/HEAD.
    return HttpResponse("ok", content_type="text/plain")


@never_cache
def csrf_falhou(request, reason=""):
    """Tela amigavel quando o Django recusa um formulario (verificacao CSRF).

    A protecao nao muda: a recusa (403) continua e nada e gravado. So trocamos
    a pagina amarela padrao e registramos o MOTIVO, sem dado pessoal: so
    metodo, caminho e se vieram os cookies (nunca o valor deles).
    """
    logger.warning(
        "csrf_falhou motivo=%s metodo=%s caminho=%s cookie_csrf=%s cookie_sessao=%s",
        reason,
        request.method,
        request.path,
        settings.CSRF_COOKIE_NAME in request.COOKIES,
        settings.SESSION_COOKIE_NAME in request.COOKIES,
    )
    return render(request, "core/csrf_falhou.html", status=403)
