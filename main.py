from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from TikTokLive import TikTokLiveClient
from TikTokLive.events import ConnectEvent, GiftEvent, CommentEvent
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

status = {
    "connected": False,
    "profile": None,
    "message": "Aguardando conexão",
    "score": 0
}

@app.get("/")
def home():
    return {"app": "Battle Analyzer Pro", "status": status}

@app.get("/api/status")
def get_status():
    return status

@app.get("/api/events")
def get_events():
    return events[-50:]

@app.post("/api/connect")
async def connect(data: dict):
    global client, task, score

    username = data.get("username", "jvdo71").replace("@", "").strip()

    if not username:
        return {"error": "Informe um perfil"}

    if task and not task.done():
        return {"error": "Já existe uma conexão ativa"}

    score = 0
    status.update(
        connected=False,
        profile=username,
        message="Conectando...",
        score=0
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

        # Evita contar várias vezes presentes enviados em sequência
        if gift.streakable and not event.repeat_end:
            return

        quantity = event.repeat_count or 1
        coins = gift.diamond_count or 0
        points = coins * quantity

        score += points
        status["score"] = score

        events.append({
            "type": "gift",
            "user": event.user.nickname,
            "gift": gift.name,
            "count": quantity,
            "coins": coins,
            "points": points
        })

    @client.on(CommentEvent)
    async def on_comment(event):
        events.append({
            "type": "comment",
            "user": event.user.nickname,
            "comment": event.comment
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
        message="Desconectado"
    )

    return {"message": "Desconectado"}
