"""Pedidos 58 e 59: clique unico na base e sessao (fecha com o navegador e
vence apos 30 min sem uso, renovada a cada requisicao)."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.urls import reverse
from django.utils import timezone

from conftest import SENHA_DE_TESTE

pytestmark = pytest.mark.django_db

TRINTA_MIN = timedelta(minutes=30)


# --- Clique unico (o comportamento em si e medido no navegador) ---


def test_base_traz_o_script_de_clique_unico(client, membro):
    client.force_login(membro)

    for url in (reverse("login"), reverse("home"), reverse("registrar_troca")):
        html = client.get(url).content.decode()
        assert 'addEventListener("submit"' in html, url
        assert "preventDefault" in html and "pageshow" in html, url
        assert "setTimeout" in html and "disabled = true" in html, url


# --- Sessao: fecha com o navegador; 30 min sem uso derrubam o login ---


def entrar(client, proxima=None):
    url = reverse("login") + (f"?next={proxima}" if proxima else "")
    dados = {"username": "pessoa1@exemplo.test", "password": SENHA_DE_TESTE}
    if proxima:
        dados["next"] = proxima
    return client.post(url, dados)


def esta_logado(client):
    return "_auth_user_id" in client.session


def test_configuracao_da_sessao():
    assert settings.SESSION_COOKIE_AGE == 30 * 60
    assert settings.SESSION_EXPIRE_AT_BROWSER_CLOSE is True
    assert settings.SESSION_SAVE_EVERY_REQUEST is True


def test_cookie_do_login_e_de_sessao_do_navegador(client, membro):
    resposta = entrar(client)

    assert resposta.status_code == 302
    cookie = resposta.cookies[settings.SESSION_COOKIE_NAME]
    # Sem max-age e sem expires: o navegador apaga o cookie ao fechar.
    assert cookie["max-age"] == ""
    assert cookie["expires"] == ""
    assert cookie["httponly"] is True


def test_uso_renova_a_expiracao_para_30_min(client, membro):
    entrar(client)
    Session.objects.update(expire_date=timezone.now() + timedelta(minutes=5))

    client.get(reverse("home"))

    nova = Session.objects.get().expire_date
    assert abs(nova - (timezone.now() + TRINTA_MIN)) < timedelta(minutes=1)


def recuar_o_ultimo_uso(minutos):
    """Simula 'minutos' sem uso: a expiracao gravada recua o mesmo tanto."""
    sessao = Session.objects.get()
    sessao.expire_date -= timedelta(minutes=minutos)
    sessao.save()


def test_29_min_sem_uso_continua_logado(client, membro):
    entrar(client)
    recuar_o_ultimo_uso(29)

    resposta = client.get(reverse("escala_trocar"))

    assert resposta.status_code == 200
    assert esta_logado(client)


def test_31_min_sem_uso_pede_login_e_volta_a_tela_pedida(client, membro):
    entrar(client)
    recuar_o_ultimo_uso(31)

    inicio = client.get(reverse("home"))
    nomes = [t.name for t in inicio.templates]
    assert "publica/inicio.html" in nomes and "core/home.html" not in nomes

    for nome in ("escala_trocar", "historico"):
        resposta = client.get(reverse(nome))
        assert resposta.status_code == 302
        assert resposta.url == f"{reverse('login')}?next={reverse(nome)}"

    resposta = entrar(client, proxima=reverse("escala_trocar"))
    assert resposta.status_code == 302
    assert resposta.url == reverse("escala_trocar")
    assert esta_logado(client)


@pytest.mark.parametrize("nome", ["home", "login", "saude"])
def test_requisicao_anonima_nao_cria_sessao(client, nome):
    resposta = client.get(reverse(nome))

    assert resposta.status_code == 200
    assert Session.objects.count() == 0
    assert settings.SESSION_COOKIE_NAME not in resposta.cookies
