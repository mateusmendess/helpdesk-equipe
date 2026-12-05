"""Ausencia com "vale para": galao, escala ou os dois (pedido 57)."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from escala.calculo import calendario, congelar_passados
from escala.models import ConfiguracaoEscala, SabadoFechado
from fila.models import Ausencia, Rodada, Troca, ValePara
from fila.regras import (
    AUSENTE,
    ausentes_hoje,
    de_quem_e_a_vez,
    rodada_atual,
    situacao_da_fila,
)

from .conftest import SABADO

pytestmark = pytest.mark.django_db

# Dia do galao (fixo) dentro da ausencia: a semana do 1o sabado da escala.
HOJE = date(2026, 11, 28)


def s(k):
    return SABADO + timedelta(weeks=k)


@pytest.fixture
def equipe(django_user_model, hoje, monkeypatch):
    """Pessoa 1 a Pessoa 4, na fila do galao e da escala (contas ficticias).
    Hoje (galao e escala) = HOJE; a escala comeca em SABADO com a Pessoa 1."""
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)
    hoje(HOJE)
    pessoas = [
        django_user_model.objects.create_user(
            email=f"pessoa{n}@exemplo.test",
            first_name=f"Pessoa {n}",
            ordem=n,
            ordem_escala=n,
        )
        for n in range(1, 5)
    ]
    ConfiguracaoEscala.objects.create(inicio=SABADO, primeiro=pessoas[0])
    return pessoas


@pytest.fixture
def registrar(admin_usuario):
    def _registrar(titular):
        return Troca.objects.create(
            rodada=rodada_atual(),
            titular=titular,
            executor=titular,
            registrada_por=admin_usuario,
        )

    return _registrar


def ausente(pessoa, vale_para, inicio=HOJE, fim=SABADO):
    return Ausencia.objects.create(
        usuario=pessoa, inicio=inicio, fim=fim, vale_para=vale_para
    )


def estado_no_galao(pessoa):
    return {p.usuario: p.estado for p in situacao_da_fila()}[pessoa]


def primeiro_sabado():
    dia = calendario(1)[0]
    assert dia.data == SABADO
    return dia


# a) So galao


def test_so_galao_fica_ausente_no_galao_e_continua_na_escala(equipe):
    ausente(equipe[0], ValePara.GALAO)

    assert estado_no_galao(equipe[0]) == AUSENTE
    assert de_quem_e_a_vez() == equipe[1]
    dia = primeiro_sabado()
    assert dia.manha == equipe[0]
    assert dia.pulados == ()


# b) So escala


def test_so_escala_e_pulada_no_sabado_e_continua_no_galao(equipe):
    ausente(equipe[0], ValePara.ESCALA)

    assert equipe[0] not in ausentes_hoje()
    assert de_quem_e_a_vez() == equipe[0]
    dia = primeiro_sabado()
    assert dia.manha == equipe[1]
    assert dia.pulados == (equipe[0],)


# c) Galao e escala (o comportamento de antes)


def test_galao_e_escala_tira_dos_dois(equipe):
    ausente(equipe[0], ValePara.AMBOS)

    assert estado_no_galao(equipe[0]) == AUSENTE
    assert de_quem_e_a_vez() == equipe[1]
    dia = primeiro_sabado()
    assert dia.manha == equipe[1]
    assert dia.pulados == (equipe[0],)


# f) Fechamento da rodada do galao


def test_rodada_fecha_quando_quem_falta_esta_so_no_galao(equipe, registrar):
    ausente(equipe[3], ValePara.GALAO)
    for pessoa in equipe[:3]:
        registrar(pessoa)

    assert Rodada.objects.get(numero=1).fechada_em is not None
    assert rodada_atual().numero == 2


def test_rodada_nao_fecha_por_causa_de_quem_esta_so_na_escala(equipe, registrar):
    ausente(equipe[3], ValePara.ESCALA)
    for pessoa in equipe[:3]:
        registrar(pessoa)

    assert Rodada.objects.get(numero=1).fechada_em is None
    assert de_quem_e_a_vez() == equipe[3]


# g) Sabado congelado nao muda


def test_so_escala_cadastrada_depois_nao_muda_sabado_congelado(equipe, hoje):
    hoje(s(1) + timedelta(days=1))
    assert congelar_passados() == 2
    antes = SabadoFechado.objects.get(data=s(0))
    assert antes.manha == equipe[0]

    ausente(equipe[0], ValePara.ESCALA, inicio=s(0), fim=s(1))
    congelar_passados()
    calendario(2)

    depois = SabadoFechado.objects.get(data=s(0))
    assert (depois.manha, depois.cursor_depois, list(depois.pulados.all())) == (
        equipe[0],
        antes.cursor_depois,
        [],
    )
