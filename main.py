
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from TikTokLive import TikTokLiveClient
from TikTokLive.events import (
    ConnectEvent,
    GiftEvent,
    CommentEvent,
    LinkMicBattleEvent,
    LinkMicArmiesEvent
)
import asyncio

app = FastAPI(title="Battle Analyzer Pro")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = None
task = None
events = []
score = 0

battle_hosts = {}
battle_scores = {}

status = {
    "connected": False,
    "profile": None,
    "message": "Aguardando conexão",
    "score": 0,
    "battle_active": False,
    "battle_opponent": None,
    "battle_my_score": None,
    "battle_opponent_score": None,
    "battle_debug": {}
}

# Possíveis nomes de campos de pontuação encontrados
# em diferentes estruturas de eventos do TikTokLive.
SCORE_KEYS = {
    "host_score",
    "score",
    "diamond_score",
    "total_score",
    "team_total_score",
    "battle_score",
    "points",
    "total_points",
    "total_diamond_count",
    "current_score",
}


def limpar_nome(nome):
    return str(nome or "").replace("@", "").strip().lower()


def registrar_evento(dados):
    events.append(dados)
    if len(events) > 200:
        del events[:-200]


def obter(obj, campo, padrao=None):
    if isinstance(obj, dict):
        return obj.get(campo, padrao)

    return getattr(obj, campo, padrao)


def desembrulhar(obj):
    return obter(obj, "value", obj)


def colecao_para_lista(valor):
    if isinstance(valor, dict):
        return list(valor.items())

    if isinstance(valor, (list, tuple)):
        return [(None, item) for item in valor]

    return []


def numero_seguro(valor):
    try:
        if valor is None or isinstance(valor, bool):
            return None

        if isinstance(valor, str):
            valor = valor.strip().replace(",", "")
            if not valor:
                return None

        return int(float(valor))

    except (TypeError, ValueError):
        return None


def obter_id(usuario):
    if not usuario:
        return ""

    for campo in (
        "user_id_str",
        "user_id",
        "anchor_id_str",
        "id",
    ):
        valor = obter(usuario, campo)

        if valor is not None:
            return str(valor)

    return ""


def dados_usuario(usuario):
    usuario = desembrulhar(usuario)

    return {
        "id": obter_id(usuario),
        "username": (
            obter(usuario, "display_id")
            or obter(usuario, "unique_id")
            or obter(usuario, "username")
            or ""
        ),
        "nickname": (
            obter(usuario, "nick_name")
            or obter(usuario, "nickname")
            or obter(usuario, "display_name")
            or ""
        )
    }


def para_dict(obj):
    """Converte objetos e estruturas do evento para diagnóstico."""

    if obj is None:
        return None

    if isinstance(obj, (str, int, float, bool)):
        return obj

    if isinstance(obj, dict):
        return {
            str(k): para_dict(v)
            for k, v in list(obj.items())[:40]
        }

    if isinstance(obj, (list, tuple)):
        return [para_dict(v) for v in list(obj)[:30]]

    resultado = {}

    campos = [
        "user",
        "value",
        "user_id",
        "user_id_str",
        "anchor_id_str",
        "display_id",
        "nick_name",
        "nickname",
        "host_score",
        "score",
        "diamond_score",
        "total_score",
        "total_points",
        "total_diamond_count",
        "current_score",
        "battle_score",
        "team_total_score",
        "user_army",
        "team_id",
        "team_users",
        "armies",
        "anchors_info",
        "team_armies",
        "points",
    ]

    for campo in campos:
        try:
            valor = getattr(obj, campo, None)
        except Exception:
            valor = None

        if valor is not None:
            resultado[campo] = para_dict(valor)

    if not resultado:
        resultado["tipo"] = type(obj).__name__
        resultado["texto"] = str(obj)[:300]

    return resultado


def procurar_pontuacao(obj, profundidade=6):
    """
    Procura campos de pontuação conhecidos dentro de objetos
    aninhados. Retorna None quando não encontra pontuação.
    """

    if obj is None or profundidade < 0:
        return None, None

    if isinstance(obj, dict):
        # Primeiro procura campos de pontuação neste nível.
        for chave, valor in obj.items():
            if str(chave).lower() in SCORE_KEYS:
                numero = numero_seguro(valor)

                if numero is not None:
                    return numero, str(chave)

        # Depois procura nos objetos internos.
        for valor in obj.values():
            pontos, campo = procurar_pontuacao(
                valor, profundidade - 1
            )

            if pontos is not None:
                return pontos, campo

        return None, None

    if isinstance(obj, (list, tuple)):
        for item in obj:
            pontos, campo = procurar_pontuacao(
                item, profundidade - 1
            )

            if pontos is not None:
                return pontos, campo

        return None, None

    for campo in SCORE_KEYS:
        try:
            valor = getattr(obj, campo, None)
        except Exception:
            valor = None

        if valor is not None:
            numero = numero_seguro(valor)

            if numero is not None:
                return numero, campo

    # Algumas versões guardam os dados em __dict__.
    try:
        dados = vars(obj)
    except (TypeError, AttributeError):
        dados = {}

    if dados:
        return procurar_pontuacao(
            dados, profundidade - 1
        )

    return None, None


def encontrar_id_no_objeto(obj, chave=None):
    """Tenta identificar o participante associado a um placar."""

    if chave is not None:
        chave_texto = str(chave)

        if chave_texto.isdigit():
            return chave_texto

    if obj is None:
        return ""

    for campo in (
        "anchor_id_str",
        "user_id_str",
        "user_id",
        "id",
    ):
        valor = obter(obj, campo)

        if valor is not None:
            return str(valor)

    usuario = obter(obj, "user")

    if usuario:
        uid = obter_id(usuario)

        if uid:
            return uid

    user_army = obter(obj, "user_army")

    if user_army:
        uid = obter_id(user_army)

        if uid:
            return uid

    return ""


def atualizar_participantes(anchors):
    global battle_hosts

    encontrados = {}

    for chave, wrapper in colecao_para_lista(anchors):
        info = desembrulhar(wrapper)

        usuario = (
            obter(info, "user")
            or obter(info, "anchor")
            or obter(info, "host")
        )

        if not usuario:
            usuario = info

        dados = dados_usuario(usuario)

        uid = dados["id"] or str(chave or "")

        if not uid:
            uid = encontrar_id_no_objeto(info)

        if not uid:
            continue

        encontrados[uid] = {
            "username": dados["username"],
            "nickname": dados["nickname"]
        }

    if encontrados:
        battle_hosts = encontrados


def atualizar_pontuacoes(armies, team_armies=None):
    """
    Atualiza somente quando encontra um valor de pontuação.
    Se o evento vier sem pontuação, mantém o último valor válido.
    """

    diagnostico = []

    fontes = [
        ("armies", armies),
        ("team_armies", team_armies),
    ]

    for nome_fonte, colecao in fontes:
        for chave, wrapper in colecao_para_lista(colecao):
            army = desembrulhar(wrapper)

            uid = encontrar_id_no_objeto(army, chave)

            pontos, campo = procurar_pontuacao(army)

            diagnostico.append({
                "fonte": nome_fonte,
                "chave": str(chave),
                "id_detectado": uid,
                "pontos_encontrados": pontos,
                "campo_encontrado": campo,
                "dados": para_dict(army)
            })

            # Não substitui um placar válido por zero
            # quando o evento não contém pontuação.
            if uid and pontos is not None:
                battle_scores[uid] = pontos

    status["battle_debug"] = {
        "participantes": battle_hosts.copy(),
        "placares": battle_scores.copy(),
        "armies_recebidos": diagnostico
    }

    registrar_evento({
        "type": "battle_armies_debug",
        "dados": diagnostico
    })


def atualizar_placar_batalha():
    username = limpar_nome(status.get("profile"))

    meu_id = None

    for uid, info in battle_hosts.items():
        nomes = [
            limpar_nome(info.get("username")),
            limpar_nome(info.get("nickname"))
        ]

        if username and username in nomes:
            meu_id = uid
            break

    if meu_id is None:
        status["battle_my_score"] = None
        status["battle_opponent_score"] = None
        return

    status["battle_my_score"] = battle_scores.get(meu_id)

    adversarios = [
        uid for uid in battle_hosts
        if uid != meu_id
    ]

    if adversarios:
        opponent_id = adversarios[0]
        info = battle_hosts.get(opponent_id, {})

        status["battle_opponent"] = (
            info.get("nickname")
            or info.get("username")
            or "Oponente"
        )

        status["battle_opponent_score"] = (
            battle_scores.get(opponent_id)
        )


@app.get("/")
def home():
    return {
        "app": "Battle Analyzer Pro",
        "status": status
    }


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "connected": status["connected"],
        "profile": status["profile"]
    }


@app.get("/api/status")
def get_status():
    return status


@app.get("/api/events")
def get_events():
    return events[-100:]


@app.post("/api/connect")
async def connect(data: dict):
    global client, task, score
    global battle_hosts, battle_scores, events

    username = str(
        data.get("username", "")
    ).replace("@", "").strip()

    if not username:
        return {"error": "Informe um perfil"}

    if task and not task.done():
        return {"error": "Já existe uma conexão ativa"}

    score = 0
    battle_hosts = {}
    battle_scores = {}
    events = []

    status.update({
        "connected": False,
        "profile": username,
        "message": "Conectando...",
        "score": 0,
        "battle_active": False,
        "battle_opponent": None,
        "battle_my_score": None,
        "battle_opponent_score": None,
        "battle_debug": {}
    })

    client = TikTokLiveClient(
        unique_id="@" + username
    )

    @client.on(ConnectEvent)
    async def on_connect(event):
        status.update(
            connected=True,
            message="LIVE conectada!"
        )

        registrar_evento({
            "type": "connected",
            "profile": username
        })

    @client.on(GiftEvent)
    async def on_gift(event):
        global score

        gift = event.gift

        if not gift:
            return

        if gift.streakable and not event.repeat_end:
            return

        quantity = event.repeat_count or 1
        coins = gift.diamond_count or 0
        points = coins * quantity

        score += points
        status["score"] = score

        registrar_evento({
            "type": "gift",
            "user": getattr(
                event.user, "nickname", ""
            ),
            "gift": gift.name,
            "count": quantity,
            "coins": coins,
            "points": points
        })

    @client.on(CommentEvent)
    async def on_comment(event):
        registrar_evento({
            "type": "comment",
            "user": getattr(
                event.user, "nickname", ""
            ),
            "comment": event.comment
        })

    @client.on(LinkMicBattleEvent)
    async def on_battle(event):
        global battle_hosts, battle_scores

        participantes_anteriores = set(
            battle_hosts.keys()
        )

        anchors = getattr(
            event, "anchors_info", None
        )

        atualizar_participantes(anchors)

        participantes_novos = set(
            battle_hosts.keys()
        )

        # Só limpa o placar se os participantes mudaram.
        if (
            participantes_anteriores
            and participantes_novos
            and participantes_anteriores != participantes_novos
        ):
            battle_scores = {}

        atualizar_pontuacoes(
            getattr(event, "armies", None),
            getattr(event, "team_armies", None)
        )

        status["battle_active"] = bool(battle_hosts)

        atualizar_placar_batalha()

        registrar_evento({
            "type": "battle",
            "participants": battle_hosts.copy(),
            "scores": battle_scores.copy(),
            "debug": para_dict(event)
        })

    @client.on(LinkMicArmiesEvent)
    async def on_armies(event):
        atualizar_participantes(
            getattr(event, "anchors_info", None)
        )

        atualizar_pontuacoes(
            getattr(event, "armies", None),
            getattr(event, "team_armies", None)
        )

        status["battle_active"] = bool(battle_hosts)

        atualizar_placar_batalha()

        registrar_evento({
            "type": "battle_score",
            "scores": battle_scores.copy(),
            "participants": battle_hosts.copy(),
            "team_armies": para_dict(
                getattr(event, "team_armies", None)
            )
        })

    task = asyncio.create_task(client.start())

    return {
        "message": "Conexão iniciada",
        "profile": username
    }


@app.post("/api/disconnect")
async def disconnect():
    global client, task

    if client:
        await client.disconnect()

    client = None
    task = None

    status.update({
        "connected": False,
        "message": "Desconectado",
        "battle_active": False,
        "battle_opponent": None,
        "battle_my_score": None,
        "battle_opponent_score": None
    })

    return {"message": "Desconectado"}
