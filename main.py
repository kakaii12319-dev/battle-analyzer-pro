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
    "battle_opponent_score": None
}


def limpar_nome(nome):
    return str(nome or "").replace("@", "").strip().lower()


def registrar_evento(dados):
    events.append(dados)
    if len(events) > 200:
        del events[:-200]


def colecao_para_lista(valor):
    if isinstance(valor, dict):
        return list(valor.items())

    if isinstance(valor, (list, tuple)):
        return [(None, item) for item in valor]

    return []


def numero_seguro(valor):
    try:
        return int(valor or 0)
    except (TypeError, ValueError):
        return 0


def obter_id(usuario):
    return str(
        getattr(usuario, "user_id_str", None)
        or getattr(usuario, "user_id", None)
        or getattr(usuario, "anchor_id_str", None)
        or ""
    )


def atualizar_pontuacoes(armies):
    global battle_scores

    for chave, army in colecao_para_lista(armies):
        army = getattr(army, "value", army)

        uid = str(chave or "")

        if not uid:
            uid = (
                obter_id(army)
                or str(getattr(army, "host_id", "") or "")
            )

        if not uid:
            continue

        pontos = getattr(army, "host_score", None)

        if pontos is None:
            user_army = getattr(army, "user_army", None)

            if user_army:
                pontos = getattr(user_army, "score", None)

        if pontos is None:
            pontos = getattr(army, "score", 0)

        battle_scores[uid] = numero_seguro(pontos)


def atualizar_pontuacoes_equipes(team_armies):
    global battle_scores

    equipes_lidas = []

    for chave, team in colecao_para_lista(team_armies):
        team = getattr(team, "value", team)

        total = numero_seguro(
            getattr(team, "team_total_score", 0)
        )

        usuarios = getattr(team, "team_users", None) or []

        ids = []

        for _, usuario in colecao_para_lista(usuarios):
            usuario = getattr(usuario, "value", usuario)

            uid = obter_id(usuario)

            if not uid:
                user = getattr(usuario, "user", None)
                if user:
                    uid = obter_id(user)

            if uid:
                ids.append(uid)

        equipes_lidas.append({
            "team_id": str(
                getattr(team, "team_id", chave or "")
            ),
            "score": total,
            "users": ids
        })

        for uid in ids:
            if uid in battle_hosts:
                battle_scores[uid] = total

    registrar_evento({
        "type": "team_scores",
        "teams": equipes_lidas
    })


def atualizar_placar_batalha():
    username = limpar_nome(status.get("profile"))
    meu_id = None

    for uid, info in battle_hosts.items():
        if limpar_nome(info.get("username")) == username:
            meu_id = uid
            break

    if meu_id is None:
        status["battle_my_score"] = None
        status["battle_opponent_score"] = None

        return

    status["battle_my_score"] = battle_scores.get(meu_id, 0)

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
            battle_scores.get(opponent_id, 0)
        )


@app.get("/")
def home():
    return {
        "app": "Battle Analyzer Pro",
        "status": status
    }


@app.get("/api/status")
def get_status():
    return status


@app.get("/api/events")
def get_events():
    return events[-50:]


@app.post("/api/connect")
async def connect(data: dict):
    global client, task, score
    global battle_hosts, battle_scores, events

    username = data.get(
        "username", "gabilyofc"
    ).replace("@", "").strip()

    if not username:
        return {"error": "Informe um perfil"}

    if task and not task.done():
        return {"error": "Já existe uma conexão ativa"}

    score = 0
    battle_hosts = {}
    battle_scores = {}
    events = []

    status.update(
        connected=False,
        profile=username,
        message="Conectando...",
        score=0,
        battle_active=False,
        battle_opponent=None,
        battle_my_score=None,
        battle_opponent_score=None
    )

    client = TikTokLiveClient(unique_id="@" + username)

    @client.on(ConnectEvent)
    async def on_connect(event):
        status.update(
            connected=True,
            message="LIVE conectada!"
        )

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
            "user": getattr(event.user, "nickname", ""),
            "gift": gift.name,
            "count": quantity,
            "coins": coins,
            "points": points
        })

    @client.on(CommentEvent)
    async def on_comment(event):
        registrar_evento({
            "type": "comment",
            "user": getattr(event.user, "nickname", ""),
            "comment": event.comment
        })

    @client.on(LinkMicBattleEvent)
    async def on_battle(event):
        global battle_hosts, battle_scores

        battle_hosts = {}
        battle_scores = {}

        anchors = getattr(event, "anchors_info", None) or []

        for _, wrapper in colecao_para_lista(anchors):
            info = getattr(wrapper, "value", wrapper)
            user = getattr(info, "user", None)

            if not user:
                continue

            uid = obter_id(user)

            if not uid:
                continue

            battle_hosts[uid] = {
                "username": getattr(
                    user, "display_id", ""
                ) or "",
                "nickname": getattr(
                    user, "nick_name", ""
                ) or ""
            }

        atualizar_pontuacoes(
            getattr(event, "armies", None)
        )

        status["battle_active"] = bool(battle_hosts)

        atualizar_placar_batalha()

        registrar_evento({
            "type": "battle",
            "participants": list(battle_hosts.values()),
            "scores": battle_scores.copy()
        })

    @client.on(LinkMicArmiesEvent)
    async def on_armies(event):
        atualizar_pontuacoes(
            getattr(event, "armies", None)
        )

        atualizar_pontuacoes_equipes(
            getattr(event, "team_armies", None)
        )

        atualizar_placar_batalha()

        registrar_evento({
            "type": "battle_score",
            "scores": battle_scores.copy(),
            "participants": list(battle_hosts.values())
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

    status.update(
        connected=False,
        message="Desconectado",
        battle_active=False,
        battle_opponent=None,
        battle_my_score=None,
        battle_opponent_score=None
    )

    return {"message": "Desconectado"}
