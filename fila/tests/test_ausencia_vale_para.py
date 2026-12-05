"""Modelo e admin da Ausencia com "vale para" (pedido 57)."""

import datetime

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from fila.models import Ausencia, ValePara

pytestmark = pytest.mark.django_db

AMBOS, GALAO, ESCALA = ValePara.AMBOS, ValePara.GALAO, ValePara.ESCALA


def d(dia):
    return datetime.date(2026, 11, dia)


def nova(usuario, vale_para, inicio=d(12), fim=d(15)):
    return Ausencia(usuario=usuario, inicio=inicio, fim=fim, vale_para=vale_para)


# d) Padrao


def test_sem_informar_vale_para_fica_galao_e_escala(equipe):
    ausencia = Ausencia.objects.create(usuario=equipe[0], inicio=d(10))

    ausencia.refresh_from_db()
    assert ausencia.vale_para == AMBOS
    assert ausencia.get_vale_para_display() == "Galão e escala"


# e) Sobreposicao


@pytest.mark.parametrize("existente, nova_tipo", [(GALAO, ESCALA), (ESCALA, GALAO)])
def test_so_galao_e_so_escala_podem_se_sobrepor(equipe, existente, nova_tipo):
    Ausencia.objects.create(
        usuario=equipe[0], inicio=d(10), fim=d(20), vale_para=existente
    )

    nova(equipe[0], nova_tipo).full_clean()


@pytest.mark.parametrize(
    "existente, nova_tipo",
    [
        (AMBOS, AMBOS),
        (AMBOS, GALAO),
        (AMBOS, ESCALA),
        (GALAO, AMBOS),
        (ESCALA, AMBOS),
        (GALAO, GALAO),
        (ESCALA, ESCALA),
    ],
)
def test_demais_sobreposicoes_sao_recusadas(equipe, existente, nova_tipo):
    Ausencia.objects.create(
        usuario=equipe[0], inicio=d(10), fim=d(20), vale_para=existente
    )
    tipo = {AMBOS: "galão e escala", GALAO: "só galão", ESCALA: "só escala"}

    with pytest.raises(ValidationError) as erro:
        nova(equipe[0], nova_tipo).full_clean()
    assert erro.value.message_dict == {
        "__all__": [
            "Esta pessoa já tem uma ausência neste período "
            f"(10/11 a 20/11, {tipo[existente]}). Ajuste a ausência existente "
            "em vez de criar outra."
        ]
    }


def test_mensagem_em_aberto_cita_o_tipo(equipe):
    Ausencia.objects.create(usuario=equipe[0], inicio=d(10), vale_para=GALAO)

    with pytest.raises(ValidationError) as erro:
        nova(equipe[0], GALAO).full_clean()
    assert erro.value.messages == [
        "Esta pessoa já tem uma ausência neste período (10/11 em diante, em "
        "aberto, só galão). Preencha o fim da ausência anterior antes de "
        "cadastrar outra."
    ]


def test_terceira_ausencia_sobre_galao_e_escala_juntas_e_recusada(equipe):
    Ausencia.objects.create(usuario=equipe[0], inicio=d(10), fim=d(20), vale_para=GALAO)
    Ausencia.objects.create(
        usuario=equipe[0], inicio=d(10), fim=d(20), vale_para=ESCALA
    )

    for tipo in (GALAO, ESCALA, AMBOS):
        with pytest.raises(ValidationError):
            nova(equipe[0], tipo).full_clean()


# h) Admin


def test_admin_tem_vale_para_com_os_tres_rotulos(client, admin_usuario, equipe):
    client.force_login(admin_usuario)

    form = client.get(reverse("admin:fila_ausencia_add")).context["adminform"].form
    campo = form.fields["vale_para"]
    assert list(form.fields) == ["usuario", "inicio", "fim", "vale_para"]
    assert campo.label == "Vale para"
    assert [rotulo for _, rotulo in campo.choices] == [
        "Galão e escala",
        "Só galão",
        "Só escala",
    ]
    assert campo.initial == AMBOS


def test_admin_lista_quem_so_esta_na_escala(
    client, admin_usuario, equipe, django_user_model
):
    so_escala = django_user_model.objects.create_user(
        email="pessoa8@exemplo.test", first_name="Pessoa 8", ordem_escala=1
    )
    fora_de_tudo = django_user_model.objects.create_user(
        email="pessoa9@exemplo.test", first_name="Pessoa 9"
    )
    client.force_login(admin_usuario)

    form = client.get(reverse("admin:fila_ausencia_add")).context["adminform"].form
    opcoes = list(form.fields["usuario"].queryset)
    assert opcoes == [*equipe, so_escala]
    assert fora_de_tudo not in opcoes
    assert admin_usuario not in opcoes


def test_admin_grava_so_galao_e_mostra_coluna_e_filtro(client, admin_usuario, equipe):
    client.force_login(admin_usuario)

    resposta = client.post(
        reverse("admin:fila_ausencia_add"),
        {"usuario": equipe[0].pk, "inicio": "10/11/2026", "vale_para": "galao"},
    )
    assert resposta.status_code == 302
    assert Ausencia.objects.get().vale_para == GALAO

    lista = client.get(reverse("admin:fila_ausencia_changelist"))
    html = lista.content.decode()
    assert "Só galão" in html
    assert "?vale_para__exact=escala" in html
    filtrada = client.get(
        reverse("admin:fila_ausencia_changelist"), {"vale_para__exact": "escala"}
    )
    assert filtrada.context["cl"].result_count == 0
