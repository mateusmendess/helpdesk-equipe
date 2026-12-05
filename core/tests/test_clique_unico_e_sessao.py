"""Pedido 58: script de clique unico na base e sessao renovada a cada uso."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db

CATORZE_DIAS = timedelta(days=14)


# --- Clique unico (o comportamento em si e medido no navegador) ---


def test_base_traz_o_script_de_clique_unico(client, membro):
    client.force_login(membro)

    for url in (reverse("login"), reverse("home"), reverse("registrar_troca")):
        html = client.get(url).content.decode()
        assert 'addEventListener("submit"' in html, url
        assert "preventDefault" in html and "pageshow" in html, url
        assert "setTimeout" in html and "disabled = true" in html, url


# --- Sessao: 14 dias renovando a cada uso ---


def test_sessao_dura_14_dias_e_renova_a_cada_requisicao():
    assert settings.SESSION_COOKIE_AGE == 14 * 24 * 60 * 60
    assert settings.SESSION_SAVE_EVERY_REQUEST is True


def test_expiracao_da_sessao_anda_para_a_frente_a_cada_uso(client, membro):
    client.force_login(membro)
    antiga = timezone.now() + timedelta(days=1)
    Session.objects.update(expire_date=antiga)

    client.get(reverse("home"))

    nova = Session.objects.get().expire_date
    assert nova > antiga + timedelta(days=12)
    assert abs(nova - (timezone.now() + CATORZE_DIAS)) < timedelta(minutes=5)


@pytest.mark.parametrize("nome", ["home", "login", "saude"])
def test_requisicao_anonima_nao_cria_sessao(client, nome):
    resposta = client.get(reverse(nome))

    assert resposta.status_code == 200
    assert Session.objects.count() == 0
    assert settings.SESSION_COOKIE_NAME not in resposta.cookies
