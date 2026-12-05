"""Divida par a par ("deve 1 a Ana"): calculo e texto da marca na home."""

import re

import pytest
from django.db import connection
from django.db.models import Max
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from fila.models import Rodada, Troca
from fila.regras import dividas_por_pessoa, saldos_devendo

pytestmark = pytest.mark.django_db


@pytest.fixture
def cobrir(admin_usuario):
    """cobrir(titular, executor): grava uma cobertura numa rodada nova (assim
    a mesma pessoa pode ser coberta varias vezes no historico)."""

    def _cobrir(titular, executor):
        # Numero novo a cada vez (a home tambem abre rodadas sozinha).
        proximo = (Rodada.objects.aggregate(m=Max("numero"))["m"] or 0) + 1
        rodada = Rodada.objects.create(numero=proximo, fechada_em=timezone.now())
        return Troca.objects.create(
            rodada=rodada,
            titular=titular,
            executor=executor,
            registrada_por=admin_usuario,
        )

    return _cobrir


def _marcas(html):
    """Texto da marca ("deve ...") de cada linha da fila, em ordem."""
    return re.findall(r">(deve [^<]+)</span>", html)


# --- Historicos: o calculo ---


def test_ninguem_deve(equipe):
    assert dividas_por_pessoa() == {}


def test_cobertura_simples(equipe, cobrir):
    a, b = equipe[:2]
    cobrir(a, b)

    assert dividas_por_pessoa() == {a.pk: [(b.pk, 1)]}


def test_mesma_pessoa_duas_vezes(equipe, cobrir):
    a, b = equipe[:2]
    cobrir(a, b)
    cobrir(a, b)

    assert dividas_por_pessoa() == {a.pk: [(b.pk, 2)]}


def test_dividas_opostas_se_quitam(equipe, cobrir):
    a, b = equipe[:2]
    cobrir(a, b)
    cobrir(a, b)
    cobrir(b, a)

    assert dividas_por_pessoa() == {a.pk: [(b.pk, 1)]}


def test_cadeia_e_simplificada(equipe, cobrir):
    # Carla deve 2 a Ana e Diego deve 1 a Carla: Carla e so intermediaria.
    ana, _, carla, diego = equipe[:4]
    cobrir(carla, ana)
    cobrir(carla, ana)
    cobrir(diego, carla)

    assert dividas_por_pessoa() == {carla.pk: [(ana.pk, 1)], diego.pk: [(ana.pk, 1)]}


def test_ciclo_se_anula(equipe, cobrir):
    a, b, c = equipe[:3]
    cobrir(a, b)
    cobrir(b, c)
    cobrir(c, a)

    assert dividas_por_pessoa() == {}


def test_ciclo_com_sobra_deixa_so_o_excedente(equipe, cobrir):
    a, b, c = equipe[:3]
    cobrir(a, b)
    cobrir(b, c)
    cobrir(c, a)
    cobrir(a, b)  # sobra: A deve 1 a B

    assert dividas_por_pessoa() == {a.pk: [(b.pk, 1)]}


def test_executor_igual_ao_titular_nao_cria_divida(equipe, registrar):
    for pessoa in equipe[:3]:
        registrar(pessoa)

    assert dividas_por_pessoa() == {}


HISTORICOS = {
    "cadeia": [(2, 0), (2, 0), (3, 2)],
    "ciclo": [(0, 1), (1, 2), (2, 0)],
    "mesma_pessoa": [(0, 1), (0, 1), (2, 1)],
    "cadeia_longa": [(3, 2), (2, 1), (1, 0), (4, 3)],
    "ida_e_volta": [(0, 1), (1, 0), (0, 1), (2, 3), (3, 4), (4, 2), (5, 0)],
    "estrela": [(1, 0), (2, 0), (3, 0), (4, 1), (5, 2), (6, 3)],
    "nenhuma": [],
}


@pytest.mark.parametrize("historico", HISTORICOS.values(), ids=HISTORICOS.keys())
def test_soma_por_pessoa_e_o_saldo_e_ninguem_e_devedor_e_credor(
    equipe, cobrir, historico
):
    for titular, executor in historico:
        cobrir(equipe[titular], equipe[executor])

    dividas = dividas_por_pessoa()

    assert {d: sum(n for _, n in lista) for d, lista in dividas.items()} == (
        saldos_devendo()
    )
    credores = {c for lista in dividas.values() for c, _ in lista}
    assert not credores & set(dividas)
    assert all(n > 0 for lista in dividas.values() for _, n in lista)


def test_resultado_e_sempre_o_mesmo_e_ordenado_por_id(equipe, cobrir):
    cobrir(equipe[0], equipe[3])
    cobrir(equipe[0], equipe[1])

    esperado = {equipe[0].pk: sorted([(equipe[1].pk, 1), (equipe[3].pk, 1)])}
    assert dividas_por_pessoa() == esperado == dividas_por_pessoa()


def test_dividas_usam_uma_consulta(equipe, cobrir):
    for i, pessoa in enumerate(equipe):
        cobrir(pessoa, equipe[(i + 1) % len(equipe)])
        cobrir(pessoa, equipe[(i + 2) % len(equipe)])

    with CaptureQueriesContext(connection) as consultas:
        dividas_por_pessoa()

    assert len(consultas) == 1


# --- A marca na home ---


def _home(client, usuario):
    client.force_login(usuario)
    resposta = client.get(reverse("home"))
    assert resposta.status_code == 200
    return resposta.content.decode()


def test_marca_para_quem_vai_receber_vira_voce(client, equipe, cobrir):
    ana, bruno = equipe[:2]
    cobrir(bruno, ana)

    assert _marcas(_home(client, ana)) == ["deve 1 a você"]
    assert _marcas(_home(client, equipe[3])) == ["deve 1 a Pessoa 1"]


def test_mesma_pessoa_duas_vezes_na_marca(client, equipe, cobrir):
    cobrir(equipe[1], equipe[0])
    cobrir(equipe[1], equipe[0])

    assert _marcas(_home(client, equipe[3])) == ["deve 2 a Pessoa 1"]


def test_dois_credores_na_ordem_da_fila(client, equipe, cobrir):
    ana, _, carla, diego = equipe[:4]
    # Cobertos em ordem trocada de proposito: a marca segue a ordem da fila.
    cobrir(carla, diego)
    cobrir(carla, ana)

    assert _marcas(_home(client, equipe[5])) == ["deve 1 a Pessoa 1 e 1 a Pessoa 4"]
    assert _marcas(_home(client, ana)) == ["deve 1 a você e 1 a Pessoa 4"]


def test_tres_credores_com_virgula_e_e(client, equipe, cobrir):
    for credor in (equipe[3], equipe[1], equipe[2]):
        cobrir(equipe[0], credor)

    marca = _marcas(_home(client, equipe[5]))

    assert marca == ["deve 1 a Pessoa 2, 1 a Pessoa 3 e 1 a Pessoa 4"]


def test_quem_nao_deve_nao_tem_marca_e_nao_ha_tem_a_receber(client, equipe, cobrir):
    cobrir(equipe[0], equipe[1])

    html = _home(client, equipe[1])

    assert _marcas(html) == ["deve 1 a você"]
    assert "devendo" not in html
    assert "receber" not in html


def test_credor_fora_da_fila_vai_no_fim_por_nome(
    client, equipe, cobrir, django_user_model
):
    de_fora_b = django_user_model.objects.create_user(
        email="fora-b@exemplo.test", first_name="Zeca", ordem=None
    )
    de_fora_a = django_user_model.objects.create_user(
        email="fora-a@exemplo.test", first_name="Alvaro", ordem=None
    )
    cobrir(equipe[0], de_fora_b)
    cobrir(equipe[0], de_fora_a)
    cobrir(equipe[0], equipe[2])

    marca = _marcas(_home(client, equipe[5]))

    assert marca == ["deve 1 a Pessoa 3, 1 a Alvaro e 1 a Zeca"]


def test_home_nao_cresce_em_consultas_com_mais_devedores(
    client, equipe, cobrir, django_assert_max_num_queries
):
    client.force_login(equipe[6])
    cobrir(equipe[0], equipe[1])
    client.get(reverse("home"))  # aquece (abre a rodada)
    with CaptureQueriesContext(connection) as poucos:
        client.get(reverse("home"))

    for titular, executor in [(2, 3), (3, 4), (4, 5), (5, 0), (1, 2), (0, 5)]:
        cobrir(equipe[titular], equipe[executor])
    with CaptureQueriesContext(connection) as muitos:
        client.get(reverse("home"))

    assert len(muitos) == len(poucos)
