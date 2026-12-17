"""Ritmo de envio do WhatsApp: nunca em massa.

Todo envio para várias pessoas (régua de cobrança, recadastramento) passa
por aqui:

* uma pausa aleatória entre as mensagens, no ritmo de uma pessoa digitando
  e mandando uma por uma (``WHATSAPP_PAUSA_MIN``/``MAX``, em segundos);
* a cada ``WHATSAPP_PAUSA_LONGA_A_CADA`` mensagens, uma pausa maior
  (``WHATSAPP_PAUSA_LONGA_MIN``/``MAX``), como quem para e volta;
* no máximo ``WHATSAPP_MAX_POR_EXECUCAO`` mensagens por execução; o que
  sobrar fica na fila e sai na próxima (a rotina diária retoma);
* um envio em lote por vez (trava no banco), para duas rotinas não
  mandarem ao mesmo tempo pelo mesmo número.

O texto de cada mensagem também varia (ver ``variar``)."""
import contextlib
import logging
import random
import time

from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)

_sorteio = random.SystemRandom()
_CHAVE_TRAVA = 0x5A1A_E7E1  # pg_advisory_lock: "envio de WhatsApp em lote"


def variar(*opcoes):
    """Uma das frases equivalentes, sorteada a cada mensagem."""
    return _sorteio.choice(opcoes)


class LimiteAtingido(Exception):
    """Chegou ao máximo de mensagens desta execução; o resto fica para depois."""


class Ritmo:
    def __init__(self, dormir=time.sleep):
        self.dormir = dormir
        self.enviadas = 0
        self.maximo = settings.WHATSAPP_MAX_POR_EXECUCAO

    @property
    def esgotado(self):
        return self.enviadas >= self.maximo

    def antes_de_enviar(self):
        """Chame imediatamente antes de cada mensagem. Espera o tempo
        certo, ou levanta ``LimiteAtingido``."""
        if self.esgotado:
            raise LimiteAtingido
        if self.enviadas:
            pausa = _sorteio.uniform(settings.WHATSAPP_PAUSA_MIN, settings.WHATSAPP_PAUSA_MAX)
            a_cada = settings.WHATSAPP_PAUSA_LONGA_A_CADA
            if a_cada and self.enviadas % a_cada == 0:
                pausa += _sorteio.uniform(settings.WHATSAPP_PAUSA_LONGA_MIN, settings.WHATSAPP_PAUSA_LONGA_MAX)
            if pausa > 0:
                self.dormir(pausa)
        self.enviadas += 1


@contextlib.contextmanager
def envio_exclusivo():
    """Um envio em lote por vez, entre processos (PostgreSQL). Quem chega
    depois espera o anterior terminar."""
    if connection.vendor != "postgresql":
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", [_CHAVE_TRAVA])
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [_CHAVE_TRAVA])
